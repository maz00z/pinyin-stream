from __future__ import annotations

import base64
import binascii
import html
import json
import re
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .media import (
    DEFAULT_USER_AGENT,
    build_ffmpeg_header_args,
    ffmpeg_source_label,
    resolve_audio_stream,
    resolve_ffmpeg_binary,
)
from .protocol import ClipRecord, ClipRequest, ClipResponse
from .security import is_hls_url, sanitize_page_origin, validate_image_bytes, validate_media_url

USER_AGENT = DEFAULT_USER_AGENT
_DATA_URL_RE = re.compile(
    r"^data:image/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)

_CREATE_CLIPS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL CHECK(created_at_ms >= 0),
    show_title TEXT NOT NULL,
    episode TEXT NOT NULL,
    start_sec REAL NOT NULL CHECK(start_sec >= 0.0),
    end_sec REAL NOT NULL CHECK(end_sec >= start_sec),
    zh_text TEXT NOT NULL CHECK(length(trim(zh_text)) > 0),
    pinyin TEXT NOT NULL,
    en_text TEXT NOT NULL,
    video_url TEXT NOT NULL,
    page_origin TEXT NOT NULL,
    audio_path TEXT NOT NULL,
    image_path TEXT NOT NULL,
    anki_note_id INTEGER,
    anki_status TEXT NOT NULL,
    UNIQUE(clip_id)
)
"""

_CREATE_CLIPS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_clips_created_at
ON clips (created_at_ms DESC, id DESC)
"""

