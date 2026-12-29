from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import socket
import sqlite3
import time
from pathlib import Path
from typing import Any

import aiohttp
import numpy as np
import pytest
from aiohttp import web
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import asr_sidecar.__main__ as cli_module
import asr_sidecar.doctor as doctor_module
import asr_sidecar.engine as engine_module
import asr_sidecar.media as media_module
import asr_sidecar.security as security_module
import asr_sidecar.setup_api as setup_api_module
import asr_sidecar.transcriber as transcriber_module
from asr_sidecar.audio import pcm16_bytes_to_mono_16k
from asr_sidecar.clipper import SceneClipper
from asr_sidecar.dictionary import (
    CedictDictionary,
    numbered_pinyin_to_marked,
    parse_cedict_lines,
)
from asr_sidecar.doctor import format_doctor_report, run_doctor
from asr_sidecar.engine import EngineConfig, LiveMandarinEngine
from asr_sidecar.evals import (
    NlpEvalSuite,
    classify_asr_error,
    compute_cer,
    compute_wer,
    format_eval_markdown,
    load_nlp_eval_report,
    run_nlp_eval,
)
from asr_sidecar.glossary import (
    apply_glossary,
    apply_glossary_to_cue,
    build_whisper_prompt,
    parse_glossary,
)
from asr_sidecar.japanese import (
    JapaneseDictionary,
    contains_kanji,
    deinflect_japanese,
)
from asr_sidecar.korean import (
    KoreanDictionary,
    deinflect_korean,
    romanize_korean,
)
from asr_sidecar.languages import (
    LanguageCode,
    contains_target_script,
    get_language_pack,
    list_language_packs,
)
from asr_sidecar.lookahead import (
    BOUNDARY_OVERLAP_SEC,
    LOOKAHEAD_HORIZON_SEC,
    VAD_MAX_SPEECH_DURATION_SEC,
    VAD_MIN_SILENCE_DURATION_SEC,
    VAD_MIN_SPEECH_DURATION_SEC,
    VAD_THRESHOLD,
    VodLookaheadEngine,
    covered_until,
    merge_intervals,
    merge_timed_cues,
    plan_next_chunk,
    transcribe_pcm_to_cues,
)
from asr_sidecar.media import (
    AUDIO_FILTER_ARGS,
    build_ffmpeg_header_args,
    clear_audio_stream_cache,
    ffmpeg_source_label,
    is_resolvable_watch_url,
    resolve_audio_stream,
    resolve_ffmpeg_binary,
)
from asr_sidecar.models import SENSEVOICE_DIR_NAME, ModelPaths
from asr_sidecar.native_host import (
    handle_native_command,
    read_native_message,
    write_native_message,
)
from asr_sidecar.protocol import (
    CaptionEvent,
    ClipRecord,
    ClipRequest,
    StatusEvent,
    SyncPlaybackCommand,
    TabAudioControlCommand,
    TimedCue,
    TimedTokenSpan,
    clean_sensevoice_text,
    contains_hanzi,
)
from asr_sidecar.segmenter import HARD_MAX_HANZI, segment_utterance_to_learner_cues
from asr_sidecar.server import AsrWebSocketServer
from asr_sidecar.tab_audio import TabAudioPipeline
from asr_sidecar.transcriber import SenseVoiceTranscriber

_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7Z0sQAAAAASUVORK5CYII="
)


def _mock_public_getaddrinfo(
    _host: str,
    _port: Any,
    *_args: Any,
    **_kwargs: Any,
) -> list[Any]:
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


def _mock_validate_passthrough(
    url: str,
    allow_local_media: bool = False,
    **_kwargs: Any,
) -> str:
    return security_module.validate_media_url(url, allow_private=allow_local_media)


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
    assert LOOKAHEAD_HORIZON_SEC == 60.0

    first = plan_next_chunk([], current_time=100.0, duration=2000.0)
    assert first == (100.0, 120.0)

    second = plan_next_chunk([(100.0, 120.0)], current_time=100.0, duration=2000.0)
    assert second == (120.0, 160.0)

    sliver = plan_next_chunk([(100.0, 155.0)], current_time=100.0, duration=2000.0)
    assert sliver is None

    tail = plan_next_chunk([(1950.0, 1995.0)], current_time=1950.0, duration=2000.0)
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
    assert jiantan.simplified == "健谈"
    assert jiantan.pinyin == "jiàn tán"
    assert jiantan.reading == "jiàn tán"
    assert jiantan.romanization == "jiàn tán"
    assert jiantan.hsk_level == 6
    assert jiantan.level_label == "HSK 6"
    assert len(jiantan.definitions) >= 1
    sentence = "因为顾叔叔很健谈，喜欢手冲咖啡！"
    for seg in segments:
        assert sentence[seg.start_idx : seg.end_idx] == seg.text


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
            data_dir=tmp_path / "data",
            anki_url=f"http://127.0.0.1:{anki_port}",
            auto_download_dict=False,
        )
        assert server.port == 8766
        assert server.auth_token is not None
        auth_token = server.auth_token

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            ext_headers = {
                "Origin": "moz-extension://test-companion-id",
                "Authorization": f"Bearer {auth_token}",
            }
            bearer_only = {"Authorization": f"Bearer {auth_token}"}
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{base_url}/state", headers=ext_headers) as resp:
                    assert resp.status == 200
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "moz-extension://test-companion-id"
                    )
                    assert resp.headers.get("Access-Control-Allow-Private-Network") is None
                    state_data = await resp.json()
                    assert state_data["engine"] == "sensevoice"
                    assert state_data["live_mode"] == "sensevoice"
                    assert state_data["live_audio_enabled"] is False
                    assert state_data["status"]["device_name"] == "lookahead-only"

                async with session.get(
                    f"{base_url}/dict",
                    params={"text": "你好，很健谈"},
                    headers=ext_headers,
                ) as resp:
                    assert resp.status == 200
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "moz-extension://test-companion-id"
                    )
                    dict_data = await resp.json()
                    assert dict_data["ok"] is True
                    assert any(seg["text"] == "健谈" for seg in dict_data["segments"])

                async with session.options(f"{base_url}/clip", headers=ext_headers) as resp:
                    assert resp.status == 204
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "moz-extension://test-companion-id"
                    )
                    assert "POST" in resp.headers.get("Access-Control-Allow-Methods", "")

                async with session.post(
                    f"{base_url}/clip",
                    headers=ext_headers,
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
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "moz-extension://test-companion-id"
                    )
                    clip_data = await resp.json()
                    assert clip_data["ok"] is True
                    assert clip_data["vault_count"] == 1
                    assert clip_data["clip_number"] == 1
                    assert clip_data["anki_note_id"] == 987654
                    assert clip_data["anki_sent"] is True
                    assert clip_data["anki_status"] == "added"

                assert [call["action"] for call in anki_calls] == [
                    "createDeck",
                    "storeMediaFile",
                    "addNote",
                ]

                async with session.post(
                    f"{base_url}/clip",
                    headers=bearer_only,
                    json={"zh_text": ""},
                ) as resp:
                    assert resp.status == 400
                    err_data = await resp.json()
                    assert err_data["ok"] is False

                async with session.get(f"{base_url}/clips", headers=bearer_only) as resp:
                    assert resp.status == 200
                    clips_data = await resp.json()
                    assert clips_data["ok"] is True
                    assert clips_data["total"] == 1
                    assert len(clips_data["clips"]) == 1

                async with session.post(
                    f"{base_url}/api/auth/ws-ticket",
                    headers=bearer_only,
                ) as t_resp:
                    assert t_resp.status == 200
                    ticket_1 = (await t_resp.json())["ticket"]

                async with session.ws_connect(
                    f"ws://127.0.0.1:{port}/?ticket={ticket_1}"
                ) as ws:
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

                async with session.ws_connect(
                    f"ws://127.0.0.1:{port}/ws",
                    headers=bearer_only,
                ) as ws2:
                    msg = json.loads(await ws2.receive_str())
                    assert msg["type"] == "status"
        finally:
            await runner.cleanup()
            await anki_runner.cleanup()

    asyncio.run(scenario())


_MANDARIN_HANZI = (
    "你好我他她们的了是不在有个人这中大为上个国以要来就到说们生于会着也子时年得可下自之"
)
_MANDARIN_PUNCT = "，。？！、；"


@st.composite
def _mandarin_utterance_strategy(
    draw: st.DrawFn,
) -> tuple[list[str], list[float], str, float, float]:
    length = draw(st.integers(min_value=1, max_value=45))
    chars = draw(
        st.lists(
            st.sampled_from(list(_MANDARIN_HANZI + _MANDARIN_PUNCT)),
            min_size=length,
            max_size=length,
        )
    )
    if not any("\u4e00" <= ch <= "\u9fff" for ch in chars):
        idx = draw(st.integers(min_value=0, max_value=len(chars) - 1))
        chars[idx] = draw(st.sampled_from(list(_MANDARIN_HANZI)))

    deltas = draw(
        st.lists(
            st.floats(min_value=0.0, max_value=0.45, allow_nan=False, allow_infinity=False),
            min_size=len(chars),
            max_size=len(chars),
        )
    )
    timestamps: list[float] = []
    acc = 0.0
    for d in deltas:
        acc += d
        timestamps.append(round(acc, 3))

    seg_start = draw(
        st.floats(min_value=0.0, max_value=3600.0, allow_nan=False, allow_infinity=False)
    )
    extra_tail = draw(
        st.floats(min_value=0.3, max_value=4.0, allow_nan=False, allow_infinity=False)
    )
    seg_end = round(seg_start + acc + extra_tail, 3)
    return chars, timestamps, "".join(chars), round(seg_start, 3), seg_end


