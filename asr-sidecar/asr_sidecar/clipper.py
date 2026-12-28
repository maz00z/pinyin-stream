from __future__ import annotations

import base64
import html
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .protocol import ClipRecord, ClipRequest, ClipResponse

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0"
)
_DATA_URL_RE = re.compile(
    r"^data:image/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)


def _decode_frame_data_url(data_url: str | None) -> tuple[str, bytes] | None:
    if not data_url:
        return None
    match = _DATA_URL_RE.match(data_url.strip())
    if match is None:
        return None
    fmt = match.group(1).lower()
    ext = "jpg" if fmt in ("jpeg", "jpg") else fmt
    try:
        raw = base64.b64decode(match.group(2), validate=False)
    except Exception:
        return None
    return (ext, raw) if raw else None


class SceneClipper:
    def __init__(
        self,
        clips_dir: Path,
        anki_url: str = "http://127.0.0.1:8765",
    ) -> None:
        self._clips_dir = clips_dir
        self._clips_dir.mkdir(parents=True, exist_ok=True)
        self._vault_path = self._clips_dir / "vault.jsonl"
        self._anki_url = anki_url
        self._lock = threading.Lock()

    @property
    def clips_dir(self) -> Path:
        return self._clips_dir

    @property
    def vault_path(self) -> Path:
        return self._vault_path

    def _slice_audio_mp3(
        self,
        video_url: str,
        start_sec: float,
        end_sec: float,
        page_origin: str,
        output_path: Path,
    ) -> bool:
        if not (video_url.startswith("http://") or video_url.startswith("https://")):
            return False
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin is None:
            return False

        clip_start = max(0.0, start_sec - 0.15)
        clip_end = max(clip_start + 0.4, end_sec + 0.15)
        clip_dur = clip_end - clip_start

        origin = page_origin.rstrip("/") or "https://kisskh.co"
        headers = f"Referer: {origin}/\r\nOrigin: {origin}\r\n"
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-reconnect",
            "1",
            "-reconnect_streamed",
            "1",
            "-reconnect_delay_max",
            "2",
            "-headers",
            headers,
            "-user_agent",
            USER_AGENT,
            "-ss",
            f"{clip_start:.3f}",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            video_url,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "44100",
            "-b:a",
            "128k",
            "-y",
            str(output_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
            return proc.returncode == 0 and output_path.exists() and output_path.stat().st_size > 0
        except Exception:
            return False

    def _anki_invoke(self, action: str, params: dict[str, Any]) -> Any:
        payload = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
        request = urllib.request.Request(
            self._anki_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=4.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data: dict[str, Any] = json.loads(raw)
        if data.get("error"):
            raise ValueError(str(data["error"]))
        return data.get("result")

    def _send_to_anki(
        self,
        req: ClipRequest,
        clip_id: str,
        audio_path: Path | None,
        image_path: Path | None,
    ) -> tuple[int | None, str]:
        deck_name = req.anki_deck.strip() or "Mandarin::Drama Mining"
        try:
            self._anki_invoke("createDeck", {"deck": deck_name})

            audio_tag = ""
            if audio_path is not None and audio_path.exists():
                audio_filename = f"pinyin_stream_{clip_id}.mp3"
                audio_b64 = base64.b64encode(audio_path.read_bytes()).decode("ascii")
                self._anki_invoke(
                    "storeMediaFile",
                    {"filename": audio_filename, "data": audio_b64},
                )
                audio_tag = f"[sound:{audio_filename}]"

            image_tag = ""
            if image_path is not None and image_path.exists():
                image_filename = f"pinyin_stream_{clip_id}{image_path.suffix}"
                image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
                self._anki_invoke(
                    "storeMediaFile",
                    {"filename": image_filename, "data": image_b64},
                )
                image_tag = f'<img src="{html.escape(image_filename)}" style="max-width:480px;">'

            front_parts: list[str] = []
            if audio_tag:
                front_parts.append(audio_tag)
            front_parts.append(f'<div style="font-size:28px;">{html.escape(req.zh_text)}</div>')
            if image_tag:
                front_parts.append(image_tag)
            front_html = "<br>".join(front_parts)

            back_parts: list[str] = []
            if req.pinyin.strip():
                back_parts.append(f'<div style="font-size:20px;">{html.escape(req.pinyin)}</div>')
            if req.en_text.strip():
                back_parts.append(f"<div>{html.escape(req.en_text)}</div>")
            citation = " ".join(
                part for part in (req.show_title.strip(), req.episode.strip()) if part
            )
            timestamp_label = f"{req.start_sec:.1f}s–{req.end_sec:.1f}s"
            meta_line = f"{citation} ({timestamp_label})" if citation else timestamp_label
            back_parts.append(f"<small>{html.escape(meta_line)}</small>")
            back_html = "<br>".join(back_parts)

            note_id = self._anki_invoke(
                "addNote",
                {
                    "note": {
                        "deckName": deck_name,
                        "modelName": "Basic",
                        "fields": {
                            "Front": front_html,
                            "Back": back_html,
                        },
                        "options": {
                            "allowDuplicate": False,
                            "duplicateScope": "deck",
                        },
                        "tags": ["pinyin-stream", "drama-mining"],
                    }
                },
            )
            if isinstance(note_id, int):
                return note_id, "added"
            return None, "anki_error: missing note id"
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            return None, "anki_offline"
        except Exception as exc:
            return None, f"anki_error: {exc}"

    def save_clip(self, req: ClipRequest) -> ClipResponse:
        clip_id = f"{int(time.time())}_{uuid.uuid4().hex[:8]}"
        audio_file = self._clips_dir / f"{clip_id}.mp3"
        audio_saved = self._slice_audio_mp3(
            video_url=req.video_url,
            start_sec=req.start_sec,
            end_sec=req.end_sec,
            page_origin=req.page_origin,
            output_path=audio_file,
        )
        final_audio = audio_file if audio_saved else None

        final_image: Path | None = None
        decoded_frame = _decode_frame_data_url(req.frame_data_url)
        if decoded_frame is not None:
            ext, frame_bytes = decoded_frame
            image_file = self._clips_dir / f"{clip_id}.{ext}"
            image_file.write_bytes(frame_bytes)
            final_image = image_file

        anki_note_id: int | None = None
        anki_status = "skipped"
        if req.send_to_anki:
            anki_note_id, anki_status = self._send_to_anki(
                req=req,
                clip_id=clip_id,
                audio_path=final_audio,
                image_path=final_image,
            )

        record = ClipRecord(
            clip_id=clip_id,
            created_at_ms=int(time.time() * 1000),
            show_title=req.show_title,
            episode=req.episode,
            start_sec=round(req.start_sec, 2),
            end_sec=round(req.end_sec, 2),
            zh_text=req.zh_text,
            pinyin=req.pinyin,
            en_text=req.en_text,
            video_url=req.video_url,
            page_origin=req.page_origin,
            audio_path=str(final_audio) if final_audio else "",
            image_path=str(final_image) if final_image else "",
            anki_note_id=anki_note_id,
            anki_status=anki_status,
        )

        with self._lock:
            with self._vault_path.open("a", encoding="utf-8") as fh:
                fh.write(record.model_dump_json() + "\n")
            vault_count = self._count_vault_lines_unlocked()

        return ClipResponse(
            ok=True,
            clip_id=clip_id,
            audio_path=record.audio_path,
            image_path=record.image_path,
            vault_count=vault_count,
            anki_note_id=anki_note_id,
            anki_status=anki_status,
        )

    def _count_vault_lines_unlocked(self) -> int:
        if not self._vault_path.exists():
            return 0
        count = 0
        with self._vault_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    count += 1
        return count

    def list_clips(self, limit: int = 50) -> tuple[list[ClipRecord], int]:
        with self._lock:
            if not self._vault_path.exists():
                return [], 0
            records: list[ClipRecord] = []
            with self._vault_path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        records.append(ClipRecord.model_validate_json(stripped))
                    except ValidationError:
                        continue
            total = len(records)
            latest = list(reversed(records[-limit:]))
            return latest, total
