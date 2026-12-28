from __future__ import annotations

import asyncio
import base64
import io
import json
import socket
from pathlib import Path
from typing import Any

import aiohttp
import numpy as np
from aiohttp import web

from asr_sidecar.audio import pcm16_bytes_to_mono_16k
from asr_sidecar.clipper import SceneClipper
from asr_sidecar.dictionary import (
    CedictDictionary,
    numbered_pinyin_to_marked,
    parse_cedict_lines,
)
from asr_sidecar.glossary import (
    apply_glossary,
    apply_glossary_to_cue,
    build_whisper_prompt,
    parse_glossary,
)
from asr_sidecar.lookahead import (
    covered_until,
    merge_intervals,
    merge_timed_cues,
    plan_next_chunk,
)
from asr_sidecar.native_host import (
    handle_native_command,
    read_native_message,
    write_native_message,
)
from asr_sidecar.protocol import (
    CaptionEvent,
    ClipRequest,
    SyncPlaybackCommand,
    TimedCue,
    TimedTokenSpan,
    clean_sensevoice_text,
    contains_hanzi,
)
from asr_sidecar.segmenter import segment_utterance_to_learner_cues
from asr_sidecar.server import AsrWebSocketServer

_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7Z0sQAAAAASUVORK5CYII="
)


def test_clean_sensevoice_tags_and_hanzi_detection() -> None:
    raw = "<|zh|><|NEUTRAL|><|Speech|><|withitn|>你好，今天没时间喝手冲咖啡。"
    cleaned = clean_sensevoice_text(raw)
    assert cleaned == "你好，今天没时间喝手冲咖啡。"
    assert contains_hanzi(cleaned) is True
    assert contains_hanzi("hello world 123") is False


def test_pcm16_stereo_48k_downmix_and_resample() -> None:
    duration_sec = 0.1
    src_rate = 48_000
    frames = int(src_rate * duration_sec)
    t = np.linspace(0.0, duration_sec, frames, endpoint=False)
    sine = (np.sin(2.0 * np.pi * 440.0 * t) * 16_000).astype(np.int16)
    stereo = np.stack([sine, sine], axis=1).reshape(-1)

    mono_16k = pcm16_bytes_to_mono_16k(stereo.tobytes(), channels=2, source_sample_rate=src_rate)
    assert mono_16k.dtype == np.float32
    assert abs(mono_16k.shape[0] - 1_600) <= 2
    assert float(np.max(np.abs(mono_16k))) <= 1.0
    assert float(np.max(np.abs(mono_16k))) > 0.4


def test_caption_event_strict_validation() -> None:
    event = CaptionEvent(
        text="我们走吧",
        is_final=True,
        latency_ms=64,
        timestamp_ms=1_700_000_000_000,
    )
    dumped = event.model_dump_json()
    assert '"type":"caption"' in dumped
    assert '"is_final":true' in dumped


def test_lookahead_chunk_planner_and_overlap_dedup() -> None:
    first = plan_next_chunk([], current_time=100.0, duration=2000.0)
    assert first == (100.0, 120.0)

    second = plan_next_chunk([(100.0, 120.0)], current_time=100.0, duration=2000.0)
    assert second == (120.0, 165.0)

    sliver = plan_next_chunk([(100.0, 215.0)], current_time=100.0, duration=2000.0)
    assert sliver is None

    tail = plan_next_chunk([(1900.0, 1995.0)], current_time=1900.0, duration=2000.0)
    assert tail == (1995.0, 2000.0)

    assert covered_until([(100.0, 120.0), (119.8, 165.0)], 105.0) == 165.0
    assert merge_intervals([(10.0, 20.0), (19.9, 40.0), (60.0, 80.0)]) == [
        (10.0, 40.0),
        (60.0, 80.0),
    ]

    merged = merge_timed_cues(
        [TimedCue(start_sec=119.0, end_sec=121.0, text="你好")],
        [
            TimedCue(start_sec=119.1, end_sec=121.1, text="你好呀，苏在在。"),
            TimedCue(start_sec=122.0, end_sec=124.0, text="我们走吧。"),
        ],
    )
    assert len(merged) == 2
    assert merged[0].text == "你好呀，苏在在。"
    assert merged[1].text == "我们走吧。"


