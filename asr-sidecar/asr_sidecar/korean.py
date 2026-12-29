from __future__ import annotations

import importlib
import re
import threading
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .protocol import DictSegment

KENGDIC_TSV_URL = "https://raw.githubusercontent.com/garfieldnate/kengdic/master/kengdic.tsv"

_HANGUL_BASE = 0xAC00
_HANGUL_END = 0xD7A3
_INITIAL_COUNT = 19
_MEDIAL_COUNT = 21
_FINAL_COUNT = 28
_MEDIAL_FINAL = _MEDIAL_COUNT * _FINAL_COUNT

_INITIALS: tuple[str, ...] = (
    "g",
    "kk",
    "n",
    "d",
    "tt",
    "r",
    "m",
    "b",
    "pp",
    "s",
    "ss",
    "",
    "j",
    "jj",
    "ch",
    "k",
    "t",
    "p",
    "h",
)

_MEDIALS: tuple[str, ...] = (
    "a",
    "ae",
    "ya",
    "yae",
    "eo",
    "e",
    "yeo",
    "ye",
    "o",
    "wa",
    "wae",
    "oe",
    "yo",
    "u",
    "wo",
    "we",
    "wi",
    "yu",
    "eu",
    "ui",
    "i",
)

_FINALS_DEFAULT: tuple[str, ...] = (
    "",
    "k",
    "k",
    "k",
    "n",
    "n",
    "n",
    "t",
    "l",
    "k",
    "m",
    "l",
    "l",
    "l",
    "p",
    "l",
    "m",
    "p",
    "p",
    "t",
    "t",
    "ng",
    "t",
    "t",
    "k",
    "t",
    "p",
    "t",
)

_FINALS_LIAISON: tuple[str, ...] = (
    "",
    "g",
    "kk",
    "ks",
    "n",
    "nj",
    "n",
    "d",
    "r",
    "lg",
    "lm",
    "lb",
    "ls",
    "lt",
    "lp",
    "r",
    "m",
    "b",
    "ps",
    "s",
    "ss",
    "ng",
    "j",
    "ch",
    "k",
    "t",
    "p",
    "",
)

_COMPAT_JAMO_MAP: dict[str, str] = {
    "ㄱ": "g",
    "ㄲ": "kk",
    "ㄳ": "ks",
    "ㄴ": "n",
    "ㄵ": "nj",
    "ㄶ": "nh",
    "ㄷ": "d",
    "ㄸ": "tt",
    "ㄹ": "r",
    "ㄺ": "lg",
    "ㄻ": "lm",
    "ㄼ": "lb",
    "ㄽ": "ls",
    "ㄾ": "lt",
    "ㄿ": "lp",
    "ㅀ": "lh",
    "ㅁ": "m",
    "ㅂ": "b",
    "ㅃ": "pp",
    "ㅄ": "ps",
    "ㅅ": "s",
    "ㅆ": "ss",
    "ㅇ": "ng",
    "ㅈ": "j",
    "ㅉ": "jj",
    "ㅊ": "ch",
    "ㅋ": "k",
    "ㅌ": "t",
    "ㅍ": "p",
    "ㅎ": "h",
    "ㅏ": "a",
    "ㅐ": "ae",
    "ㅑ": "ya",
    "ㅒ": "yae",
    "ㅓ": "eo",
    "ㅔ": "e",
    "ㅕ": "yeo",
    "ㅖ": "ye",
    "ㅗ": "o",
    "ㅘ": "wa",
    "ㅙ": "wae",
    "ㅚ": "oe",
    "ㅛ": "yo",
    "ㅜ": "u",
    "ㅝ": "wo",
    "ㅞ": "we",
    "ㅟ": "wi",
    "ㅠ": "yu",
    "ㅡ": "eu",
    "ㅢ": "ui",
    "ㅣ": "i",
}

_TOKEN_RE = re.compile(
    r"[\uac00-\ud7a3\u3131-\u3163]+|[A-Za-z0-9]+|[^\uac00-\ud7a3\u3131-\u3163A-Za-z0-9]"
)
_HANGUL_TOKEN_RE = re.compile(r"[\uac00-\ud7a3\u3131-\u3163]")