@settings(max_examples=120, deadline=None)
@given(data=_mandarin_utterance_strategy())
def test_property_segment_utterance_invariants(
    data: tuple[list[str], list[float], str, float, float],
) -> None:
    tokens, timestamps, text, seg_start, seg_end = data
    cues = segment_utterance_to_learner_cues(
        raw_tokens=tokens,
        raw_timestamps=timestamps,
        fallback_text=text,
        seg_start_sec=seg_start,
        seg_end_sec=seg_end,
    )

    expected_hanzi = "".join(ch for ch in text if "\u4e00" <= ch <= "\u9fff")
    actual_hanzi = "".join(
        ch for cue in cues for ch in cue.text if "\u4e00" <= ch <= "\u9fff"
    )
    assert actual_hanzi == expected_hanzi
    assert len(cues) >= 1

    for prev, nxt in zip(cues, cues[1:], strict=False):
        assert prev.end_sec <= nxt.start_sec

    for cue in cues:
        assert cue.start_sec < cue.end_sec
        cue_hanzi = sum(1 for ch in cue.text if "\u4e00" <= ch <= "\u9fff")
        assert cue_hanzi <= HARD_MAX_HANZI
        assert len(cue.tokens) >= 1
        for tok in cue.tokens:
            assert cue.start_sec <= tok.start_sec <= tok.end_sec <= cue.end_sec
        for prev_tok, next_tok in zip(cue.tokens, cue.tokens[1:], strict=False):
            assert prev_tok.end_sec <= next_tok.start_sec


@st.composite
def _lookahead_plan_strategy(
    draw: st.DrawFn,
) -> tuple[list[tuple[float, float]], float, float]:
    duration = draw(
        st.floats(min_value=5.0, max_value=3600.0, allow_nan=False, allow_infinity=False)
    )
    current_time = draw(
        st.floats(min_value=0.0, max_value=duration, allow_nan=False, allow_infinity=False)
    )
    num_intervals = draw(st.integers(min_value=0, max_value=10))
    raw_intervals: list[tuple[float, float]] = []
    for _ in range(num_intervals):
        a = draw(
            st.floats(min_value=0.0, max_value=duration, allow_nan=False, allow_infinity=False)
        )
        b = draw(
            st.floats(min_value=a, max_value=duration, allow_nan=False, allow_infinity=False)
        )
        if b - a >= 0.1:
            raw_intervals.append((a, b))
    raw_intervals.sort(key=lambda pair: (pair[0], pair[1]))
    return raw_intervals, current_time, duration


@settings(max_examples=200, deadline=None)
@given(data=_lookahead_plan_strategy())
def test_property_plan_next_chunk_invariants(
    data: tuple[list[tuple[float, float]], float, float],
) -> None:
    intervals, current_time, duration = data
    planned = plan_next_chunk(intervals, current_time=current_time, duration=duration)
    if planned is None:
        return

    s, e = planned
    assert 0.0 <= s < e <= duration
    assert s >= current_time

    if s > current_time + 20.0 and e < duration - 0.5:
        assert (e - s) >= 15.0 - 1e-9

    merged = merge_intervals(intervals)
    for a, b in merged:
        assert not (a <= s < b)
        if a > s:
            assert e <= a + BOUNDARY_OVERLAP_SEC + 1e-6


def test_clipper_sqlite_vault_constraints_and_legacy_jsonl_migration(tmp_path: Path) -> None:
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    legacy_1 = ClipRecord(
        clip_id="legacy_001",
        created_at_ms=1_700_000_001_000,
        show_title="Drama A",
        episode="EP01",
        start_sec=10.0,
        end_sec=13.5,
        zh_text="你好，世界。",
        pinyin="nǐ hǎo, shì jiè.",
        en_text="Hello, world.",
        video_url="",
        page_origin="https://kisskh.co",
        audio_path="",
        image_path="",
        anki_note_id=None,
        anki_status="skipped",
    )
    legacy_2 = ClipRecord(
        clip_id="legacy_002",
        created_at_ms=1_700_000_002_000,
        show_title="Drama A",
        episode="EP01",
        start_sec=20.0,
        end_sec=24.0,
        zh_text="我们一起走吧。",
        pinyin="wǒ men yī qǐ zǒu ba.",
        en_text="Let's go together.",
        video_url="",
        page_origin="https://kisskh.co",
        audio_path="",
        image_path="",
        anki_note_id=12345,
        anki_status="added",
    )
    jsonl_path = clips_dir / "vault.jsonl"
    jsonl_path.write_text(
        legacy_1.model_dump_json() + "\nnot-valid-json\n" + legacy_2.model_dump_json() + "\n",
        encoding="utf-8",
    )

    clipper = SceneClipper(clips_dir=clips_dir)
    db_path = clips_dir / "vault.db"
    assert clipper.vault_path == db_path
    assert db_path.exists()

    with sqlite3.connect(db_path) as conn:
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    assert journal_mode == "wal"

    records, total = clipper.list_clips(limit=50)
    assert total == 2
    assert [r.clip_id for r in records] == ["legacy_002", "legacy_001"]

    reopened = SceneClipper(clips_dir=clips_dir)
    records_after_reopen, total_after_reopen = reopened.list_clips(limit=50)
    assert total_after_reopen == 2
    assert [r.clip_id for r in records_after_reopen] == ["legacy_002", "legacy_001"]

    legacy_3 = legacy_2.model_copy(
        update={
            "clip_id": "legacy_003",
            "created_at_ms": 1_700_000_003_000,
            "zh_text": "明天见。",
        }
    )
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(legacy_3.model_dump_json() + "\n")

    reopened_incremental = SceneClipper(clips_dir=clips_dir)
    records_inc, total_inc = reopened_incremental.list_clips(limit=50)
    assert total_inc == 3
    assert [r.clip_id for r in records_inc] == ["legacy_003", "legacy_002", "legacy_001"]

    with pytest.raises(ValidationError):
        ClipRequest(
            start_sec=15.0,
            end_sec=10.0,
            zh_text="时间顺序错误",
        )

    with sqlite3.connect(db_path) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO clips (
                clip_id, created_at_ms, show_title, episode, start_sec, end_sec,
                zh_text, pinyin, en_text, video_url, page_origin, audio_path,
                image_path, anki_note_id, anki_status
            ) VALUES (
                'bad_order', 1, '', '', 15.0, 10.0, '时间顺序错误',
                '', '', '', '', '', '', NULL, 'skipped'
            )
            """
        )

    with pytest.raises(sqlite3.IntegrityError):
        reopened_incremental.save_clip(
            ClipRequest(
                start_sec=5.0,
                end_sec=7.0,
                zh_text="   ",
            )
        )

    with sqlite3.connect(db_path) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO clips (
                clip_id, created_at_ms, show_title, episode, start_sec, end_sec,
                zh_text, pinyin, en_text, video_url, page_origin, audio_path,
                image_path, anki_note_id, anki_status
            ) VALUES (
                'legacy_001', 1, '', '', 1.0, 2.0, '重复', '', '', '', '', '', '', NULL, 'skipped'
            )
            """
        )


def test_engine_non_windows_live_audio_emits_error_without_crash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses: list[StatusEvent] = []
    monkeypatch.setattr(engine_module, "_pyaudio", None)

    engine = LiveMandarinEngine(
        config=EngineConfig(models_root=tmp_path / "models"),
        on_caption=lambda _ev: None,
        on_status=statuses.append,
    )
    assert engine.is_available is False
    engine.start()
    assert len(statuses) == 1
    assert statuses[0].state == "error"
    assert "WASAPI" in statuses[0].detail

    server = AsrWebSocketServer(
        models_root=tmp_path / "models",
        clips_dir=tmp_path / "clips",
        auto_download_dict=False,
    )
    asyncio.run(server.set_live_audio(True))
    assert server.live_audio_enabled is False


def test_server_branding_and_lan_host_binding(tmp_path: Path) -> None:
    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            host="0.0.0.0",
            port=0,
            clips_dir=tmp_path / "clips",
            auto_download_dict=False,
        )
        assert server.host == "0.0.0.0"

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", 0)
        await site.start()
        port = _bound_port(site)
        try:
            async with aiohttp.ClientSession() as session, session.get(
                f"http://127.0.0.1:{port}/health"
            ) as resp:
                assert resp.status == 200
                assert resp.headers.get("Access-Control-Allow-Origin") is None
                payload = await resp.json()
                assert payload["ok"] is True
                assert payload["service"] == "pinyin-stream-sidecar"
                assert payload["version"] == "3.3.0"
                assert payload["schema_version"] == 2
                assert payload["auth_required"] is True
                assert payload["models_ready"] is False
                assert payload["active_ws_clients"] == 0
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_is_resolvable_watch_url_classification() -> None:
    watch_urls = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=abc123&t=42s",
        "https://www.youtube.com/shorts/xyz789",
        "https://youtu.be/dQw4w9WgXcQ?si=test",
        "https://www.bilibili.com/video/BV1xx411c7mD/",
        "https://www.bilibili.com/bangumi/play/ep123456",
        "https://vimeo.com/123456789",
        "https://player.vimeo.com/video/123456789",
        "https://www.twitch.tv/videos/9876543210",
    ]
    for url in watch_urls:
        assert is_resolvable_watch_url(url) is True, url

    direct_urls = [
        "https://cdn.example.com/episodes/ep01.mp4",
        "https://hls.example.com/stream/master.m3u8?token=abc",
        "https://media.example.com/clip.webm",
        "https://media.example.com/movie.mkv",
        "https://dash.example.com/manifest.mpd",
        "https://pub-1234567890abcdef.r2.dev/drama/ep01.mp4",
        "https://pub-1234567890abcdef.r2.dev/drama/ep01",
        "https://www.youtube.com/",
        "https://vimeo.com/",
        "not-a-url",
        "",
    ]
    for url in direct_urls:
        assert is_resolvable_watch_url(url) is False, url