_INSERT_CLIP_SQL = """
INSERT INTO clips (
    clip_id,
    created_at_ms,
    show_title,
    episode,
    start_sec,
    end_sec,
    zh_text,
    pinyin,
    en_text,
    video_url,
    page_origin,
    audio_path,
    image_path,
    anki_note_id,
    anki_status
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_INSERT_OR_IGNORE_CLIP_SQL = """
INSERT OR IGNORE INTO clips (
    clip_id,
    created_at_ms,
    show_title,
    episode,
    start_sec,
    end_sec,
    zh_text,
    pinyin,
    en_text,
    video_url,
    page_origin,
    audio_path,
    image_path,
    anki_note_id,
    anki_status
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UPDATE_CLIP_ANKI_SQL = """
UPDATE clips
SET anki_note_id = ?, anki_status = ?
WHERE clip_id = ?
"""

_SELECT_CLIPS_SQL = """
SELECT
    clip_id,
    created_at_ms,
    show_title,
    episode,
    start_sec,
    end_sec,
    zh_text,
    pinyin,
    en_text,
    video_url,
    page_origin,
    audio_path,
    image_path,
    anki_note_id,
    anki_status
FROM clips
ORDER BY created_at_ms DESC, id DESC
LIMIT ?
"""


def _decode_frame_data_url(data_url: str | None) -> tuple[str, bytes] | None:
    if data_url is None or not data_url.strip():
        return None
    match = _DATA_URL_RE.match(data_url.strip())
    if match is None:
        raise ValueError("Invalid frame image data URL")
    b64_payload = re.sub(r"\s+", "", match.group(2))
    try:
        raw = base64.b64decode(b64_payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image payload") from exc
    if not raw:
        raise ValueError("Empty frame image payload")
    detected_ext = validate_image_bytes(raw)
    if detected_ext is None:
        raise ValueError("Frame payload is not a valid JPEG, PNG, or WebP image")
    return (detected_ext, raw)


class SceneClipper:
    def __init__(
        self,
        clips_dir: Path,
        anki_url: str = "http://127.0.0.1:8765",
        allow_local_media: bool = False,
    ) -> None:
        self._clips_dir = clips_dir
        self._clips_dir.mkdir(parents=True, exist_ok=True)
        self._vault_path = self._clips_dir / "vault.db"
        self._legacy_jsonl_path = self._clips_dir / "vault.jsonl"
        self._anki_url = anki_url
        self._allow_local_media = allow_local_media
        self._lock = threading.Lock()
        with self._lock:
            self._init_db_unlocked()
            self._migrate_legacy_jsonl_unlocked()

    @property
    def clips_dir(self) -> Path:
        return self._clips_dir

    @property
    def vault_path(self) -> Path:
        return self._vault_path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._vault_path, timeout=5.0)
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _init_db_unlocked(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute(_CREATE_CLIPS_TABLE_SQL)
            conn.execute(_CREATE_CLIPS_INDEX_SQL)
            conn.commit()

    @staticmethod
    def _record_params(record: ClipRecord) -> tuple[Any, ...]:
        return (
            record.clip_id,
            record.created_at_ms,
            record.show_title,
            record.episode,
            record.start_sec,
            record.end_sec,
            record.zh_text,
            record.pinyin,
            record.en_text,
            record.video_url,
            record.page_origin,
            record.audio_path,
            record.image_path,
            record.anki_note_id,
            record.anki_status,
        )

    def _migrate_legacy_jsonl_unlocked(self) -> None:
        if not self._legacy_jsonl_path.exists():
            return
        records: list[ClipRecord] = []
        with self._legacy_jsonl_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    records.append(ClipRecord.model_validate_json(stripped))
                except ValidationError:
                    continue
        if not records:
            return
        with closing(self._connect()) as conn:
            for record in records:
                try:
                    conn.execute(_INSERT_OR_IGNORE_CLIP_SQL, self._record_params(record))
                except sqlite3.IntegrityError:
                    continue
            conn.commit()

    def _slice_audio_mp3(
        self,
        video_url: str,
        start_sec: float,
        end_sec: float,
        page_origin: str,
        output_path: Path,
    ) -> bool:
        if not video_url.strip():
            return False
        safe_url = validate_media_url(video_url, allow_private=self._allow_local_media)
        ffmpeg_bin = resolve_ffmpeg_binary()
        if ffmpeg_bin == "ffmpeg" and ffmpeg_source_label() == "missing":
            return False

        try:
            resolved = resolve_audio_stream(
                safe_url,
                page_origin=page_origin,
                allow_private=self._allow_local_media,
                validate_redirects=True,
            )
            final_url = validate_media_url(
                resolved.audio_url,
                allow_private=self._allow_local_media,
            )
        except Exception:
            return False

        clip_start = max(0.0, start_sec - 0.15)
        clip_end = max(clip_start + 0.4, end_sec + 0.15)
        clip_dur = clip_end - clip_start

        header_args = build_ffmpeg_header_args(resolved.http_headers)
        hls_args = ["-max_reload", "0"] if is_hls_url(final_url) else []
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-protocol_whitelist",
            "http,https,tcp,tls,crypto",
            *hls_args,
            "-reconnect",
            "1",
            "-reconnect_streamed",
            "1",
            "-reconnect_delay_max",
            "2",
            *header_args,
            "-ss",
            f"{clip_start:.3f}",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            final_url,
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
        decoded_frame = _decode_frame_data_url(req.frame_data_url)
        safe_video_url = (
            validate_media_url(req.video_url, allow_private=self._allow_local_media)
            if req.video_url.strip()
            else ""
        )
        safe_page_origin = sanitize_page_origin(req.page_origin)

        clip_id = f"{int(time.time())}_{uuid.uuid4().hex[:8]}"
        audio_file = self._clips_dir / f"{clip_id}.mp3"
        audio_saved = self._slice_audio_mp3(
            video_url=safe_video_url,
            start_sec=req.start_sec,
            end_sec=req.end_sec,
            page_origin=safe_page_origin,
            output_path=audio_file,
        )
        final_audio = audio_file if audio_saved else None

        final_image: Path | None = None
        if decoded_frame is not None:
            ext, frame_bytes = decoded_frame
            image_file = self._clips_dir / f"{clip_id}.{ext}"
            tmp_image = image_file.with_suffix(f".{ext}.tmp")
            tmp_image.write_bytes(frame_bytes)
            tmp_image.replace(image_file)
            final_image = image_file

        initial_anki_status = "pending" if req.send_to_anki else "skipped"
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
            video_url=safe_video_url,
            page_origin=safe_page_origin,
            audio_path=str(final_audio) if final_audio else "",
            image_path=str(final_image) if final_image else "",
            anki_note_id=None,
            anki_status=initial_anki_status,
        )

        try:
            with self._lock, closing(self._connect()) as conn:
                conn.execute(_INSERT_CLIP_SQL, self._record_params(record))
                conn.commit()
                count_row = conn.execute("SELECT COUNT(*) FROM clips").fetchone()
                vault_count = int(count_row[0]) if count_row is not None else 0
        except Exception:
            if final_audio is not None:
                final_audio.unlink(missing_ok=True)
            if final_image is not None:
                final_image.unlink(missing_ok=True)
            raise

        anki_note_id: int | None = None
        anki_status = initial_anki_status
        if req.send_to_anki:
            anki_note_id, anki_status = self._send_to_anki(
                req=req,
                clip_id=clip_id,
                audio_path=final_audio,
                image_path=final_image,
            )
            with self._lock, closing(self._connect()) as conn:
                conn.execute(_UPDATE_CLIP_ANKI_SQL, (anki_note_id, anki_status, clip_id))
                conn.commit()

        return ClipResponse(
            ok=True,
            clip_id=clip_id,
            audio_path=record.audio_path,
            image_path=record.image_path,
            vault_count=vault_count,
            clip_number=vault_count,
            anki_note_id=anki_note_id,
            anki_sent=anki_note_id is not None,
            anki_status=anki_status,
        )

    def list_clips(self, limit: int = 50) -> tuple[list[ClipRecord], int]:
        safe_limit = max(0, limit)
        with self._lock, closing(self._connect()) as conn:
            count_row = conn.execute("SELECT COUNT(*) FROM clips").fetchone()
            total = int(count_row[0]) if count_row is not None else 0
            rows = conn.execute(_SELECT_CLIPS_SQL, (safe_limit,)).fetchall()

        records = [
            ClipRecord(
                clip_id=str(row[0]),
                created_at_ms=int(row[1]),
                show_title=str(row[2]),
                episode=str(row[3]),
                start_sec=float(row[4]),
                end_sec=float(row[5]),
                zh_text=str(row[6]),
                pinyin=str(row[7]),
                en_text=str(row[8]),
                video_url=str(row[9]),
                page_origin=str(row[10]),
                audio_path=str(row[11]),
                image_path=str(row[12]),
                anki_note_id=int(row[13]) if row[13] is not None else None,
                anki_status=str(row[14]),
            )
            for row in rows
        ]
        return records, total