_PARTICLES: tuple[str, ...] = (
    "에서는",
    "에게는",
    "한테서",
    "로부터",
    "에서도",
    "으로도",
    "에서",
    "에게",
    "한테",
    "으로",
    "까지",
    "부터",
    "처럼",
    "보다",
    "마저",
    "조차",
    "밖에",
    "하고",
    "이랑",
    "이나",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "에",
    "로",
    "와",
    "과",
    "도",
    "만",
    "의",
    "랑",
)

_HADA_ENDINGS: tuple[str, ...] = (
    "했습니다",
    "했어요",
    "합니다",
    "하세요",
    "하지만",
    "하는데",
    "했어",
    "했다",
    "해요",
    "하면",
    "하고",
    "해서",
    "하는",
    "해",
)

_PAST_ENDINGS: tuple[str, ...] = (
    "었습니다",
    "았습니다",
    "였습니다",
    "었어요",
    "았어요",
    "였어요",
    "었어",
    "았어",
    "였어",
    "었다",
    "았다",
    "였다",
)

_VERB_ENDINGS: tuple[str, ...] = (
    "습니다",
    "으세요",
    "세요",
    "어요",
    "아요",
    "여요",
    "네요",
    "군요",
    "지만",
    "는데",
    "은데",
    "ㄴ데",
    "으면",
    "면서",
    "고",
    "면",
    "서",
    "어",
    "아",
    "요",
    "지",
)


@dataclass(frozen=True)
class KoreanEntry:
    surface: str
    definitions: tuple[str, ...]
    topik: int | None = None