def test_resolve_ffmpeg_binary_system_and_imageio_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_bin = resolve_ffmpeg_binary()
    assert isinstance(real_bin, str) and len(real_bin) > 0

    def _which_system(_name: str) -> str:
        return "/usr/bin/ffmpeg"

    def _which_none(_name: str) -> None:
        return None

    monkeypatch.setattr(media_module.shutil, "which", _which_system)
    assert resolve_ffmpeg_binary() == "/usr/bin/ffmpeg"
    assert ffmpeg_source_label() == "system PATH"

    monkeypatch.setattr(media_module.shutil, "which", _which_none)

    class _FakeImageioFfmpeg:
        @staticmethod
        def get_ffmpeg_exe() -> str:
            return "/bundled/imageio/ffmpeg"

    orig_import = media_module.importlib.import_module

    def _fake_import_bundled(name: str) -> Any:
        if name == "imageio_ffmpeg":
            return _FakeImageioFfmpeg
        return orig_import(name)

    monkeypatch.setattr(media_module.importlib, "import_module", _fake_import_bundled)
    assert resolve_ffmpeg_binary() == "/bundled/imageio/ffmpeg"
    assert ffmpeg_source_label() == "bundled imageio-ffmpeg"

    def _fake_import_missing(name: str) -> Any:
        if name == "imageio_ffmpeg":
            raise ImportError("no imageio_ffmpeg")
        return orig_import(name)

    monkeypatch.setattr(media_module.importlib, "import_module", _fake_import_missing)
    assert resolve_ffmpeg_binary() == "ffmpeg"
    assert ffmpeg_source_label() == "missing"


def test_resolve_audio_stream_caching_and_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_audio_stream_cache()
    monkeypatch.setattr(security_module.socket, "getaddrinfo", _mock_public_getaddrinfo)
    monkeypatch.setattr(
        media_module,
        "resolve_and_validate_media_url",
        _mock_validate_passthrough,
    )

    direct = resolve_audio_stream(
        "https://pub-abc.r2.dev/ep01.mp4",
        page_origin="https://kisskh.co",
    )
    assert direct.resolved_from_watch_url is False
    assert direct.audio_url == "https://pub-abc.r2.dev/ep01.mp4"
    assert direct.http_headers["Referer"] == "https://kisskh.co/"
    assert direct.http_headers["Origin"] == "https://kisskh.co"

    extract_calls: list[str] = []

    class _FakeYoutubeDL:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.opts = opts

        def __enter__(self) -> _FakeYoutubeDL:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
            assert download is False
            extract_calls.append(url)
            if "broken" in url:
                raise ValueError("video unavailable")
            return {
                "url": "https://rr1---sn-test.googlevideo.com/videoplayback?id=1",
                "title": "Mandarin Drama Clip",
                "http_headers": {
                    "User-Agent": "TestAgent/1.0",
                    "Referer": "https://www.youtube.com/",
                    "Accept": "*/*",
                },
            }

    class _FakeYtDlpModule:
        YoutubeDL = _FakeYoutubeDL

    orig_import = media_module.importlib.import_module

    def _fake_import_ytdlp(name: str) -> Any:
        if name == "yt_dlp":
            return _FakeYtDlpModule
        return orig_import(name)

    monkeypatch.setattr(media_module.importlib, "import_module", _fake_import_ytdlp)

    watch_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    resolving_events: list[str] = []
    first = resolve_audio_stream(
        watch_url,
        page_origin="https://www.youtube.com",
        on_resolving=lambda: resolving_events.append("resolving"),
    )
    second = resolve_audio_stream(
        watch_url,
        page_origin="https://www.youtube.com",
        on_resolving=lambda: resolving_events.append("resolving"),
    )

    assert len(extract_calls) == 1
    assert resolving_events == ["resolving"]
    assert first.resolved_from_watch_url is True
    assert first.audio_url == "https://rr1---sn-test.googlevideo.com/videoplayback?id=1"
    assert first.title == "Mandarin Drama Clip"
    assert first.http_headers["User-Agent"] == "TestAgent/1.0"
    assert first.http_headers["Referer"] == "https://www.youtube.com/"
    assert second == first

    header_args = build_ffmpeg_header_args(first.http_headers)
    assert "-user_agent" in header_args
    assert "TestAgent/1.0" in header_args
    assert "-headers" in header_args
    headers_idx = header_args.index("-headers")
    assert "Referer: https://www.youtube.com/\r\n" in header_args[headers_idx + 1]

    with pytest.raises(RuntimeError, match="yt-dlp failed"):
        resolve_audio_stream("https://www.youtube.com/watch?v=broken")

    clear_audio_stream_cache()


def test_doctor_diagnostics_and_report_formatting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_sidecar_port = sock.getsockname()[1]

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        unused_anki_port = sock.getsockname()[1]

    models_root = tmp_path / "models"
    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sv_dir.mkdir(parents=True, exist_ok=True)
    (sv_dir / "model.int8.onnx").write_bytes(b"stub")
    (sv_dir / "tokens.txt").write_text("a\n", encoding="utf-8")
    (models_root / "silero_vad.onnx").write_bytes(b"stub")
    (models_root / "cedict_ts.u8").write_text("你 你 [ni3] /you/\n", encoding="utf-8")

    report = run_doctor(
        models_root=models_root,
        port=unused_sidecar_port,
        anki_url=f"http://127.0.0.1:{unused_anki_port}",
    )
    assert report["ok"] is True
    assert report["python"]["ok"] is True
    assert report["ffmpeg"]["ok"] is True
    assert report["yt_dlp"]["ok"] is True
    assert report["models"]["ok"] is True
    assert report["cedict"]["ok"] is True
    assert report["sidecar_port"]["port"] == unused_sidecar_port
    assert report["sidecar_port"]["listening"] is False
    assert report["anki_connect"]["reachable"] is False

    formatted = format_doctor_report(report)
    assert "pinyin-stream doctor" in formatted
    assert "Python" in formatted
    assert "ffmpeg" in formatted
    assert "yt-dlp" in formatted
    assert "ASR Models" in formatted
    assert "CC-CEDICT" in formatted
    assert "Live WASAPI" in formatted
    assert "Sidecar Port" in formatted
    assert "AnkiConnect" in formatted
    assert "Core runtime ready." in formatted

    def _always_listening(_host: str, _port: int) -> bool:
        return True

    monkeypatch.setattr(doctor_module, "is_port_listening", _always_listening)
    running_report = run_doctor(
        models_root=tmp_path / "empty_models",
        port=unused_sidecar_port,
        anki_url=f"http://127.0.0.1:{unused_anki_port}",
    )
    assert running_report["sidecar_port"]["listening"] is True
    assert running_report["models"]["ok"] is False
    assert running_report["cedict"]["ok"] is False
    running_text = format_doctor_report(running_report)
    assert "already running" in running_text
    assert "SenseVoice=missing" in running_text


def _make_sine_pcm16(duration_sec: float, sample_rate: int = 16_000, freq: float = 440.0) -> bytes:
    frames = int(sample_rate * duration_sec)
    t = np.linspace(0.0, duration_sec, frames, endpoint=False)
    samples = (np.sin(2.0 * np.pi * freq * t) * 14_000).astype(np.int16)
    return samples.tobytes()


def test_language_packs_and_script_detection() -> None:
    packs_ready = list_language_packs(cedict_ready=True)
    packs_unready = list_language_packs(cedict_ready=False)
    assert [p.code for p in packs_ready] == ["zh", "ja", "ko", "yue", "auto"]
    by_code = {p.code: p for p in packs_ready}
    assert by_code["zh"].dictionary_ready is True
    assert packs_unready[0].dictionary_ready is False
    assert by_code["ja"].dictionary_ready is True
    assert by_code["ja"].dictionary_name == "JMdict"
    assert by_code["ja"].reading_system == "Furigana"
    assert by_code["ko"].dictionary_ready is True
    assert by_code["ko"].dictionary_name == "KengDic"
    assert by_code["ko"].reading_system == "Revised Romanization"
    assert by_code["yue"].dictionary_ready is False
    assert by_code["auto"].dictionary_ready is False

    assert get_language_pack("ja").sensevoice_code == "ja"
    assert get_language_pack("yue").whisper_code == "zh"
    assert get_language_pack("auto").whisper_code is None
    assert get_language_pack("unknown").code == "zh"

    assert contains_target_script("今天天气不错", "zh") is True
    assert contains_target_script("こんにちは", "zh") is False
    assert contains_target_script("佢喺度做乜", "yue") is True
    assert contains_target_script("hello", "yue") is False

    assert contains_target_script("こんにちは", "ja") is True
    assert contains_target_script("カタカナ", "ja") is True
    assert contains_target_script("東京", "ja") is True
    assert contains_target_script("안녕하세요", "ja") is False
    assert contains_target_script("hello", "ja") is False

    assert contains_target_script("안녕하세요", "ko") is True
    assert contains_target_script("ㅋㅋㅋ", "ko") is True
    assert contains_target_script("你好", "ko") is False
    assert contains_target_script("hello", "ko") is False

    assert contains_target_script("你好", "auto") is True
    assert contains_target_script("あ", "auto") is True
    assert contains_target_script("Hello world", "auto") is True
    assert contains_target_script("a", "auto") is False
    assert contains_target_script("12345!", "auto") is False
    assert contains_target_script("", "auto") is False


