from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LanguageCode = Literal["zh", "ja", "ko", "yue", "auto"]

HANZI_PATTERN = re.compile(r"[\u4e00-\u9fff]")
JAPANESE_PATTERN = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]")
HANGUL_PATTERN = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
ANY_CJK_KANA_HANGUL_PATTERN = re.compile(
    r"[\u4e00-\u9fff\u3040-\u309f\u30a0-\u30ff\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]"
)


class LanguagePackInfo(BaseModel):
    model_config = ConfigDict(strict=True)

    code: LanguageCode
    name: str = Field(min_length=1)
    native_name: str = Field(min_length=1)
    sensevoice_code: str = Field(min_length=1)
    whisper_code: str | None = None
    reading_system: str = Field(min_length=1)
    dictionary_ready: bool
    dictionary_name: str = Field(min_length=1)
    target_min_chars: int = Field(ge=1)
    target_max_chars: int = Field(ge=1)
    hard_cap_chars: int = Field(ge=1)


LANGUAGE_PACKS: dict[LanguageCode, LanguagePackInfo] = {
    "zh": LanguagePackInfo(
        code="zh",
        name="Mandarin Chinese",
        native_name="中文（普通话）",
        sensevoice_code="zh",
        whisper_code="zh",
        reading_system="Tone-Colored Pinyin",
        dictionary_ready=False,
        dictionary_name="CC-CEDICT",
        target_min_chars=4,
        target_max_chars=11,
        hard_cap_chars=14,
    ),
    "ja": LanguagePackInfo(
        code="ja",
        name="Japanese",
        native_name="日本語",
        sensevoice_code="ja",
        whisper_code="ja",
        reading_system="Furigana",
        dictionary_ready=True,
        dictionary_name="JMdict",
        target_min_chars=4,
        target_max_chars=14,
        hard_cap_chars=18,
    ),
    "ko": LanguagePackInfo(
        code="ko",
        name="Korean",
        native_name="한국어",
        sensevoice_code="ko",
        whisper_code="ko",
        reading_system="Revised Romanization",
        dictionary_ready=True,
        dictionary_name="KengDic",
        target_min_chars=4,
        target_max_chars=16,
        hard_cap_chars=22,
    ),
    "yue": LanguagePackInfo(
        code="yue",
        name="Cantonese",
        native_name="粵語",
        sensevoice_code="yue",
        whisper_code="zh",
        reading_system="Jyutping (Beta)",
        dictionary_ready=False,
        dictionary_name="CC-Canto (Planned)",
        target_min_chars=4,
        target_max_chars=11,
        hard_cap_chars=14,
    ),
    "auto": LanguagePackInfo(
        code="auto",
        name="Auto-Detect",
        native_name="Auto",
        sensevoice_code="auto",
        whisper_code=None,
        reading_system="Auto-Detect",
        dictionary_ready=False,
        dictionary_name="Auto",
        target_min_chars=4,
        target_max_chars=16,
        hard_cap_chars=22,
    ),
}

_LANGUAGE_LOOKUP: dict[str, LanguagePackInfo] = {
    str(code): info for code, info in LANGUAGE_PACKS.items()
}


def get_language_pack(code: str) -> LanguagePackInfo:
    return _LANGUAGE_LOOKUP.get(code.strip().lower(), LANGUAGE_PACKS["zh"])


def list_language_packs(
    cedict_ready: bool,
    ja_ready: bool = True,
    ko_ready: bool = True,
) -> list[LanguagePackInfo]:
    packs: list[LanguagePackInfo] = []
    for code, info in LANGUAGE_PACKS.items():
        if code == "zh":
            packs.append(info.model_copy(update={"dictionary_ready": cedict_ready}))
        elif code == "ja":
            packs.append(info.model_copy(update={"dictionary_ready": ja_ready}))
        elif code == "ko":
            packs.append(info.model_copy(update={"dictionary_ready": ko_ready}))
        else:
            packs.append(info)
    return packs


def contains_target_script(text: str, language: LanguageCode) -> bool:
    if not text:
        return False
    if language in ("zh", "yue"):
        return HANZI_PATTERN.search(text) is not None
    if language == "ja":
        return JAPANESE_PATTERN.search(text) is not None
    if language == "ko":
        return HANGUL_PATTERN.search(text) is not None
    if ANY_CJK_KANA_HANGUL_PATTERN.search(text) is not None:
        return True
    stripped = text.strip()
    return len(stripped) >= 2 and any(ch.isalpha() for ch in stripped)


def count_script_chars(text: str, language: LanguageCode) -> int:
    if not text:
        return 0
    if language in ("zh", "yue"):
        return len(HANZI_PATTERN.findall(text))
    if language == "ja":
        return len(JAPANESE_PATTERN.findall(text))
    if language == "ko":
        return len(HANGUL_PATTERN.findall(text))
    cjk_count = len(ANY_CJK_KANA_HANGUL_PATTERN.findall(text))
    if cjk_count > 0:
        return cjk_count
    return sum(1 for ch in text if ch.isalnum())