_FALLBACK_KO_ROWS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("사랑하다", ("to love",), 1),
    ("사랑", ("love", "affection"), 1),
    ("먹다", ("to eat", "to have a meal"), 1),
    ("마시다", ("to drink",), 1),
    ("가다", ("to go",), 1),
    ("오다", ("to come",), 1),
    ("걷다", ("to walk",), 1),
    ("보다", ("to see", "to look", "to watch"), 1),
    ("말하다", ("to speak", "to say", "to talk"), 1),
    ("듣다", ("to listen", "to hear"), 1),
    ("쓰다", ("to write", "to use", "to wear", "to be bitter"), 1),
    ("알다", ("to know", "to understand"), 1),
    ("모르다", ("to not know",), 1),
    ("돕다", ("to help", "to assist"), 1),
    ("춥다", ("to be cold",), 1),
    ("낫다", ("to recover", "to heal", "to get better", "to be better"), 2),
    ("하얗다", ("to be white",), 1),
    ("좋아하다", ("to like", "to be fond of"), 1),
    ("좋다", ("to be good", "to be nice"), 1),
    ("괜찮다", ("to be okay", "to be fine", "all right"), 1),
    ("정말", ("really", "truly", "indeed"), 1),
    ("진짜", ("real", "really", "genuine"), 2),
    ("감사하다", ("to thank", "to appreciate"), 1),
    ("고맙다", ("to be thankful", "thank you"), 1),
    ("미안하다", ("to be sorry",), 1),
    ("죄송하다", ("to be sorry (polite)",), 1),
    ("안녕하세요", ("hello", "good day (polite)"), 1),
    ("안녕", ("hi", "bye", "peace"), 1),
    ("친구", ("friend",), 1),
    ("시간", ("time", "hour"), 1),
    ("오늘", ("today",), 1),
    ("내일", ("tomorrow",), 1),
    ("어제", ("yesterday",), 1),
    ("커피", ("coffee",), 1),
    ("학교", ("school",), 1),
    ("사람", ("person", "people"), 1),
    ("마음", ("heart", "mind", "feeling"), 1),
    ("약속", ("promise", "appointment"), 1),
    ("행복하다", ("to be happy",), 2),
    ("예쁘다", ("to be pretty", "beautiful"), 1),
    ("보고싶다", ("to miss someone", "to want to see"), 2),
    ("한국어", ("Korean language",), 1),
    ("한국", ("Korea", "South Korea"), 1),
    ("나", ("I", "me (casual)"), 1),
    ("저", ("I", "me (humble)"), 1),
    ("너", ("you (casual)",), 1),
    ("우리", ("we", "us", "our"), 1),
    ("그", ("he", "that"), 1),
    ("그녀", ("she", "her"), 3),
    ("누구", ("who",), 1),
    ("무엇", ("what",), 1),
    ("뭐", ("what (colloquial)",), 1),
    ("어디", ("where",), 1),
    ("언제", ("when",), 1),
    ("왜", ("why",), 1),
    ("어떻게", ("how",), 1),
    ("하다", ("to do",), 1),
    ("있다", ("to exist", "to have", "to be"), 1),
    ("없다", ("to not exist", "to not have"), 1),
    ("되다", ("to become", "to work out"), 1),
    ("주다", ("to give",), 1),
    ("받다", ("to receive", "to get"), 1),
    ("만나다", ("to meet",), 1),
    ("기다리다", ("to wait",), 1),
    ("생각하다", ("to think",), 1),
    ("믿다", ("to believe", "to trust"), 2),
    ("잊다", ("to forget",), 2),
    ("기억하다", ("to remember",), 2),
    ("도와주다", ("to help",), 2),
    ("지키다", ("to protect", "to keep"), 3),
    ("웃다", ("to laugh", "to smile"), 1),
    ("울다", ("to cry", "to weep"), 1),
    ("화나다", ("to get angry",), 2),
    ("슬프다", ("to be sad",), 1),
    ("기쁘다", ("to be glad", "to be joyful"), 2),
    ("무섭다", ("to be scary", "to be afraid"), 2),
    ("아프다", ("to be sick", "to hurt"), 1),
    ("어렵다", ("to be difficult",), 1),
    ("쉽다", ("to be easy",), 1),
    ("크다", ("to be big", "large"), 1),
    ("작다", ("to be small", "little"), 1),
    ("많다", ("to be many", "much"), 1),
    ("적다", ("to be few", "little"), 1),
    ("빠르다", ("to be fast",), 1),
    ("느리다", ("to be slow",), 1),
    ("비싸다", ("to be expensive",), 1),
    ("싸다", ("to be cheap",), 1),
    ("새롭다", ("to be new",), 2),
    ("아름답다", ("to be beautiful",), 2),
    ("귀엽다", ("to be cute",), 2),
    ("멋있다", ("to be cool", "handsome", "stylish"), 1),
    ("맛있다", ("to be delicious",), 1),
    ("재미있다", ("to be fun", "interesting"), 1),
    ("중요하다", ("to be important",), 2),
    ("필요하다", ("to be necessary",), 2),
    ("가능하다", ("to be possible",), 3),
    ("힘들다", ("to be hard", "tiring"), 2),
    ("바쁘다", ("to be busy",), 1),
    ("피곤하다", ("to be tired",), 1),
    ("지금", ("now",), 1),
    ("항상", ("always",), 2),
    ("매일", ("every day",), 1),
    ("아침", ("morning", "breakfast"), 1),
    ("저녁", ("evening", "dinner"), 1),
    ("밤", ("night",), 1),
    ("집", ("house", "home"), 1),
    ("방", ("room",), 1),
    ("회사", ("company", "office"), 1),
    ("일", ("work", "matter", "day"), 1),
    ("선생님", ("teacher",), 1),
    ("학생", ("student",), 1),
    ("가족", ("family",), 1),
    ("엄마", ("mom", "mother"), 1),
    ("아빠", ("dad", "father"), 1),
    ("오빠", ("older brother (of a female)",), 1),
    ("언니", ("older sister (of a female)",), 1),
    ("형", ("older brother (of a male)",), 1),
    ("누나", ("older sister (of a male)",), 1),
    ("물", ("water",), 1),
    ("밥", ("cooked rice", "meal"), 1),
    ("음식", ("food",), 1),
    ("영화", ("movie", "film"), 1),
    ("노래", ("song",), 1),
    ("음악", ("music",), 1),
    ("전화", ("telephone", "call"), 1),
    ("이름", ("name",), 1),
    ("말", ("word", "speech", "language"), 1),
    ("이유", ("reason",), 2),
    ("문제", ("problem", "question"), 2),
    ("꿈", ("dream",), 2),
    ("비밀", ("secret",), 3),
    ("운명", ("fate", "destiny"), 4),
    ("기억", ("memory",), 2),
    ("눈물", ("tears",), 3),
    ("목소리", ("voice",), 2),
    ("얼굴", ("face",), 1),
    ("손", ("hand",), 1),
    ("눈", ("eye", "snow"), 1),
    ("날씨", ("weather",), 1),
    ("비", ("rain",), 1),
    ("바람", ("wind", "wish"), 2),
    ("하늘", ("sky",), 2),
    ("바다", ("sea", "ocean"), 1),
    ("세상", ("world",), 2),
    ("네", ("yes",), 1),
    ("아니요", ("no",), 1),
    ("같이", ("together",), 1),
    ("함께", ("together",), 2),
    ("너무", ("too much", "very"), 1),
    ("아주", ("very", "quite"), 1),
    ("조금", ("a little",), 1),
    ("아직", ("still", "not yet"), 1),
    ("벌써", ("already",), 2),
    ("하지만", ("but", "however"), 1),
    ("그래서", ("so", "therefore"), 1),
    ("그리고", ("and",), 1),
    ("만약", ("if", "in case"), 3),
    ("결심하다", ("to decide", "to make up one's mind"), 4),
    ("갈등", ("conflict", "discord"), 5),
    ("모순", ("contradiction", "paradox"), 6),
)