def test_segmenter_supports_japanese_and_korean_utterances() -> None:
    ja_text = "今日はとてもいい天気ですね、公園へ散歩に行きましょう！"
    ja_tokens = list(ja_text)
    ja_ts = [round(i * 0.14, 2) for i in range(len(ja_tokens))]
    ja_cues = segment_utterance_to_learner_cues(
        raw_tokens=ja_tokens,
        raw_timestamps=ja_ts,
        fallback_text=ja_text,
        seg_start_sec=10.0,
        seg_end_sec=15.0,
        language="ja",
    )
    assert len(ja_cues) >= 2
    assert "".join(c.text for c in ja_cues) == ja_text
    for prev, nxt in zip(ja_cues, ja_cues[1:], strict=False):
        assert prev.end_sec <= nxt.start_sec
    for cue in ja_cues:
        assert len(cue.tokens) == len(cue.text)
        assert "".join(t.text for t in cue.tokens) == cue.text
        for tok in cue.tokens:
            assert cue.start_sec <= tok.start_sec <= tok.end_sec <= cue.end_sec
        for p_tok, n_tok in zip(cue.tokens, cue.tokens[1:], strict=False):
            assert p_tok.end_sec <= n_tok.start_sec

    ko_text = "안녕하세요, 오늘 날씨가 정말 좋네요. 같이 커피 마실까요?"
    ko_tokens = list(ko_text)
    ko_ts = [round(i * 0.12, 2) for i in range(len(ko_tokens))]
    ko_cues = segment_utterance_to_learner_cues(
        raw_tokens=ko_tokens,
        raw_timestamps=ko_ts,
        fallback_text=ko_text,
        seg_start_sec=20.0,
        seg_end_sec=26.0,
        language="ko",
    )
    assert len(ko_cues) >= 2
    expected_hangul = "".join(ch for ch in ko_text if "\uac00" <= ch <= "\ud7af")
    actual_hangul = "".join(ch for c in ko_cues for ch in c.text if "\uac00" <= ch <= "\ud7af")
    assert actual_hangul == expected_hangul
    for prev, nxt in zip(ko_cues, ko_cues[1:], strict=False):
        assert prev.end_sec <= nxt.start_sec
    for cue in ko_cues:
        assert len(cue.tokens) >= 1
        for tok in cue.tokens:
            assert cue.start_sec <= tok.start_sec <= tok.end_sec <= cue.end_sec
        for p_tok, n_tok in zip(cue.tokens, cue.tokens[1:], strict=False):
            assert p_tok.end_sec <= n_tok.start_sec


def test_sensevoice_lazy_language_cache_and_lookahead_cache_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_langs: list[str] = []

    class _FakeResult:
        def __init__(self, lang: str) -> None:
            self.text = f"<|{lang}|>テスト" if lang == "ja" else f"<|{lang}|>你好"
            self.tokens = list("テスト" if lang == "ja" else "你好")
            self.timestamps = [0.0, 0.2, 0.4] if lang == "ja" else [0.0, 0.2]

    class _FakeStream:
        def __init__(self, lang: str) -> None:
            self.result = _FakeResult(lang)

        def accept_waveform(self, _sr: int, _samples: list[float]) -> None:
            return None

    class _FakeRecognizer:
        def __init__(self, lang: str) -> None:
            self.lang = lang

        def create_stream(self) -> _FakeStream:
            return _FakeStream(self.lang)

        def decode_stream(self, _stream: _FakeStream) -> None:
            return None

    class _FakeOfflineRecognizer:
        @staticmethod
        def from_sense_voice(**kwargs: Any) -> _FakeRecognizer:
            lang = str(kwargs["language"])
            created_langs.append(lang)
            return _FakeRecognizer(lang)

    class _FakeSherpa:
        OfflineRecognizer = _FakeOfflineRecognizer

    monkeypatch.setattr(transcriber_module, "_sherpa", _FakeSherpa)
    paths = ModelPaths(
        sensevoice_model=tmp_path / "model.int8.onnx",
        sensevoice_tokens=tmp_path / "tokens.txt",
        silero_vad=tmp_path / "silero_vad.onnx",
        model_name="SenseVoiceSmall-int8",
    )
    transcriber = SenseVoiceTranscriber(model_paths=paths, language="zh")
    samples = np.ones(1600, dtype=np.float32) * 0.1
    assert transcriber.transcribe(samples, language="zh").text == "你好"
    assert transcriber.transcribe_chunk(samples, language="ja").text == "テスト"
    assert transcriber.transcribe_chunk(samples, language="ja").text == "テスト"
    assert transcriber.transcribe_chunk(samples, language="ko").text == "你好"
    assert transcriber.transcribe_chunk(samples, language="yue").text == "你好"
    assert created_langs == ["zh", "ja", "ko", "yue"]

    engine = VodLookaheadEngine(
        models_root=tmp_path / "models",
        cache_dir=tmp_path / "cache",
        on_cues=lambda _ev: None,
        on_status=lambda _ev: None,
    )
    zh_path = engine._cache_path("ep-1", "zh")  # pyright: ignore[reportPrivateUsage]
    default_path = engine._cache_path("ep-1")  # pyright: ignore[reportPrivateUsage]
    ja_path = engine._cache_path("ep-1", "ja")  # pyright: ignore[reportPrivateUsage]
    ko_path = engine._cache_path("ep-1", "ko")  # pyright: ignore[reportPrivateUsage]
    assert zh_path == default_path
    assert zh_path != ja_path
    assert ja_path != ko_path

    cmd_default = SyncPlaybackCommand.model_validate(
        {
            "type": "sync_playback",
            "episode_key": "ep-1",
            "video_url": "https://cdn.example.com/ep1.m3u8",
            "current_time": 0.0,
            "duration": 100.0,
        }
    )
    assert cmd_default.language == "zh"
    tab_cmd = TabAudioControlCommand.model_validate(
        {"type": "tab_audio_control", "active": True, "language": "ja", "sample_rate": 16000}
    )
    assert tab_cmd.language == "ja"


def test_tab_audio_pipeline_mock_decoder_lifecycle(tmp_path: Path) -> None:
    captions: list[CaptionEvent] = []
    decoded_langs: list[LanguageCode] = []

    def mock_decoder(_samples: np.ndarray[Any, np.dtype[np.float32]], lang: LanguageCode) -> str:
        decoded_langs.append(lang)
        if lang == "ja":
            return "おはようございます"
        return "今天天气真好"

    pipeline = TabAudioPipeline(
        models_root=tmp_path / "models",
        on_caption=captions.append,
        decoder=mock_decoder,
        window_sec=0.5,
        min_audio_sec=0.25,
    )

    pcm_chunk = _make_sine_pcm16(0.6)
    assert pipeline.is_active is False
    assert pipeline.feed_pcm16(pcm_chunk) is False
    assert captions == []

    pipeline.start(language="zh", sample_rate=16_000)
    assert pipeline.is_active is True
    assert pipeline.feed_pcm16(pcm_chunk) is True

    deadline = time.monotonic() + 3.0
    while len(captions) < 1 and time.monotonic() < deadline:
        time.sleep(0.02)

    assert len(captions) >= 1
    assert captions[0].text == "今天天气真好"
    assert captions[0].is_final is True
    assert decoded_langs[0] == "zh"

    pipeline.set_language("ja")
    assert pipeline.feed_pcm16(pcm_chunk) is True
    deadline = time.monotonic() + 3.0
    while len(captions) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(captions) >= 2
    assert captions[-1].text == "おはようございます"
    assert decoded_langs[-1] == "ja"

    pipeline.stop()
    assert pipeline.is_active is False
    count_after_stop = len(captions)
    assert pipeline.feed_pcm16(pcm_chunk) is False
    time.sleep(0.1)
    assert len(captions) == count_after_stop