def test_segmenter_splits_paragraphs_and_populates_clamped_karaoke_tokens() -> None:
    text = "因为顾叔叔很健谈，一般遇到顾然的朋友，都会主动了解。你放心吧！"
    tokens = list(text)
    timestamps = [round(i * 0.15, 2) for i in range(len(tokens))]

    cues = segment_utterance_to_learner_cues(
        raw_tokens=tokens,
        raw_timestamps=timestamps,
        fallback_text=text,
        seg_start_sec=100.0,
        seg_end_sec=106.0,
    )

    assert len(cues) == 4
    assert [c.text for c in cues] == [
        "因为顾叔叔很健谈，",
        "一般遇到顾然的朋友，",
        "都会主动了解。",
        "你放心吧！",
    ]
    for prev, nxt in zip(cues, cues[1:], strict=False):
        assert prev.end_sec <= nxt.start_sec
        assert prev.start_sec < prev.end_sec

    for cue in cues:
        assert len(cue.tokens) == len(cue.text)
        assert "".join(tok.text for tok in cue.tokens) == cue.text
        for tok in cue.tokens:
            assert cue.start_sec <= tok.start_sec <= tok.end_sec <= cue.end_sec
        for prev_tok, next_tok in zip(cue.tokens, cue.tokens[1:], strict=False):
            assert prev_tok.end_sec <= next_tok.start_sec


def test_segmenter_smooths_tied_timestamps_into_non_overlapping_token_spans() -> None:
    cues = segment_utterance_to_learner_cues(
        raw_tokens=["你好呀", "朋友。"],
        raw_timestamps=[0.0, 0.0],
        fallback_text="你好呀朋友。",
        seg_start_sec=5.0,
        seg_end_sec=7.0,
    )
    assert len(cues) == 1
    cue = cues[0]
    assert len(cue.tokens) == 6
    assert cue.tokens[0].start_sec == cue.start_sec
    assert cue.tokens[-1].end_sec == cue.end_sec
    assert cue.tokens[0].end_sec < cue.tokens[-1].end_sec
    for prev_tok, next_tok in zip(cue.tokens, cue.tokens[1:], strict=False):
        assert prev_tok.end_sec <= next_tok.start_sec


def test_segmenter_merges_tiny_orphans_and_splits_unpunctuated_runs() -> None:
    orphan_text = "啊，我不是故意迟到的。"
    orphan_cues = segment_utterance_to_learner_cues(
        raw_tokens=list(orphan_text),
        raw_timestamps=[round(i * 0.14, 2) for i in range(len(orphan_text))],
        fallback_text=orphan_text,
        seg_start_sec=10.0,
        seg_end_sec=12.5,
    )
    assert len(orphan_cues) == 1
    assert orphan_cues[0].text == orphan_text

    run_text = "我觉得运动会就是应该按照自己喜欢的项目因为大家都要开心"
    run_cues = segment_utterance_to_learner_cues(
        raw_tokens=list(run_text),
        raw_timestamps=[round(i * 0.14, 2) for i in range(len(run_text))],
        fallback_text=run_text,
        seg_start_sec=20.0,
        seg_end_sec=25.0,
    )
    assert len(run_cues) >= 2
    assert any(c.text.startswith("因为") for c in run_cues)
    for cue in run_cues:
        hanzi = sum(1 for ch in cue.text if "\u4e00" <= ch <= "\u9fff")
        assert hanzi <= 14