_TOPIK_LEVELS: dict[str, int] = {surface: level for surface, _, level in _FALLBACK_KO_ROWS}


def fallback_korean_keys() -> frozenset[str]:
    return frozenset(surface for surface, _, _ in _FALLBACK_KO_ROWS)


def _decompose_syllable(ch: str) -> tuple[int, int, int] | None:
    cp = ord(ch)
    if _HANGUL_BASE <= cp <= _HANGUL_END:
        code = cp - _HANGUL_BASE
        lead = code // _MEDIAL_FINAL
        medial = (code % _MEDIAL_FINAL) // _FINAL_COUNT
        tail = code % _FINAL_COUNT
        return lead, medial, tail
    return None


def _compose_syllable(lead: int, medial: int, tail: int) -> str:
    return chr(_HANGUL_BASE + lead * _MEDIAL_FINAL + medial * _FINAL_COUNT + tail)


_H_CODA_ASPIRATION_MAP: dict[int, int] = {
    0: 15,
    3: 16,
    12: 14,
}

_H_CODA_RESIDUAL: dict[int, int] = {
    27: 0,
    6: 4,
    15: 8,
}

_OBSTRUENT_BEFORE_H_MAP: dict[int, tuple[int, int]] = {
    1: (0, 15),
    2: (0, 15),
    24: (0, 15),
    9: (8, 15),
    7: (0, 16),
    19: (0, 16),
    20: (0, 16),
    25: (0, 16),
    22: (0, 14),
    23: (0, 14),
    5: (4, 14),
    17: (0, 17),
    26: (0, 17),
    11: (8, 17),
}

_NASALIZE_VELAR: frozenset[int] = frozenset({1, 2, 3, 9, 24})
_NASALIZE_CORONAL: frozenset[int] = frozenset({7, 19, 20, 22, 23, 25, 27})
_NASALIZE_LABIAL: frozenset[int] = frozenset({14, 17, 18, 26})