def test_server_languages_endpoint_and_ws_tab_audio_roundtrip(tmp_path: Path) -> None:
    async def scenario() -> None:
        def mock_decoder(
            _samples: np.ndarray[Any, np.dtype[np.float32]],
            lang: LanguageCode,
        ) -> str:
            return "こんにちは世界" if lang == "ja" else "你好世界"

        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            clips_dir=tmp_path / "clips",
            data_dir=tmp_path / "data",
            auto_download_dict=False,
            tab_audio_decoder=mock_decoder,
        )
        assert server.auth_token is not None
        auth_headers = {"Authorization": f"Bearer {server.auth_token}"}
        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{base_url}/languages",
                    headers={
                        "Origin": "chrome-extension://test-ext-id",
                        **auth_headers,
                    },
                ) as resp:
                    assert resp.status == 200
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "chrome-extension://test-ext-id"
                    )
                    lang_data = await resp.json()
                    assert lang_data["ok"] is True
                    codes = [item["code"] for item in lang_data["languages"]]
                    assert codes == ["zh", "ja", "ko", "yue", "auto"]

                async with session.get(f"{base_url}/state", headers=auth_headers) as resp:
                    assert resp.status == 200
                    state_before = await resp.json()
                    assert state_before["tab_audio_active"] is False

                async with session.ws_connect(
                    f"ws://127.0.0.1:{port}/ws",
                    headers=auth_headers,
                ) as ws:
                    _ = await ws.receive_str()
                    _ = await ws.receive_str()

                    await ws.send_str(
                        json.dumps(
                            {
                                "type": "tab_audio_control",
                                "active": True,
                                "language": "ja",
                                "sample_rate": 16000,
                            }
                        )
                    )

                    await ws.send_bytes(_make_sine_pcm16(1.6, sample_rate=16_000))

                    received_caption: dict[str, Any] | None = None
                    for _ in range(10):
                        raw = await asyncio.wait_for(ws.receive_str(), timeout=4.0)
                        parsed = json.loads(raw)
                        if parsed.get("type") == "caption":
                            received_caption = parsed
                            break

                    assert received_caption is not None
                    assert received_caption["text"] == "こんにちは世界"
                    assert received_caption["is_final"] is True
                    assert received_caption["source"] == "tab_audio"

                    async with session.get(f"{base_url}/state", headers=auth_headers) as resp:
                        state_active = await resp.json()
                        assert state_active["tab_audio_active"] is True

                    await ws.send_str(
                        json.dumps({"type": "tab_audio_control", "active": False})
                    )
                    for _ in range(10):
                        raw = await asyncio.wait_for(ws.receive_str(), timeout=4.0)
                        parsed = json.loads(raw)
                        if parsed.get("type") == "status" and parsed.get("state") == "ready":
                            break
                    async with session.get(f"{base_url}/state", headers=auth_headers) as resp:
                        state_after = await resp.json()
                        assert state_after["tab_audio_active"] is False
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_japanese_dictionary_furigana_deinflection_jmdict_xml_and_spans(tmp_path: Path) -> None:
    assert contains_kanji("今日") is True
    assert contains_kanji("ありがとう") is False
    assert contains_kanji("コーヒー") is False

    assert "食べる" in deinflect_japanese("食べなかった")
    assert "行く" in deinflect_japanese("行きました")
    assert "飲む" in deinflect_japanese("飲んでいます")
    assert "高い" in deinflect_japanese("高かった")

    ja_dict = JapaneseDictionary(models_root=tmp_path / "models", auto_download=False)
    assert ja_dict.entry_count >= 120

    kyou_segs = ja_dict.segment_and_lookup("今日")
    assert len(kyou_segs) == 1
    assert kyou_segs[0].text == "今日"
    assert kyou_segs[0].reading == "きょう"
    assert kyou_segs[0].romanization == "kyou"
    assert kyou_segs[0].level_label == "JLPT N5"
    assert "today" in kyou_segs[0].definitions

    arigatou_segs = ja_dict.segment_and_lookup("ありがとう")
    assert len(arigatou_segs) == 1
    assert arigatou_segs[0].reading == ""
    assert arigatou_segs[0].romanization == "arigatou"
    assert arigatou_segs[0].level_label == "JLPT N5"
    assert any("thank" in d for d in arigatou_segs[0].definitions)

    sentence = "今日は食べなかった！友達と行きました。ありがとう"
    segs = ja_dict.segment_and_lookup(sentence)
    assert "".join(seg.text for seg in segs) == sentence
    for seg in segs:
        assert sentence[seg.start_idx : seg.end_idx] == seg.text

    tabe = next(seg for seg in segs if seg.text == "食べなかった")
    assert tabe.lemma == "食べる"
    assert tabe.reading == "たべなかった"
    assert tabe.romanization == "tabenakatta"
    assert tabe.level_label == "JLPT N5"
    assert "to eat" in tabe.definitions

    iki = next(seg for seg in segs if seg.text == "行きました")
    assert iki.lemma == "行く"
    assert iki.reading == "いきました"
    assert iki.level_label == "JLPT N5"

    sample_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<JMdict>
  <entry>
    <k_ele><keb>\xe6\x98\x9f\xe7\xa9\xba</keb></k_ele>
    <r_ele><reb>\xe3\x81\xbb\xe3\x81\x97\xe3\x81\x9e\xe3\x82\x89</reb></r_ele>
    <sense><gloss>starry sky</gloss></sense>
  </entry>