def test_glossary_parsing_replacement_cue_sync_and_whisper_prompt() -> None:
    raw = "张龙曼=>张陆让, 苏在在，顾然\n顾染->顾然\n小在→苏在在"
    rules = parse_glossary(raw)
    assert ("张龙曼", "张陆让") in rules.replacements
    assert ("顾染", "顾然") in rules.replacements
    assert ("小在", "苏在在") in rules.replacements
    assert "张陆让" in rules.terms
    assert "苏在在" in rules.terms
    assert "顾然" in rules.terms

    assert apply_glossary("张龙曼和顾染一起找小在。", rules) == "张陆让和顾然一起找苏在在。"

    prompt = build_whisper_prompt(rules.terms)
    assert "张陆让" in prompt
    assert "苏在在" in prompt
    assert build_whisper_prompt([]) == ""

    cue = TimedCue(
        start_sec=10.0,
        end_sec=11.5,
        text="张龙曼你好",
        tokens=[
            TimedTokenSpan(text="张", start_sec=10.0, end_sec=10.3),
            TimedTokenSpan(text="龙", start_sec=10.3, end_sec=10.6),
            TimedTokenSpan(text="曼", start_sec=10.6, end_sec=10.9),
            TimedTokenSpan(text="你", start_sec=10.9, end_sec=11.2),
            TimedTokenSpan(text="好", start_sec=11.2, end_sec=11.5),
        ],
    )
    updated_same_len = apply_glossary_to_cue(cue, rules)
    assert updated_same_len.text == "张陆让你好"
    assert "".join(t.text for t in updated_same_len.tokens) == "张陆让你好"
    assert updated_same_len.tokens[1].start_sec == 10.3

    cue_diff = TimedCue(
        start_sec=20.0,
        end_sec=21.0,
        text="小在好",
        tokens=[
            TimedTokenSpan(text="小", start_sec=20.0, end_sec=20.3),
            TimedTokenSpan(text="在", start_sec=20.3, end_sec=20.6),
            TimedTokenSpan(text="好", start_sec=20.6, end_sec=21.0),
        ],
    )
    updated_diff_len = apply_glossary_to_cue(cue_diff, rules)
    assert updated_diff_len.text == "苏在在好"
    assert len(updated_diff_len.tokens) == 4
    for tok in updated_diff_len.tokens:
        assert 20.0 <= tok.start_sec <= tok.end_sec <= 21.0


def test_dictionary_pinyin_conversion_and_max_match_segmentation(tmp_path: Path) -> None:
    assert numbered_pinyin_to_marked("jian4 tan2") == "jiàn tán"
    assert numbered_pinyin_to_marked("nu:3 hai2") == "nǚ hái"
    assert numbered_pinyin_to_marked("lv3 xing2") == "lǚ xíng"
    assert numbered_pinyin_to_marked("liu2 gui4 zou3 ma5") == "liú guì zǒu ma"
    assert numbered_pinyin_to_marked("Bei3 jing1") == "Běi jīng"

    parsed = parse_cedict_lines(
        [
            "# comment line",
            "手沖 手冲 [shou3 chong1] /pour-over (coffee)/hand-brewed/",
            "咖啡 咖啡 [ka1 fei1] /coffee/CL:杯[bei1]/",
        ]
    )
    assert parsed["手冲"].pinyin == "shǒu chōng"
    assert parsed["咖啡"].definitions == ("coffee", "CL:杯[bei1]")

    cedict_file = tmp_path / "cedict_ts.u8"
    cedict_file.write_text(
        "手沖 手冲 [shou3 chong1] /pour-over (coffee)/\n",
        encoding="utf-8",
    )
    dictionary = CedictDictionary(cedict_path=cedict_file, auto_download=False)
    dictionary.load_from_file()
    assert dictionary.is_ready is True

    segments = dictionary.segment_and_lookup("因为顾叔叔很健谈，喜欢手冲咖啡！")
    words = [seg.text for seg in segments]
    assert "因为" in words
    assert "叔叔" in words
    assert "健谈" in words
    assert "手冲" in words
    assert "咖啡" in words
    assert "".join(words) == "因为顾叔叔很健谈，喜欢手冲咖啡！"

    jiantan = next(seg for seg in segments if seg.text == "健谈")
    assert jiantan.pinyin == "jiàn tán"
    assert jiantan.hsk_level == 6
    assert len(jiantan.definitions) >= 1