def _apply_hangul_phonology(syllables: list[list[int]]) -> str:
    n = len(syllables)
    for idx in range(n - 1):
        prev = syllables[idx]
        nxt = syllables[idx + 1]
        tail = prev[2]
        lead = nxt[0]
        medial = nxt[1]

        if lead == 11 and medial == 20:
            if tail == 7:
                prev[2] = 0
                nxt[0] = 12
                continue
            if tail == 25:
                prev[2] = 0
                nxt[0] = 14
                continue
            if tail == 13:
                prev[2] = 8
                nxt[0] = 14
                continue

        if tail == 7 and lead == 18 and medial == 20:
            prev[2] = 0
            nxt[0] = 14
            continue

        if tail in _H_CODA_RESIDUAL and lead in _H_CODA_ASPIRATION_MAP:
            prev[2] = _H_CODA_RESIDUAL[tail]
            nxt[0] = _H_CODA_ASPIRATION_MAP[lead]
            continue

        if lead == 18 and tail in _OBSTRUENT_BEFORE_H_MAP:
            new_tail, new_lead = _OBSTRUENT_BEFORE_H_MAP[tail]
            prev[2] = new_tail
            nxt[0] = new_lead
            continue

        if lead in (2, 6):
            if tail in _NASALIZE_VELAR:
                prev[2] = 21
            elif tail in _NASALIZE_CORONAL:
                prev[2] = 4
            elif tail in _NASALIZE_LABIAL:
                prev[2] = 16
        elif lead == 5:
            if tail in (16, 21):
                nxt[0] = 2
            elif tail in (1, 2, 24):
                prev[2] = 21
                nxt[0] = 2
            elif tail in (17, 26):
                prev[2] = 16
                nxt[0] = 2

    out: list[str] = []
    for idx, (lead, medial, tail) in enumerate(syllables):
        prev_syl = syllables[idx - 1] if idx > 0 else None
        next_syl = syllables[idx + 1] if idx + 1 < n else None

        if (
            prev_syl is not None
            and prev_syl[2] in (4, 8)
            and lead == 5
        ) or (
            prev_syl is not None
            and prev_syl[2] == 8
            and lead == 2
        ):
            onset = "l"
        else:
            onset = _INITIALS[lead]

        if tail == 4 and next_syl is not None and next_syl[0] == 5:
            coda = "l"
        elif tail != 0 and next_syl is not None and next_syl[0] == 11:
            coda = _FINALS_LIAISON[tail]
        else:
            coda = _FINALS_DEFAULT[tail]

        out.append(onset + _MEDIALS[medial] + coda)
    return "".join(out)


def romanize_korean(text: str) -> str:
    if not text:
        return ""

    normalized = unicodedata.normalize("NFC", text)
    out: list[str] = []
    run: list[list[int]] = []

    def _flush_run() -> None:
        if run:
            out.append(_apply_hangul_phonology(run))
            run.clear()

    for ch in normalized:
        parts = _decompose_syllable(ch)
        if parts is not None:
            run.append([parts[0], parts[1], parts[2]])
            continue

        _flush_run()
        mapped = _COMPAT_JAMO_MAP.get(ch)
        if mapped is not None:
            out.append(mapped)
            continue

        cp = ord(ch)
        if 0x1100 <= cp <= 0x1112:
            out.append(_INITIALS[cp - 0x1100])
        elif 0x1161 <= cp <= 0x1175:
            out.append(_MEDIALS[cp - 0x1161])
        elif 0x11A8 <= cp <= 0x11C2:
            out.append(_FINALS_DEFAULT[cp - 0x11A7])
        elif 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F:
            out.append("")
        else:
            out.append(ch)

    _flush_run()
    return "".join(out)


def _add_candidate(out: list[str], seen: set[str], word: str, candidate: str) -> None:
    if candidate and candidate != word and candidate not in seen:
        seen.add(candidate)
        out.append(candidate)


def _expand_stem_to_lemmas(stem: str, word: str, out: list[str], seen: set[str]) -> None:
    if not stem:
        return
    _add_candidate(out, seen, word, stem + "다")

    last_parts = _decompose_syllable(stem[-1])
    if last_parts is None:
        return
    lead, medial, tail = last_parts
    prefix = stem[:-1]

    if tail == 20:
        base_no_ss = prefix + _compose_syllable(lead, medial, 0)
        _add_candidate(out, seen, word, base_no_ss + "다")
        if medial == 9:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 8, 0) + "다")
        elif medial == 14:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 13, 0) + "다")
        elif medial == 6:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 20, 0) + "다")
        elif medial == 1:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 0, 0) + "다")
        elif medial == 4:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 18, 0) + "다")
    elif tail == 0:
        if medial == 9:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 8, 0) + "다")
        elif medial == 14:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 13, 0) + "다")
        elif medial == 6:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 20, 0) + "다")
        elif medial == 4:
            _add_candidate(out, seen, word, prefix + _compose_syllable(lead, 18, 0) + "다")
        if stem.endswith("워") and prefix:
            prev_parts = _decompose_syllable(prefix[-1])
            if prev_parts is not None and prev_parts[2] == 0:
                rebuilt = prefix[:-1] + _compose_syllable(prev_parts[0], prev_parts[1], 17)
                _add_candidate(out, seen, word, rebuilt + "다")
        if stem.endswith("라") and prefix:
            prev_parts = _decompose_syllable(prefix[-1])
            if prev_parts is not None and prev_parts[2] == 8:
                rebuilt = prefix[:-1] + _compose_syllable(prev_parts[0], prev_parts[1], 0) + "르"
                _add_candidate(out, seen, word, rebuilt + "다")
    elif tail == 8:
        _add_candidate(out, seen, word, prefix + _compose_syllable(lead, medial, 7) + "다")