</JMdict>
"""
    gz_path = tmp_path / "models" / "JMdict_e.gz"
    gz_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(gz_path, "wb") as fh:
        fh.write(sample_xml)

    loaded_count = ja_dict.load_from_gz(gz_path, write_cache=True)
    assert loaded_count >= 120
    assert ja_dict.is_ready is True
    assert (tmp_path / "models" / "jmdict_index.json").exists()

    hoshizora = ja_dict.segment_and_lookup("星空")[0]
    assert hoshizora.reading == "ほしぞら"
    assert "starry sky" in hoshizora.definitions

    ja_dict_cached = JapaneseDictionary(models_root=tmp_path / "models", auto_download=False)
    ja_dict_cached.load_from_index_json()
    assert ja_dict_cached.is_ready is True
    assert "starry sky" in ja_dict_cached.segment_and_lookup("星空")[0].definitions


def test_korean_dictionary_romanization_stemming_kengdic_and_spans(tmp_path: Path) -> None:
    assert romanize_korean("안녕하세요") == "annyeonghaseyo"
    assert romanize_korean("한국어") == "hangugeo"
    assert romanize_korean("사랑해요") == "saranghaeyo"
    assert romanize_korean("먹었어요") == "meogeosseoyo"

    assert "친구" in deinflect_korean("친구가")
    assert "먹다" in deinflect_korean("먹었어요")
    assert "사랑하다" in deinflect_korean("사랑해요")
    assert "가다" in deinflect_korean("갔어요")

    ko_dict = KoreanDictionary(models_root=tmp_path / "models", auto_download=False)
    assert ko_dict.entry_count >= 120

    sentence = "친구가 오늘 커피를 먹었어요, 사랑해요!"
    segs = ko_dict.segment_and_lookup(sentence)
    assert "".join(seg.text for seg in segs) == sentence
    for seg in segs:
        assert sentence[seg.start_idx : seg.end_idx] == seg.text

    chingu = next(seg for seg in segs if seg.text == "친구가")
    assert chingu.lemma == "친구"
    assert chingu.reading == "chinguga"
    assert chingu.romanization == "chinguga"
    assert chingu.level_label == "TOPIK 1"
    assert "friend" in chingu.definitions

    meok = next(seg for seg in segs if seg.text == "먹었어요")
    assert meok.lemma == "먹다"
    assert meok.reading == "meogeosseoyo"
    assert meok.level_label == "TOPIK 1"
    assert "to eat" in meok.definitions

    sarang = next(seg for seg in segs if seg.text == "사랑해요")
    assert sarang.lemma == "사랑하다"
    assert sarang.reading == "saranghaeyo"
    assert "to love" in sarang.definitions

    tsv_path = tmp_path / "models" / "kengdic.tsv"
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    tsv_path.write_text(
        "id\tsurface\thanja\tgloss\tlevel\n1\t별빛\t\tstarlight\t3\n",
        encoding="utf-8",
    )
    ko_dict.load_from_file(tsv_path)
    assert ko_dict.is_ready is True
    starlight = ko_dict.segment_and_lookup("별빛")[0]
    assert "starlight" in starlight.definitions
    assert starlight.reading == "byeolbit"


@settings(max_examples=120, deadline=None)
@given(
    text=st.text(
        alphabet=st.one_of(
            st.characters(min_codepoint=0xAC00, max_codepoint=0xD7A3),
            st.characters(min_codepoint=0x3131, max_codepoint=0x3163),
            st.sampled_from([" ", "!", "?", "."]),
        ),
        min_size=0,
        max_size=40,
    )
)
def test_property_romanize_korean_invariants(text: str) -> None:
    first = romanize_korean(text)
    second = romanize_korean(text)
    assert first == second
    assert first.isascii()


def test_server_multilang_dict_and_setup_api(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            unused_anki_port = sock.getsockname()[1]

        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            clips_dir=tmp_path / "clips",
            data_dir=tmp_path / "data",
            anki_url=f"http://127.0.0.1:{unused_anki_port}",
            auto_download_dict=False,
        )
        assert server.auth_token is not None
        auth_headers = {"Authorization": f"Bearer {server.auth_token}"}
        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{base_url}/dict",
                    params={"text": "今日食べなかった", "lang": "ja"},
                    headers={"Origin": "moz-extension://test-id", **auth_headers},
                ) as resp:
                    assert resp.status == 200
                    assert (
                        resp.headers.get("Access-Control-Allow-Origin")
                        == "moz-extension://test-id"
                    )
                    ja_data = await resp.json()
                    assert ja_data["ok"] is True
                    assert ja_data["language"] == "ja"
                    segs = ja_data["segments"]
                    assert "".join(s["text"] for s in segs) == "今日食べなかった"
                    assert segs[0]["reading"] == "きょう"
                    assert segs[1]["lemma"] == "食べる"
                    assert segs[1]["level_label"] == "JLPT N5"

                async with session.get(
                    f"{base_url}/dict",
                    params={"text": "친구가 먹었어요", "lang": "ko"},
                    headers=auth_headers,
                ) as resp:
                    assert resp.status == 200
                    ko_data = await resp.json()
                    assert ko_data["ok"] is True
                    assert ko_data["language"] == "ko"
                    segs = ko_data["segments"]
                    assert "".join(s["text"] for s in segs) == "친구가 먹었어요"
                    assert segs[0]["lemma"] == "친구"
                    assert segs[0]["romanization"] == "chinguga"
                    assert segs[2]["lemma"] == "먹다"
                    assert segs[2]["level_label"] == "TOPIK 1"

                async with session.get(f"{base_url}/api/setup/status") as resp:
                    assert resp.status == 401

                async with session.get(
                    f"{base_url}/api/setup/status",
                    headers=auth_headers,
                ) as resp:
                    assert resp.status == 200
                    status_data = await resp.json()
                    assert status_data["ok"] is True
                    assert status_data["version"] == "3.3.0"
                    assert status_data["engine"]["ready"] is False
                    assert status_data["engine"]["models_ready"] is False
                    assert status_data["dictionaries"]["zh"]["name"] == "CC-CEDICT"
                    assert status_data["dictionaries"]["ja"]["name"] == "JMdict"
                    assert status_data["dictionaries"]["ko"]["name"] == "KengDic"
                    assert isinstance(status_data["browsers"], list)
                    assert status_data["extension_connected_clients"] == 0
                    assert "anki" in status_data
                    assert "gpu" in status_data
                    assert "os" in status_data
        finally:
            await runner.cleanup()

    asyncio.run(scenario())
    assert hasattr(setup_api_module, "build_setup_status")
    assert not hasattr(setup_api_module, "render_setup_html")
    assert not hasattr(setup_api_module, "register_firefox_native_host")


def test_eval_cer_wer_and_error_classification() -> None:
    assert compute_cer("今天没时间喝手冲咖啡。", "今天没时间喝手冲咖啡") == 0.0
    assert compute_cer("你好，世界！", "你好 世界") == 0.0
    assert compute_cer("今天没时间", "今天没时间") == 0.0
    assert compute_cer("abcd", "abxd") == pytest.approx(0.25)
    assert compute_cer("abcd", "abc") == pytest.approx(0.25)
    assert compute_cer("abcd", "abcde") == pytest.approx(0.25)
    assert compute_cer("", "") == 0.0
    assert compute_cer("", "abc") == 1.0

    assert compute_wer("hello, world!", "hello world") == 0.0
    assert compute_wer("one two three four", "one two X four") == pytest.approx(0.25)
    assert compute_wer("one two", "one") == pytest.approx(0.5)
    assert compute_wer("", "") == 0.0
    assert compute_wer("", "extra") == 1.0

    assert classify_asr_error("今天很好。", "今天很好") == "exact"
    assert classify_asr_error("今天很好", "今天真好") == "substitution"
    assert classify_asr_error("今天很好", "今天好") == "deletion"
    assert classify_asr_error("今天很好", "今天非常很好") == "insertion"
    assert classify_asr_error("今天很好", "明天好") == "mixed"


@settings(max_examples=80, deadline=None)
@given(text=st.text(min_size=0, max_size=40))
def test_property_eval_cer_wer_identity(text: str) -> None:
    assert compute_cer(text, text) == 0.0
    assert compute_wer(text, text) == 0.0
    assert classify_asr_error(text, text) == "exact"


def test_eval_run_nlp_eval_and_markdown_delta(tmp_path: Path) -> None:
    suite_payload = {
        "suite_name": "unit-test-mini-suite",
        "description": "Mini suite for eval harness tests",
        "cases": [
            {
                "id": "zh_t1",
                "language": "zh",
                "category": "drama_vocab",
                "sentence": "因为顾叔叔很健谈。",
                "target_surface": "健谈",
                "expected_readings": ["jiàn tán"],
                "expected_lemmas": ["健谈"],
                "expected_def_keywords": ["talkative", "conversation"],
            },
            {
                "id": "ja_t1",
                "language": "ja",
                "category": "contextual_kanji",
                "sentence": "今日はありがとう。",
                "target_surface": "今日",
                "expected_readings": ["きょう"],
                "expected_lemmas": ["今日"],
                "expected_def_keywords": ["today"],
            },
            {
                "id": "ko_t1",
                "language": "ko",
                "category": "particle_strip",
                "sentence": "친구가 먹었어요.",
                "target_surface": "친구가",
                "expected_readings": ["chinguga"],
                "expected_lemmas": ["친구"],
                "expected_def_keywords": ["friend"],
            },
            {
                "id": "ko_t2",
                "language": "ko",
                "category": "irregular_h",
                "sentence": "세상이 하얘요.",
                "target_surface": "하얘요",
                "expected_readings": ["hayaeyo"],
                "expected_lemmas": ["하얗다"],
                "expected_def_keywords": ["white"],
            },
        ],
    }
    suite_file = tmp_path / "mini_suite.json"
    suite_file.write_text(json.dumps(suite_payload, ensure_ascii=False), encoding="utf-8")

    candidate = run_nlp_eval(
        models_root=tmp_path / "models",
        suite_path=suite_file,
        version_tag="v3.1.0-test",
        auto_download=False,
    )
    assert candidate.total_cases == 4
    assert candidate.languages["zh"].reading_accuracy == 1.0
    assert candidate.languages["zh"].lemma_recall == 1.0
    assert candidate.languages["zh"].definition_hit_rate == 1.0
    assert candidate.languages["ja"].backend_name == "fugashi-unidic+jmdict"
    assert candidate.languages["ja"].reading_accuracy == 1.0
    assert candidate.languages["ja"].lemma_recall == 1.0
    assert candidate.languages["ko"].backend_name == "kiwipiepy+kengdic"
    assert candidate.languages["ko"].total_cases == 2
    assert candidate.languages["ko"].lemma_recall == 1.0
    assert candidate.languages["ko"].definition_hit_rate == 1.0
    assert candidate.languages["ko"].failure_samples == []
    assert candidate.languages["ko"].p50_ms <= candidate.languages["ko"].p99_ms

    report_path = tmp_path / "candidate.json"
    report_path.write_text(candidate.model_dump_json(indent=2), encoding="utf-8")
    reloaded = load_nlp_eval_report(report_path)
    assert reloaded.version_tag == "v3.1.0-test"
    assert reloaded.total_cases == 4

    failed_ko_case = next(r for r in candidate.results if r.case_id == "ko_t2").model_copy(
        update={"lemma_correct": False, "definition_hit": False, "actual_lemmas": ["하얘요"]}
    )
    baseline_ko = candidate.languages["ko"].model_copy(
        update={
            "backend_name": "regex-stemmer+kengdic",
            "lemma_recall": 0.5,
            "definition_hit_rate": 0.5,
            "failure_samples": [failed_ko_case],
        }
    )
    baseline_results = [
        failed_ko_case if r.case_id == "ko_t2" else r for r in candidate.results
    ]
    baseline = candidate.model_copy(
        update={
            "version_tag": "v3.0.0-test",
            "languages": {**candidate.languages, "ko": baseline_ko},
            "results": baseline_results,
        }
    )

    md_single = format_eval_markdown(baseline)
    assert "CJK NLP Benchmark Scorecard (`v3.0.0-test`)" in md_single
    assert "Diagnostic Failure Samples" in md_single
    assert "`ko_t2`" in md_single

    md_delta = format_eval_markdown(candidate, baseline=baseline)
    assert "CJK NLP Benchmark Delta (`v3.0.0-test` -> `v3.1.0-test`)" in md_delta
    assert "`regex-stemmer+kengdic` -> `kiwipiepy+kengdic`" in md_delta
    assert "50.0% -> 100.0% (+50.0 pp)" in md_delta


def test_v310_fugashi_kiwipiepy_mandarin_and_audio_filter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ja_dict = JapaneseDictionary(models_root=tmp_path / "models", auto_download=False)
    assert ja_dict.backend_name == "fugashi-unidic+jmdict"

    heta_sentence = "私は歌が下手なんです。"
    heta_segs = ja_dict.segment_and_lookup(heta_sentence)
    assert "".join(seg.text for seg in heta_segs) == heta_sentence
    heta = next(seg for seg in heta_segs if seg.text == "下手")
    assert heta.reading == "へた"
    assert heta.romanization == "heta"
    assert any("unskillful" in d or "poor" in d for d in heta.definitions)

    taka_sentence = "このケーキは高かった。"
    taka_segs = ja_dict.segment_and_lookup(taka_sentence)
    assert "".join(seg.text for seg in taka_segs) == taka_sentence
    taka = next(seg for seg in taka_segs if seg.text == "高かった")
    assert taka.reading == "たかかった"
    assert taka.lemma == "高い"

    deep_sentence = "厳しい監督に何も食べさせられなかった。"
    deep_segs = ja_dict.segment_and_lookup(deep_sentence)
    assert "".join(seg.text for seg in deep_segs) == deep_sentence
    tabe = next(seg for seg in deep_segs if seg.text == "食べさせられなかった")
    assert tabe.reading == "たべさせられなかった"
    assert tabe.lemma == "食べる"
    assert "to eat" in tabe.definitions
    assert tabe.level_label == "JLPT N5"

    assert romanize_korean("몰랐어요") == "mollasseoyo"
    assert romanize_korean("빨라요") == "ppallayo"
    assert romanize_korean("신라") == "silla"
    assert romanize_korean("설날") == "seollal"

    ko_dict = KoreanDictionary(models_root=tmp_path / "models", auto_download=False)
    assert ko_dict.backend_name == "kiwipiepy+kengdic"
    assert ko_dict.add_glossary_words(["장루랑", "쑤자이자이"]) == 2

    ko_sentence = "한강을 걸었어요. 정말 몰랐어요. 세상이 하얘요."
    ko_segs = ko_dict.segment_and_lookup(ko_sentence)
    assert "".join(seg.text for seg in ko_segs) == ko_sentence

    geol = next(seg for seg in ko_segs if seg.text == "걸었어요")
    assert geol.lemma == "걷다"
    assert geol.romanization == "georeosseoyo"
    assert any("walk" in d.lower() for d in geol.definitions)

    molla = next(seg for seg in ko_segs if seg.text == "몰랐어요")
    assert molla.lemma == "모르다"
    assert molla.romanization == "mollasseoyo"
    assert any("know" in d.lower() for d in molla.definitions)

    hayae = next(seg for seg in ko_segs if seg.text == "하얘요")
    assert hayae.lemma == "하얗다"
    assert hayae.romanization == "hayaeyo"
    assert any("white" in d.lower() for d in hayae.definitions)

    cedict_parsed = parse_cedict_lines(
        [
            "便宜 便宜 [bian4 yi2] /convenient/",
            "便宜 便宜 [pian2 yi5] /small advantages/cheap/inexpensive/",
        ]
    )
    assert cedict_parsed["便宜"].pinyin == "pián yi"

    zh_dict = CedictDictionary(cedict_path=tmp_path / "cedict_ts.u8", auto_download=False)
    zh_dict.load_from_lines(["便宜 便宜 [bian4 yi2] /convenient/"])
    shouchong_segs = zh_dict.segment_and_lookup("喝手冲咖啡")
    shouchong = next(seg for seg in shouchong_segs if seg.text == "手冲")
    assert shouchong.pinyin == "shǒu chōng"
    assert any("pour-over" in d for d in shouchong.definitions)

    assert AUDIO_FILTER_ARGS["none"] == []
    assert AUDIO_FILTER_ARGS["speech"] == [
        "-af",
        "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15",
    ]

    import asr_sidecar.lookahead as lookahead_module

    monkeypatch.setattr(security_module.socket, "getaddrinfo", _mock_public_getaddrinfo)
    monkeypatch.setattr(
        media_module,
        "resolve_and_validate_media_url",
        _mock_validate_passthrough,
    )

    captured_cmds: list[list[str]] = []

    class _FakeCompleted:
        returncode = 0
        stdout = b"\x00\x00" * 160
        stderr = b""

    def _fake_run(cmd: list[str], **_kwargs: Any) -> _FakeCompleted:
        captured_cmds.append(cmd)
        return _FakeCompleted()

    monkeypatch.setattr(lookahead_module.subprocess, "run", _fake_run)
    pcm = lookahead_module.extract_audio_slice_ffmpeg(
        video_url="https://cdn.example.com/drama.m3u8",
        start_sec=10.0,
        duration_sec=5.0,
        page_origin="https://kisskh.co",
        audio_filter="speech",
    )
    assert pcm.size == 160
    assert len(captured_cmds) == 1
    assert "-af" in captured_cmds[0]
    af_idx = captured_cmds[0].index("-af")
    assert captured_cmds[0][af_idx + 1] == "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15"


def test_eval_golden_suite_file_integrity() -> None:
    suite_path = Path(__file__).resolve().parent.parent / "evals" / "golden_nlp_suite.json"
    assert suite_path.exists()
    suite = NlpEvalSuite.model_validate_json(suite_path.read_text(encoding="utf-8"))
    assert len(suite.cases) >= 60

    seen_ids: set[str] = set()
    counts: dict[str, int] = {"zh": 0, "ja": 0, "ko": 0}
    for case in suite.cases:
        assert case.id not in seen_ids
        seen_ids.add(case.id)
        counts[case.language] += 1
        assert case.target_surface in case.sentence

    assert counts["zh"] >= 18
    assert counts["ja"] >= 20
    assert counts["ko"] >= 20


def test_tab_audio_client_isolation_and_disconnect_cleanup(tmp_path: Path) -> None:
    async def scenario() -> None:
        def mock_decoder(
            _samples: np.ndarray[Any, np.dtype[np.float32]],
            lang: LanguageCode,
        ) -> str:
            return "你好朋友" if lang == "zh" else "こんにちは"

        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            clips_dir=tmp_path / "clips",
            data_dir=tmp_path / "data",
            auto_download_dict=False,
            tab_audio_decoder=mock_decoder,
        )
        assert server.auth_token is not None
        auth_headers = {"Authorization": f"Bearer {server.auth_token}"}

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            async with (
                aiohttp.ClientSession() as session,
                session.ws_connect(f"ws://127.0.0.1:{port}/ws", headers=auth_headers) as ws_a,
                session.ws_connect(f"ws://127.0.0.1:{port}/ws", headers=auth_headers) as ws_b,
            ):
                _ = await ws_a.receive_str()
                _ = await ws_a.receive_str()
                _ = await ws_b.receive_str()
                _ = await ws_b.receive_str()

                await ws_a.send_str(
                    json.dumps(
                        {
                            "type": "hello",
                            "tab_id": 101,
                            "frame_id": 0,
                            "session_id": "sess-a",
                        }
                    )
                )
                ack = json.loads(await asyncio.wait_for(ws_a.receive_str(), timeout=2.0))
                assert ack["type"] == "hello_ack"
                assert ack["tab_id"] == 101
                assert ack["session_id"] == "sess-a"

                await ws_a.send_str(
                    json.dumps(
                        {
                            "type": "tab_audio_control",
                            "active": True,
                            "language": "zh",
                            "sample_rate": 16000,
                        }
                    )
                )
                await ws_a.send_bytes(_make_sine_pcm16(1.6, sample_rate=16_000))

                caption_a: dict[str, Any] | None = None
                for _ in range(10):
                    parsed = json.loads(await asyncio.wait_for(ws_a.receive_str(), timeout=4.0))
                    if parsed.get("type") == "caption":
                        caption_a = parsed
                        break
                assert caption_a is not None
                assert caption_a["text"] == "你好朋友"

                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(ws_b.receive_str(), timeout=0.35)

                await ws_a.close()
                await asyncio.sleep(0.15)
                async with session.get(f"{base_url}/state", headers=auth_headers) as resp:
                    state = await resp.json()
                    assert state["tab_audio_active"] is False
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_tab_audio_hardened_alignment_byte_budget_and_crash_recovery(tmp_path: Path) -> None:
    statuses: list[StatusEvent] = []

    def crashing_decoder(
        _samples: np.ndarray[Any, np.dtype[np.float32]],
        _lang: LanguageCode,
    ) -> str:
        raise RuntimeError("boom")

    pipeline = TabAudioPipeline(
        models_root=tmp_path / "models",
        on_caption=lambda _ev: None,
        on_status=statuses.append,
        decoder=crashing_decoder,
        window_sec=0.25,
        min_audio_sec=0.15,
        max_frame_bytes=16,
        max_queue_bytes=32,
    )
    pipeline.start(language="zh", sample_rate=16_000)
    assert pipeline.feed_pcm16(b"") is False
    assert pipeline.feed_pcm16(b"\x01\x02\x03") is False
    assert pipeline.feed_pcm16(b"\x00" * 18) is False
    assert pipeline.feed_pcm16(b"\x00" * 16) is True
    assert pipeline.feed_pcm16(b"\x00" * 16) is True
    assert pipeline.feed_pcm16(b"\x00" * 16) is True
    assert pipeline.queued_bytes <= 32
    pipeline.stop()

    crash_pipe = TabAudioPipeline(
        models_root=tmp_path / "models",
        on_caption=lambda _ev: None,
        on_status=statuses.append,
        decoder=crashing_decoder,
        window_sec=0.25,
        min_audio_sec=0.15,
    )
    crash_pipe.start(language="zh", sample_rate=16_000)
    assert crash_pipe.feed_pcm16(_make_sine_pcm16(0.35, sample_rate=16_000)) is True
    deadline = time.monotonic() + 3.0
    while crash_pipe.is_active and time.monotonic() < deadline:
        time.sleep(0.02)
    assert crash_pipe.is_active is False
    assert any(st.state == "error" for st in statuses)


def test_lookahead_generation_safety_verified_duration_lru_and_disk_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_module.socket, "getaddrinfo", _mock_public_getaddrinfo)

    engine = VodLookaheadEngine(
        models_root=tmp_path / "models",
        cache_dir=tmp_path / "cache",
        on_cues=lambda _ev: None,
        on_status=lambda _ev: None,
        max_episodes=2,
        max_cache_bytes=1200,
    )

    p1 = engine._cache_path("ep-1", "zh", "hashA")  # pyright: ignore[reportPrivateUsage]
    p2 = engine._cache_path("ep-1", "zh", "hashB")  # pyright: ignore[reportPrivateUsage]
    assert p1 != p2

    engine.sync_playback(
        SyncPlaybackCommand(
            type="sync_playback",
            episode_key="ep-1",
            video_url="https://cdn.example.com/a.mp4",
            current_time=0.0,
            duration=120.0,
        )
    )
    gen_1 = engine.generation
    media_hash_1 = engine._episodes["ep-1"].media_hash  # pyright: ignore[reportPrivateUsage]

    short_commit = engine._commit_chunk_result(  # pyright: ignore[reportPrivateUsage]
        ep_key="ep-1",
        language="zh",
        media_hash=media_hash_1,
        job_generation=gen_1,
        start_sec=0.0,
        end_sec=45.0,
        fetch_start=0.0,
        decoded_sec=0.1,
        new_cues=[],
    )
    assert short_commit is None

    partial_commit = engine._commit_chunk_result(  # pyright: ignore[reportPrivateUsage]
        ep_key="ep-1",
        language="zh",
        media_hash=media_hash_1,
        job_generation=gen_1,
        start_sec=0.0,
        end_sec=45.0,
        fetch_start=0.0,
        decoded_sec=6.0,
        new_cues=[TimedCue(start_sec=1.0, end_sec=3.0, text="你好")],
    )
    assert partial_commit is not None
    verified_end, cov, total_cues, _ahead, snap = partial_commit
    assert verified_end == pytest.approx(6.0)
    assert cov == pytest.approx(6.0)
    assert total_cues == 1
    engine._save_disk_cache(snap)  # pyright: ignore[reportPrivateUsage]

    engine.sync_playback(
        SyncPlaybackCommand(
            type="sync_playback",
            episode_key="ep-1",
            video_url="https://cdn.example.com/b.mp4",
            current_time=0.0,
            duration=120.0,
        )
    )
    assert engine.generation > gen_1
    stale_commit = engine._commit_chunk_result(  # pyright: ignore[reportPrivateUsage]
        ep_key="ep-1",
        language="zh",
        media_hash=media_hash_1,
        job_generation=gen_1,
        start_sec=6.0,
        end_sec=20.0,
        fetch_start=6.0,
        decoded_sec=14.0,
        new_cues=[TimedCue(start_sec=7.0, end_sec=9.0, text="过期")],
    )
    assert stale_commit is None

    engine.sync_playback(
        SyncPlaybackCommand(
            type="sync_playback",
            episode_key="ep-2",
            video_url="https://cdn.example.com/c.mp4",
            current_time=0.0,
            duration=120.0,
        )
    )
    engine.sync_playback(
        SyncPlaybackCommand(
            type="sync_playback",
            episode_key="ep-3",
            video_url="https://cdn.example.com/d.mp4",
            current_time=0.0,
            duration=120.0,
        )
    )
    assert engine.loaded_episode_count == 2

    old_file = tmp_path / "cache" / "old_a.json"
    old_file.write_text("x" * 900, encoding="utf-8")
    new_file = tmp_path / "cache" / "new_b.json"
    new_file.write_text("y" * 900, encoding="utf-8")
    engine._enforce_disk_cache_budget(protected_path=new_file)  # pyright: ignore[reportPrivateUsage]
    assert not old_file.exists()
    assert new_file.exists()


def test_clipper_atomic_commit_before_anki_and_rollback_cleanup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clipper = SceneClipper(clips_dir=tmp_path / "clips")
    order: list[str] = []

    def _fake_anki(
        req: ClipRequest,
        clip_id: str,
        audio_path: Path | None,
        image_path: Path | None,
    ) -> tuple[int | None, str]:
        _ = (req, audio_path, image_path)
        records, _total = clipper.list_clips(limit=10)
        assert any(r.clip_id == clip_id and r.anki_status == "pending" for r in records)
        order.append("anki_after_sqlite_commit")
        return 4242, "added"

    monkeypatch.setattr(clipper, "_send_to_anki", _fake_anki)

    with pytest.raises(sqlite3.IntegrityError):
        clipper.save_clip(
            ClipRequest(
                start_sec=1.0,
                end_sec=2.0,
                zh_text="   ",
                frame_data_url=f"data:image/png;base64,{_TINY_PNG_B64}",
                send_to_anki=True,
            )
        )
    assert order == []
    assert list((tmp_path / "clips").glob("*.png")) == []

    resp = clipper.save_clip(
        ClipRequest(
            start_sec=1.0,
            end_sec=2.5,
            zh_text="原子提交测试",
            frame_data_url=f"data:image/png;base64,{_TINY_PNG_B64}",
            send_to_anki=True,
        )
    )
    assert order == ["anki_after_sqlite_commit"]
    assert resp.anki_note_id == 4242
    assert resp.anki_sent is True
    assert resp.anki_status == "added"
    saved_records, total = clipper.list_clips(limit=10)
    assert total == 1
    assert saved_records[0].anki_note_id == 4242
    assert saved_records[0].anki_status == "added"


def test_cli_eval_forwarding_and_models_dir_resolution(tmp_path: Path) -> None:
    received: dict[str, Any] = {}

    def _sample_eval(
        models_root: Path,
        whisper_model: str = "large-v3-turbo",
        compute_type: str = "int8_float16",
        vad: bool = False,
    ) -> str:
        received.update(
            {
                "models_root": models_root,
                "whisper_model": whisper_model,
                "compute_type": compute_type,
                "vad": vad,
            }
        )
        return "ok"

    out = cli_module._call_with_supported_kwargs(  # pyright: ignore[reportPrivateUsage]
        _sample_eval,
        models_root=tmp_path,
        whisper_model="small",
        compute_type="float16",
        vad=True,
        unknown_future_flag="ignored",
    )
    assert out == "ok"
    assert received == {
        "models_root": tmp_path,
        "whisper_model": "small",
        "compute_type": "float16",
        "vad": True,
    }

    sidecar_root = tmp_path / "pkg"
    data_dir = tmp_path / "appdata"
    assert (
        cli_module.resolve_models_dir(None, sidecar_root, data_dir)
        == (data_dir / "models").resolve()
    )
    (sidecar_root / "models").mkdir(parents=True, exist_ok=True)
    (sidecar_root / "models" / "silero_vad.onnx").write_bytes(b"stub")
    assert (
        cli_module.resolve_models_dir(None, sidecar_root, data_dir)
        == (sidecar_root / "models").resolve()
    )


def test_bounded_ws_broadcast_queue_drops_slow_consumer(tmp_path: Path) -> None:
    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            data_dir=tmp_path / "data",
            auto_download_dict=False,
        )
        server._loop = asyncio.get_running_loop()  # pyright: ignore[reportPrivateUsage]

        closed_reasons: list[tuple[int, bytes]] = []

        class _FakeWs:
            closed = False

            async def close(self, code: int = 1000, message: bytes = b"") -> bool:
                self.closed = True
                closed_reasons.append((code, message))
                return True

        from asr_sidecar.server import (
            MAX_CLIENT_QUEUE_SIZE,
            _WsClientSession,  # pyright: ignore[reportPrivateUsage]
        )

        fake_ws: Any = _FakeWs()
        client = _WsClientSession(
            client_id="slow-1",
            ws=fake_ws,
            send_queue=asyncio.Queue(maxsize=MAX_CLIENT_QUEUE_SIZE),
        )
        server._clients[client.client_id] = client  # pyright: ignore[reportPrivateUsage]

        for idx in range(MAX_CLIENT_QUEUE_SIZE + 5):
            server._broadcast_now(f'{{"seq": {idx}}}')  # pyright: ignore[reportPrivateUsage]

        await asyncio.sleep(0.05)
        assert "slow-1" not in server._clients  # pyright: ignore[reportPrivateUsage]
        assert closed_reasons == [(1008, b"Slow consumer")]

    asyncio.run(scenario())


def test_lookahead_silero_vad_defaults_and_config_wiring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert VAD_THRESHOLD == 0.30
    assert VAD_MAX_SPEECH_DURATION_SEC == 12.0
    assert VAD_MIN_SILENCE_DURATION_SEC == 0.35
    assert VAD_MIN_SPEECH_DURATION_SEC == 0.20

    import asr_sidecar.lookahead as lookahead_module

    captured_cfgs: list[Any] = []

    class _FakeSileroCfg:
        model: str = ""
        threshold: float = 0.0
        min_silence_duration: float = 0.0
        min_speech_duration: float = 0.0
        max_speech_duration: float = 0.0
        window_size: int = 0

    class _FakeVadModelConfig:
        def __init__(self) -> None:
            self.silero_vad = _FakeSileroCfg()
            self.sample_rate = 0
            self.num_threads = 0

    class _FakeVoiceActivityDetector:
        def __init__(self, cfg: _FakeVadModelConfig, buffer_size_in_seconds: float) -> None:
            _ = buffer_size_in_seconds
            captured_cfgs.append(cfg)

        def accept_waveform(self, _chunk: list[float]) -> None:
            return None

        def flush(self) -> None:
            return None

        def empty(self) -> bool:
            return True

    class _FakeSherpa:
        VadModelConfig = _FakeVadModelConfig
        VoiceActivityDetector = _FakeVoiceActivityDetector

    class _DummyTranscriber:
        def transcribe(
            self,
            _samples: np.ndarray[Any, np.dtype[np.float32]],
            initial_prompt: str = "",
            language: LanguageCode = "zh",
        ) -> Any:
            _ = (initial_prompt, language)
            raise AssertionError("No segments expected from empty fake VAD")

    monkeypatch.setattr(lookahead_module, "_sherpa", _FakeSherpa)
    samples = np.zeros(2048, dtype=np.float32)
    cues = transcribe_pcm_to_cues(
        samples=samples,
        chunk_start_sec=0.0,
        transcriber=_DummyTranscriber(),  # type: ignore[arg-type]
        silero_vad_path=tmp_path / "silero_vad.onnx",
    )
    assert cues == []
    assert len(captured_cfgs) == 1
    silero_cfg = captured_cfgs[0].silero_vad
    assert silero_cfg.threshold == pytest.approx(0.30)
    assert silero_cfg.max_speech_duration == pytest.approx(12.0)
    assert silero_cfg.min_silence_duration == pytest.approx(0.35)
    assert silero_cfg.min_speech_duration == pytest.approx(0.20)


def test_lookahead_15s_horizon_prevents_sliver_amplification() -> None:
    intervals: list[tuple[float, float]] = []
    dispatched: list[tuple[float, float]] = []

    for current_time in range(0, 120):
        planned = plan_next_chunk(
            intervals,
            current_time=float(current_time),
            duration=600.0,
            horizon_sec=15.0,
        )
        if planned is not None:
            dispatched.append(planned)
            intervals = merge_intervals([*intervals, planned])

    assert len(dispatched) <= 20
    for start, end in dispatched:
        assert (end - start) >= 7.5 - 1e-9

    interior_sliver = plan_next_chunk(
        [(0.0, 10.0), (13.0, 20.0)],
        current_time=0.0,
        duration=600.0,
        horizon_sec=15.0,
    )
    assert interior_sliver is None