def test_clipper_saves_vault_frame_and_handles_anki_offline(tmp_path: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    clipper = SceneClipper(
        clips_dir=tmp_path / "clips",
        anki_url=f"http://127.0.0.1:{unused_port}",
    )
    req = ClipRequest(
        show_title="When I Fly Towards You",
        episode="EP01",
        start_sec=12.5,
        end_sec=15.0,
        zh_text="因为顾叔叔很健谈。",
        pinyin="yīn wèi Gù shū shu hěn jiàn tán.",
        en_text="Because Uncle Gu is very talkative.",
        video_url="",
        frame_data_url=f"data:image/png;base64,{_TINY_PNG_B64}",
        send_to_anki=True,
    )
    resp = clipper.save_clip(req)
    assert resp.ok is True
    assert resp.vault_count == 1
    assert resp.anki_note_id is None
    assert resp.anki_status == "anki_offline"
    assert resp.image_path != ""
    assert Path(resp.image_path).read_bytes() == base64.b64decode(_TINY_PNG_B64)

    records, total = clipper.list_clips(limit=50)
    assert total == 1
    assert len(records) == 1
    assert records[0].clip_id == resp.clip_id
    assert records[0].zh_text == "因为顾叔叔很健谈。"


def test_native_host_framing_and_status_command(tmp_path: Path) -> None:
    buf = io.BytesIO()
    payload = {"command": "status", "port": 8766}
    write_native_message(buf, payload)
    buf.seek(0)
    decoded = read_native_message(buf)
    assert decoded == payload

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_port = sock.getsockname()[1]

    status_resp = handle_native_command({"command": "status", "port": unused_port}, root=tmp_path)
    assert status_resp["ok"] is True
    assert status_resp["running"] is False
    assert status_resp["port"] == unused_port

    bad_resp = handle_native_command({"command": "unknown_cmd"}, root=tmp_path)
    assert bad_resp["ok"] is False


def test_sync_playback_command_accepts_optional_glossary() -> None:
    cmd = SyncPlaybackCommand.model_validate(
        {
            "type": "sync_playback",
            "episode_key": "ep-1",
            "video_url": "https://cdn.example.com/ep1.m3u8",
            "current_time": 12.0,
            "duration": 2400.0,
            "glossary": "张龙曼=>张陆让, 苏在在",
        }
    )
    assert cmd.glossary == "张龙曼=>张陆让, 苏在在"


def _bound_port(site: web.TCPSite) -> int:
    srv: Any = getattr(site, "_server", None)
    assert srv is not None
    sockets: list[Any] = list(srv.sockets)
    assert sockets
    return int(sockets[0].getsockname()[1])


def test_aiohttp_unified_server_routes_cors_anki_and_ws(tmp_path: Path) -> None:
    async def scenario() -> None:
        anki_calls: list[dict[str, Any]] = []

        async def mock_anki_handler(request: web.Request) -> web.Response:
            data: dict[str, Any] = await request.json()
            anki_calls.append(data)
            action = data.get("action")
            if action == "addNote":
                return web.json_response({"result": 987654, "error": None})
            return web.json_response({"result": True, "error": None})

        anki_app = web.Application()
        anki_app.router.add_post("/", mock_anki_handler)
        anki_runner = web.AppRunner(anki_app)
        await anki_runner.setup()
        anki_site = web.TCPSite(anki_runner, "127.0.0.1", 0)
        await anki_site.start()
        anki_port = _bound_port(anki_site)

        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            clips_dir=tmp_path / "clips",
            anki_url=f"http://127.0.0.1:{anki_port}",
            auto_download_dict=False,
        )
        assert server.port == 8766

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{base_url}/state") as resp:
                    assert resp.status == 200
                    assert resp.headers.get("Access-Control-Allow-Origin") == "*"
                    state_data = await resp.json()
                    assert state_data["engine"] == "sensevoice"
                    assert state_data["live_mode"] == "sensevoice"
                    assert state_data["live_audio_enabled"] is False
                    assert state_data["status"]["device_name"] == "lookahead-only"

                async with session.get(
                    f"{base_url}/dict",
                    params={"text": "你好，很健谈"},
                ) as resp:
                    assert resp.status == 200
                    assert resp.headers.get("Access-Control-Allow-Origin") == "*"
                    dict_data = await resp.json()
                    assert dict_data["ok"] is True
                    assert any(seg["text"] == "健谈" for seg in dict_data["segments"])

                async with session.options(f"{base_url}/clip") as resp:
                    assert resp.status == 204
                    assert resp.headers.get("Access-Control-Allow-Origin") == "*"
                    assert "POST" in resp.headers.get("Access-Control-Allow-Methods", "")

                async with session.post(
                    f"{base_url}/clip",
                    json={
                        "show_title": "Drama Test",
                        "episode": "EP02",
                        "start_sec": 30.0,
                        "end_sec": 33.2,
                        "zh_text": "你好，朋友！",
                        "pinyin": "nǐ hǎo, péng you!",
                        "en_text": "Hello, friend!",
                        "video_url": "",
                        "frame_data_url": f"data:image/png;base64,{_TINY_PNG_B64}",
                        "send_to_anki": True,
                    },
                ) as resp:
                    assert resp.status == 200
                    assert resp.headers.get("Access-Control-Allow-Origin") == "*"
                    clip_data = await resp.json()
                    assert clip_data["ok"] is True
                    assert clip_data["vault_count"] == 1
                    assert clip_data["anki_note_id"] == 987654
                    assert clip_data["anki_status"] == "added"

                assert [call["action"] for call in anki_calls] == [
                    "createDeck",
                    "storeMediaFile",
                    "addNote",
                ]

                async with session.post(f"{base_url}/clip", json={"zh_text": ""}) as resp:
                    assert resp.status == 400
                    err_data = await resp.json()
                    assert err_data["ok"] is False

                async with session.get(f"{base_url}/clips") as resp:
                    assert resp.status == 200
                    clips_data = await resp.json()
                    assert clips_data["ok"] is True
                    assert clips_data["total"] == 1
                    assert len(clips_data["clips"]) == 1

                async with session.ws_connect(f"ws://127.0.0.1:{port}/") as ws:
                    first_msg = json.loads(await ws.receive_str())
                    second_msg = json.loads(await ws.receive_str())
                    assert first_msg["type"] == "status"
                    assert second_msg["type"] == "lookahead_status"

                    await ws.send_str(
                        json.dumps(
                            {
                                "type": "save_clip",
                                "request_id": "req-1",
                                "payload": {
                                    "start_sec": 1.0,
                                    "end_sec": 2.5,
                                    "zh_text": "我们一起走吧",
                                    "send_to_anki": False,
                                },
                            }
                        )
                    )
                    clip_ws_resp = json.loads(await ws.receive_str())
                    assert clip_ws_resp["type"] == "clip_result"
                    assert clip_ws_resp["request_id"] == "req-1"
                    assert clip_ws_resp["ok"] is True
                    assert clip_ws_resp["vault_count"] == 2

                async with session.ws_connect(f"ws://127.0.0.1:{port}/ws") as ws2:
                    msg = json.loads(await ws2.receive_str())
                    assert msg["type"] == "status"
        finally:
            await runner.cleanup()
            await anki_runner.cleanup()

    asyncio.run(scenario())