def deinflect_korean(word: str) -> list[str]:
    if len(word) < 2:
        return []

    out: list[str] = []
    seen: set[str] = set()

    for ending in _HADA_ENDINGS:
        if word.endswith(ending) and len(word) > len(ending):
            stem = word[: -len(ending)]
            _add_candidate(out, seen, word, stem + "하다")
            _add_candidate(out, seen, word, stem)

    for ending in _PAST_ENDINGS:
        if word.endswith(ending) and len(word) > len(ending):
            stem = word[: -len(ending)]
            _expand_stem_to_lemmas(stem, word, out, seen)
            if ending.startswith("였"):
                _add_candidate(out, seen, word, stem + "이다")
                _add_candidate(out, seen, word, stem + "하다")

    if word.endswith("니다") and len(word) > 2:
        stem_before = word[:-2]
        last_parts = _decompose_syllable(stem_before[-1])
        if last_parts is not None and last_parts[2] == 17:
            rebuilt = stem_before[:-1] + _compose_syllable(last_parts[0], last_parts[1], 0)
            _add_candidate(out, seen, word, rebuilt + "다")

    for ending in _VERB_ENDINGS:
        if word.endswith(ending) and len(word) > len(ending):
            stem = word[: -len(ending)]
            _expand_stem_to_lemmas(stem, word, out, seen)

    for particle in _PARTICLES:
        if word.endswith(particle) and len(word) > len(particle):
            stem = word[: -len(particle)]
            if len(stem) >= 1:
                _add_candidate(out, seen, word, stem)

    return out


def _build_fallback_entries() -> dict[str, KoreanEntry]:
    return {
        surface: KoreanEntry(surface=surface, definitions=defs, topik=topik)
        for surface, defs, topik in _FALLBACK_KO_ROWS
    }


def parse_kengdic_lines(
    lines: list[str] | tuple[str, ...],
    max_defs: int = 4,
) -> dict[str, KoreanEntry]:
    grouped: dict[str, list[str]] = {}
    surface_col = 1
    gloss_col = 3

    for line_idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if line_idx == 0 and any(col.lower() in ("surface", "gloss", "word") for col in parts):
            lower_cols = [col.strip().lower() for col in parts]
            if "surface" in lower_cols:
                surface_col = lower_cols.index("surface")
            elif "word" in lower_cols:
                surface_col = lower_cols.index("word")
            if "gloss" in lower_cols:
                gloss_col = lower_cols.index("gloss")
            elif "def" in lower_cols:
                gloss_col = lower_cols.index("def")
            continue

        if len(parts) <= max(surface_col, gloss_col):
            continue
        surface = unicodedata.normalize("NFC", parts[surface_col].strip())
        gloss = parts[gloss_col].strip()
        if not surface or not gloss or gloss == "NULL":
            continue
        defs = grouped.setdefault(surface, [])
        if len(defs) < max_defs and gloss not in defs:
            defs.append(gloss)

    return {
        surface: KoreanEntry(
            surface=surface,
            definitions=tuple(defs),
            topik=_TOPIK_LEVELS.get(surface),
        )
        for surface, defs in grouped.items()
    }


_KIWI_PREDICATE_TAGS: frozenset[str] = frozenset({"VV", "VA", "VX", "VCP", "VCN"})
_KIWI_DERIV_VERB_TAGS: frozenset[str] = frozenset({"XSV", "XSA"})
_KIWI_SUBSTANTIVE_TAGS: frozenset[str] = frozenset(
    {"NNG", "NNP", "NNB", "NP", "NR", "MAG", "MAJ", "MM", "IC", "XR"}
)
_KIWI_NOUN_COMPOUND_TAGS: frozenset[str] = frozenset({"NNG", "NNP", "XSN", "XR"})


