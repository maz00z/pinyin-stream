from __future__ import annotations

import re
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from .languages import LanguageCode

CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
SENSEVOICE_TAG_PATTERN = re.compile(r"<\|[^|]+\|>")


class CaptionEvent(BaseModel):
    model_config = ConfigDict(strict=True)

    type: Literal["caption"] = "caption"
    text: str = Field(min_length=1)
    is_final: bool
    latency_ms: int = Field(ge=0)
    timestamp_ms: int = Field(ge=0)
    source: Literal["live_audio", "tab_audio"] = "live_audio"


class StatusEvent(BaseModel):
    model_config = ConfigDict(strict=True)

    type: Literal["status"] = "status"
    state: Literal["ready", "listening", "error"]
    device_name: str
    model_name: str
    detail: str = ""


class TimedTokenSpan(BaseModel):
    model_config = ConfigDict(strict=True)

    text: str = Field(min_length=1)
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)


def _empty_token_spans() -> list[TimedTokenSpan]:
    return []


class TimedCue(BaseModel):
    model_config = ConfigDict(strict=True)

    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    text: str = Field(min_length=1)
    tokens: list[TimedTokenSpan] = Field(default_factory=_empty_token_spans)


class LookaheadCuesEvent(BaseModel):
    model_config = ConfigDict(strict=True)

    type: Literal["lookahead_cues"] = "lookahead_cues"
    episode_key: str = Field(min_length=1)
    chunk_start_sec: float = Field(ge=0.0)
    chunk_end_sec: float = Field(ge=0.0)
    covered_until_sec: float = Field(ge=0.0)
    cues: list[TimedCue]
    decode_ms: int = Field(ge=0)


class LookaheadStatusEvent(BaseModel):
    model_config = ConfigDict(strict=True)

    type: Literal["lookahead_status"] = "lookahead_status"
    episode_key: str
    state: Literal["idle", "fetching", "ready", "error"]
    covered_until_sec: float = Field(ge=0.0)
    total_cues: int = Field(ge=0)
    detail: str = ""


class HelloCommand(BaseModel):
    type: Literal["hello"]
    client_id: str | None = None
    tab_id: int | str | None = None
    frame_id: int | str | None = None
    session_id: str | None = None


class SyncPlaybackCommand(BaseModel):
    type: Literal["sync_playback"]
    episode_key: str = Field(min_length=1)
    video_url: str = Field(min_length=8)
    current_time: float = Field(ge=0.0)
    duration: float = Field(ge=0.0)
    page_origin: str = "https://kisskh.co"
    glossary: str = ""
    language: LanguageCode = "zh"


class TabAudioControlCommand(BaseModel):
    type: Literal["tab_audio_control"]
    active: bool
    language: LanguageCode = "zh"
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    session_id: str | None = None


class SetLiveAudioCommand(BaseModel):
    type: Literal["set_live_audio"]
    enabled: bool


def _empty_str_list() -> list[str]:
    return []


class DictSegment(BaseModel):
    model_config = ConfigDict(strict=True)

    text: str = Field(min_length=1)
    simplified: str = ""
    traditional: str = ""
    pinyin: str = ""
    definitions: list[str] = Field(default_factory=_empty_str_list)
    hsk_level: int | None = None
    start_idx: int = Field(default=0, ge=0)
    end_idx: int = Field(default=0, ge=0)
    reading: str = ""
    romanization: str = ""
    lemma: str | None = None
    level_label: str | None = None


class ClipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    show_title: str = ""
    episode: str = ""
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    zh_text: str = Field(min_length=1)
    pinyin: str = ""
    en_text: str = ""
    video_url: str = ""
    page_origin: str = "https://kisskh.co"
    frame_data_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("frame_data_url", "thumbnail_data_url"),
    )
    send_to_anki: bool = False
    anki_deck: str = "Mandarin::Drama Mining"

    @model_validator(mode="after")
    def _validate_clip_duration(self) -> ClipRequest:
        duration = self.end_sec - self.start_sec
        if duration < 0.0:
            raise ValueError("end_sec must be greater than or equal to start_sec")
        if duration > 60.0:
            raise ValueError("clip duration must not exceed 60.0 seconds")
        return self


class ClipRecord(BaseModel):
    model_config = ConfigDict(strict=True)

    clip_id: str = Field(min_length=1)
    created_at_ms: int = Field(ge=0)
    show_title: str
    episode: str
    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    zh_text: str = Field(min_length=1)
    pinyin: str
    en_text: str
    video_url: str
    page_origin: str
    audio_path: str
    image_path: str
    anki_note_id: int | None = None
    anki_status: str = "skipped"


class ClipResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    ok: bool = True
    clip_id: str = Field(min_length=1)
    audio_path: str
    image_path: str = ""
    vault_count: int = Field(ge=0)
    clip_number: int = Field(ge=0)
    anki_note_id: int | None = None
    anki_sent: bool = False
    anki_status: str


class SaveClipWsCommand(BaseModel):
    type: Literal["save_clip"]
    request_id: str = ""
    payload: ClipRequest


def clean_sensevoice_text(raw: str) -> str:
    stripped = SENSEVOICE_TAG_PATTERN.sub("", raw)
    return " ".join(stripped.split()).strip()


def contains_hanzi(text: str) -> bool:
    return CJK_PATTERN.search(text) is not None