def _extract_kiwi_lemmas(tokens: list[Any], word: str) -> list[str]:
    candidates: list[str] = []
    seen: set[str] = set()
    parsed: list[tuple[str, str]] = [
        (str(getattr(tok, "form", "")), str(getattr(tok, "tag", "")).split("-", 1)[0])
        for tok in tokens
    ]
    n = len(parsed)

    for idx in range(n - 1):
        form, tag = parsed[idx]
        next_form, next_tag = parsed[idx + 1]
        if (
            form
            and next_form
            and tag in ("NNG", "NNP", "XR", "MAG")
            and next_tag in _KIWI_DERIV_VERB_TAGS
        ):
            _add_candidate(candidates, seen, word, f"{form}{next_form}다")

    for idx, (form, tag) in enumerate(parsed):
        if form and tag in _KIWI_PREDICATE_TAGS:
            _add_candidate(candidates, seen, word, f"{form}다")
            if idx + 1 < n and parsed[idx + 1][1] == "VX" and parsed[idx + 1][0]:
                _add_candidate(candidates, seen, word, f"{form}{parsed[idx + 1][0]}다")

    noun_run: list[str] = []
    for form, tag in parsed:
        if form and tag in _KIWI_NOUN_COMPOUND_TAGS:
            noun_run.append(form)
        elif noun_run:
            break
    if len(noun_run) >= 2:
        _add_candidate(candidates, seen, word, "".join(noun_run))

    for form, tag in parsed:
        if form and tag in _KIWI_SUBSTANTIVE_TAGS:
            _add_candidate(candidates, seen, word, form)

    return candidates


class KoreanDictionary:
    def __init__(
        self,
        models_root: Path,
        auto_download: bool = True,
        disable_fallback: bool = False,
        analyzer_mode: Literal["modern", "legacy"] = "modern",
    ) -> None:
        self._tsv_path = models_root / "kengdic.tsv"
        self._auto_download = auto_download
        self._disable_fallback = disable_fallback
        self._analyzer_mode: Literal["modern", "legacy"] = analyzer_mode
        self._lock = threading.RLock()
        self._kiwi_lock = threading.Lock()
        self._kiwi: Any | None = None
        self._kiwi_init_attempted = False
        self._entries: dict[str, KoreanEntry] = (
            {} if disable_fallback else _build_fallback_entries()
        )
        self._ready = False
        self._loading = False
        self._thread: threading.Thread | None = None

    @property
    def is_ready(self) -> bool:
        with self._lock:
            return self._ready

    @property
    def has_fallback(self) -> bool:
        return not self._disable_fallback

    @property
    def entry_count(self) -> int:
        with self._lock:
            return len(self._entries)

    def _ensure_kiwi(self) -> Any | None:
        if self._analyzer_mode == "legacy":
            return None
        with self._kiwi_lock:
            if not self._kiwi_init_attempted:
                self._kiwi_init_attempted = True
                try:
                    kiwipiepy_mod: Any = importlib.import_module("kiwipiepy")
                    self._kiwi = kiwipiepy_mod.Kiwi()
                except Exception:
                    self._kiwi = None
            return self._kiwi

    @property
    def backend_name(self) -> str:
        if self._analyzer_mode == "legacy":
            return "regex-stemmer+kengdic"
        return (
            "kiwipiepy+kengdic"
            if self._ensure_kiwi() is not None
            else "regex-stemmer+kengdic"
        )

    def add_glossary_words(self, terms: list[str]) -> int:
        kiwi = self._ensure_kiwi()
        if kiwi is None:
            return 0
        added = 0
        with self._kiwi_lock:
            for raw_term in terms:
                term = unicodedata.normalize("NFC", raw_term.strip())
                if not term:
                    continue
                try:
                    kiwi.add_user_word(term, "NNP")
                    added += 1
                except Exception:
                    continue
        return added

    def load_from_lines(self, lines: list[str] | tuple[str, ...], mark_ready: bool = True) -> int:
        parsed = parse_kengdic_lines(lines)
        merged = dict(parsed)
        if not self._disable_fallback:
            for key, entry in _build_fallback_entries().items():
                merged.setdefault(key, entry)
        with self._lock:
            self._entries = merged
            if mark_ready:
                self._ready = True
            return len(self._entries)

    def load_from_file(self, path: Path | None = None) -> int:
        target = path or self._tsv_path
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        return self.load_from_lines(lines, mark_ready=True)

    def start_background_load(self) -> None:
        with self._lock:
            if self._ready or self._loading:
                return
            if not self._auto_download and not self._tsv_path.exists():
                return
            self._loading = True
        self._thread = threading.Thread(
            target=self._background_worker,
            name="kengdic-loader",
            daemon=True,
        )
        self._thread.start()

    def _download_kengdic(self) -> None:
        self._tsv_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._tsv_path.with_suffix(self._tsv_path.suffix + ".part")
        print("[asr-sidecar] Downloading KengDic Korean dictionary ...", flush=True)
        req = urllib.request.Request(
            KENGDIC_TSV_URL,
            headers={"User-Agent": "pinyin-stream-sidecar/3.0"},
        )
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    raw_bytes = resp.read()
                tmp_path.write_bytes(raw_bytes)
                tmp_path.replace(self._tsv_path)
                return
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(1.5)
        if last_err is not None:
            raise last_err

    def _background_worker(self) -> None:
        try:
            if not self._tsv_path.exists():
                if not self._auto_download:
                    return
                self._download_kengdic()
            count = self.load_from_file(self._tsv_path)
            print(f"[asr-sidecar] KengDic ready ({count} entries)", flush=True)
        except Exception as exc:
            print(
                f"[asr-sidecar] KengDic unavailable ({exc}); using built-in fallback",
                flush=True,
            )
        finally:
            with self._lock:
                self._loading = False

    def segment_and_lookup(self, text: str) -> list[DictSegment]:
        if not text:
            return []

        with self._lock:
            entries = self._entries

        segments: list[DictSegment] = []
        for match in _TOKEN_RE.finditer(text):
            token = match.group(0)
            start_idx = match.start()
            end_idx = match.end()

            if _HANGUL_TOKEN_RE.search(token) is None:
                segments.append(
                    DictSegment(
                        text=token,
                        simplified=token,
                        traditional=token,
                        pinyin="",
                        definitions=[],
                        hsk_level=None,
                        start_idx=start_idx,
                        end_idx=end_idx,
                        reading="",
                        romanization="",
                        lemma=None,
                        level_label=None,
                    )
                )
                continue

            norm_token = unicodedata.normalize("NFC", token)
            rr = romanize_korean(norm_token)
            entry = entries.get(norm_token)
            lemma: str | None = None
            if entry is None:
                kiwi = self._ensure_kiwi()
                if kiwi is not None:
                    with self._kiwi_lock:
                        kiwi_tokens: list[Any] = list(kiwi.tokenize(norm_token))
                    kiwi_candidates = _extract_kiwi_lemmas(kiwi_tokens, norm_token)
                    for candidate in kiwi_candidates:
                        found = entries.get(candidate)
                        if found is not None:
                            entry = found
                            lemma = candidate
                            break
                    if entry is None and kiwi_candidates:
                        lemma = kiwi_candidates[0]
                if entry is None:
                    for candidate in deinflect_korean(norm_token):
                        found = entries.get(candidate)
                        if found is not None:
                            entry = found
                            lemma = candidate
                            break

            defs = list(entry.definitions[:4]) if entry is not None else []
            topik = (
                entry.topik
                if entry is not None and entry.topik is not None
                else _TOPIK_LEVELS.get(lemma or norm_token)
            )
            level_label = f"TOPIK {topik}" if topik is not None else None
            segments.append(
                DictSegment(
                    text=token,
                    simplified=token,
                    traditional=token,
                    pinyin=rr,
                    definitions=defs,
                    hsk_level=None,
                    start_idx=start_idx,
                    end_idx=end_idx,
                    reading=rr,
                    romanization=rr,
                    lemma=lemma,
                    level_label=level_label,
                )
            )

        return segments
