from __future__ import annotations

import gzip
import importlib
import json
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

import pykakasi

from .protocol import DictSegment

JMDICT_GZ_URLS: tuple[str, ...] = (
    "http://ftp.edrdg.org/pub/Nihongo/JMdict_e.gz",
    "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
)

_KANJI_RE = re.compile(r"[\u4e00-\u9fff]")
_JA_CHAR_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\u3005\u30fc]")
_KANA_ONLY_RE = re.compile(r"^[\u3040-\u309f\u30a0-\u30ff\u30fc]+$")
_MAX_WORD_LEN = 12

_GODAN_I_TO_U: dict[str, str] = {
    "い": "う",
    "き": "く",
    "ぎ": "ぐ",
    "し": "す",
    "ち": "つ",
    "に": "ぬ",
    "び": "ぶ",
    "み": "む",
    "り": "る",
}

_GODAN_A_TO_U: dict[str, str] = {
    "わ": "う",
    "か": "く",
    "が": "ぐ",
    "さ": "す",
    "た": "つ",
    "な": "ぬ",
    "ば": "ぶ",
    "ま": "む",
    "ら": "る",
}

_GODAN_E_TO_U: dict[str, str] = {
    "え": "う",
    "け": "く",
    "げ": "ぐ",
    "せ": "す",
    "て": "つ",
    "ね": "ぬ",
    "べ": "ぶ",
    "め": "む",
    "れ": "る",
}


@dataclass(frozen=True)
class JapaneseEntry:
    surface: str
    reading: str
    definitions: tuple[str, ...]
    jlpt: int | None = None
    pos: tuple[str, ...] = ()


@dataclass(frozen=True)
class _JmdictSense:
    stagk: frozenset[str]
    stagr: frozenset[str]
    pos: tuple[str, ...]
    glosses: tuple[str, ...]
    usually_kana: bool


_UNIDIC_POS_PATTERNS: dict[str, tuple[str, ...]] = {
    "動詞": ("verb",),
    "形容詞": ("adjective (keiyoushi)", "adj-i"),
    "形状詞": ("adjectival nouns", "keiyodoshi", "adj-na"),
    "名詞": ("noun",),
    "副詞": ("adverb",),
    "接続詞": ("conjunction",),
    "感動詞": ("interjection",),
    "代名詞": ("pronoun",),
    "連体詞": ("pre-noun adjectival",),
}


_FALLBACK_JA_ROWS: tuple[tuple[str, str, tuple[str, ...], int], ...] = (
    ("食べる", "たべる", ("to eat",), 5),
    ("飲む", "のむ", ("to drink", "to swallow"), 5),
    ("行く", "いく", ("to go", "to move toward"), 5),
    ("来る", "くる", ("to come", "to arrive"), 5),
    ("見る", "みる", ("to see", "to look", "to watch"), 5),
    ("話す", "はなす", ("to talk", "to speak", "to converse"), 5),
    ("聞く", "きく", ("to hear", "to listen", "to ask"), 5),
    ("分かる", "わかる", ("to understand", "to comprehend", "to know"), 5),
    ("好き", "すき", ("liked", "favorite", "fond of"), 5),
    ("大丈夫", "だいじょうぶ", ("safe", "all right", "okay"), 5),
    ("本当", "ほんとう", ("truth", "reality", "really"), 5),
    ("本当に", "ほんとうに", ("really", "truly"), 5),
    ("ありがとう", "ありがとう", ("thank you", "thanks"), 5),
    ("ごめん", "ごめん", ("sorry", "excuse me", "forgive me"), 4),
    ("ごめんなさい", "ごめんなさい", ("I'm sorry", "excuse me"), 5),
    ("すごい", "すごい", ("amazing", "terrible", "great"), 4),
    ("かわいい", "かわいい", ("cute", "adorable", "lovely"), 5),
    ("時間", "じかん", ("time", "hours"), 5),
    ("友達", "ともだち", ("friend", "companion"), 5),
    ("学校", "がっこう", ("school",), 5),
    ("先生", "せんせい", ("teacher", "master", "doctor"), 5),
    ("仕事", "しごと", ("work", "job", "occupation"), 5),
    ("今日", "きょう", ("today", "this day"), 5),
    ("明日", "あした", ("tomorrow",), 5),
    ("昨日", "きのう", ("yesterday",), 5),
    ("世界", "せかい", ("the world", "society", "universe"), 4),
    ("約束", "やくそく", ("promise", "agreement", "appointment"), 4),
    ("気持ち", "きもち", ("feeling", "sensation", "mood"), 4),
    ("コーヒー", "こーひー", ("coffee",), 5),
    ("手", "て", ("hand", "arm"), 5),
    ("目", "め", ("eye", "eyeball"), 5),
    ("心", "こころ", ("mind", "heart", "spirit"), 4),
    ("私", "わたし", ("I", "me"), 5),
    ("僕", "ぼく", ("I", "me (male)"), 4),
    ("俺", "おれ", ("I", "me (casual male)"), 3),
    ("君", "きみ", ("you (familiar)",), 4),
    ("あなた", "あなた", ("you",), 5),
    ("彼", "かれ", ("he", "him", "boyfriend"), 4),
    ("彼女", "かのじょ", ("she", "her", "girlfriend"), 4),
    ("みんな", "みんな", ("everyone", "all", "everybody"), 5),
    ("何", "なに", ("what",), 5),
    ("どこ", "どこ", ("where", "what place"), 5),
    ("いつ", "いつ", ("when",), 5),
    ("なぜ", "なぜ", ("why", "how"), 4),
    ("どう", "どう", ("how", "in what way"), 5),
    ("する", "する", ("to do", "to carry out"), 5),
    ("いる", "いる", ("to be (animate)", "to exist"), 5),
    ("ある", "ある", ("to be (inanimate)", "to exist", "to have"), 5),
    ("言う", "いう", ("to say", "to utter", "to call"), 5),
    ("思う", "おもう", ("to think", "to consider", "to feel"), 4),
    ("知る", "しる", ("to know", "to be aware of"), 5),
    ("持つ", "もつ", ("to hold", "to possess", "to carry"), 5),
    ("待つ", "まつ", ("to wait",), 5),
    ("帰る", "かえる", ("to return", "to go home"), 5),
    ("入る", "はいる", ("to enter", "to go into"), 5),
    ("出る", "でる", ("to leave", "to exit", "to appear"), 5),
    ("作る", "つくる", ("to make", "to produce", "to build"), 5),
    ("使う", "つかう", ("to use", "to make use of"), 5),
    ("買う", "かう", ("to buy", "to purchase"), 5),
    ("書く", "かく", ("to write", "to compose"), 5),
    ("読む", "よむ", ("to read",), 5),
    ("走る", "はしる", ("to run",), 5),
    ("歩く", "あるく", ("to walk",), 5),
    ("寝る", "ねる", ("to sleep", "to go to bed"), 5),
    ("起きる", "おきる", ("to get up", "to wake up", "to happen"), 5),
    ("死ぬ", "しぬ", ("to die", "to pass away"), 5),
    ("生きる", "いきる", ("to live", "to exist"), 4),
    ("会う", "あう", ("to meet", "to encounter"), 5),
    ("忘れる", "わすれる", ("to forget",), 5),
    ("覚える", "おぼえる", ("to memorize", "to remember", "to learn"), 5),
    ("信じる", "しんじる", ("to believe", "to trust"), 3),
    ("助ける", "たすける", ("to help", "to save", "to rescue"), 3),
    ("守る", "まもる", ("to protect", "to guard", "to obey"), 3),
    ("笑う", "わらう", ("to laugh", "to smile"), 4),
    ("泣く", "なく", ("to cry", "to weep"), 4),
    ("怒る", "おこる", ("to get angry", "to scold"), 4),
    ("嬉しい", "うれしい", ("happy", "glad", "pleased"), 4),
    ("悲しい", "かなしい", ("sad", "miserable", "sorrowful"), 4),
    ("楽しい", "たのしい", ("enjoyable", "fun", "pleasant"), 5),
    ("怖い", "こわい", ("scary", "frightening", "afraid"), 4),
    ("痛い", "いたい", ("painful", "sore"), 5),
    ("難しい", "むずかしい", ("difficult", "hard"), 5),
    ("簡単", "かんたん", ("simple", "easy", "brief"), 4),
    ("新しい", "あたらしい", ("new", "novel", "fresh"), 5),
    ("古い", "ふるい", ("old", "aged", "ancient"), 5),
    ("大きい", "おおきい", ("big", "large", "great"), 5),
    ("小さい", "ちいさい", ("small", "little", "tiny"), 5),
    ("高い", "たかい", ("high", "tall", "expensive"), 5),
    ("安い", "やすい", ("cheap", "inexpensive"), 5),
    ("早い", "はやい", ("fast", "quick", "early"), 5),
    ("遅い", "おそい", ("slow", "late"), 5),
    ("強い", "つよい", ("strong", "powerful", "mighty"), 5),
    ("弱い", "よわい", ("weak", "frail", "delicate"), 5),
    ("美しい", "うつくしい", ("beautiful", "lovely"), 4),
    ("綺麗", "きれい", ("pretty", "clean", "neat"), 5),
    ("元気", "げんき", ("lively", "healthy", "energetic"), 5),
    ("静か", "しずか", ("quiet", "silent", "peaceful"), 5),
    ("大切", "たいせつ", ("important", "precious", "valuable"), 4),
    ("必要", "ひつよう", ("necessary", "needed", "essential"), 4),
    ("無理", "むり", ("impossible", "unreasonable", "excessive"), 4),
    ("絶対", "ぜったい", ("absolutely", "definitely", "unconditional"), 3),
    ("多分", "たぶん", ("perhaps", "probably", "maybe"), 4),
    ("もちろん", "もちろん", ("of course", "certainly", "naturally"), 3),
    ("やっぱり", "やっぱり", ("as expected", "after all", "still"), 3),
    ("ちょっと", "ちょっと", ("a little", "a bit", "just a minute"), 5),
    ("とても", "とても", ("very", "awfully", "exceedingly"), 5),
    ("まだ", "まだ", ("still", "not yet"), 5),
    ("もう", "もう", ("already", "soon", "more"), 5),
    ("ずっと", "ずっと", ("continuously", "all the time", "much more"), 4),
    ("いつも", "いつも", ("always", "usually"), 5),
    ("今", "いま", ("now", "the present time"), 5),
    ("毎日", "まいにち", ("every day",), 5),
    ("今年", "ことし", ("this year",), 5),
    ("夜", "よる", ("evening", "night"), 5),
    ("朝", "あさ", ("morning",), 5),
    ("家", "いえ", ("house", "residence", "family"), 5),
    ("部屋", "へや", ("room", "chamber"), 5),
    ("車", "くるま", ("car", "automobile", "vehicle"), 5),
    ("電車", "でんしゃ", ("train", "electric train"), 5),
    ("駅", "えき", ("station", "train station"), 5),
    ("雨", "あめ", ("rain",), 5),
    ("雪", "ゆき", ("snow",), 5),
    ("風", "かぜ", ("wind", "breeze"), 5),
    ("空", "そら", ("sky", "the air"), 5),
    ("海", "うみ", ("sea", "ocean"), 5),
    ("山", "やま", ("mountain", "hill"), 5),
    ("花", "はな", ("flower", "blossom"), 5),
    ("水", "みず", ("water",), 5),
    ("お茶", "おちゃ", ("tea", "green tea"), 5),
    ("ご飯", "ごはん", ("cooked rice", "meal"), 5),
    ("音楽", "おんがく", ("music",), 5),
    ("映画", "えいが", ("movie", "film"), 5),
    ("写真", "しゃしん", ("photograph", "photo"), 5),
    ("電話", "でんわ", ("telephone", "phone call"), 5),
    ("名前", "なまえ", ("name", "full name"), 5),
    ("言葉", "ことば", ("language", "word", "expression"), 5),
    ("理由", "りゆう", ("reason", "pretext", "motive"), 4),
    ("意味", "いみ", ("meaning", "significance", "sense"), 4),
    ("問題", "もんだい", ("question", "problem", "issue"), 5),
    ("答え", "こたえ", ("answer", "reply", "solution"), 4),
    ("夢", "ゆめ", ("dream",), 4),
    ("希望", "きぼう", ("hope", "wish", "aspiration"), 3),
    ("秘密", "ひみつ", ("secret", "secrecy", "mystery"), 3),
    ("運命", "うんめい", ("fate", "destiny"), 2),
    ("記憶", "きおく", ("memory", "recollection"), 3),
    ("笑顔", "えがお", ("smiling face", "smile"), 3),
    ("涙", "なみだ", ("tear", "tears"), 3),
    ("声", "こえ", ("voice",), 5),
    ("顔", "かお", ("face", "look"), 5),
    ("体", "からだ", ("body", "health"), 5),
    ("家族", "かぞく", ("family",), 5),
    ("父", "ちち", ("father",), 5),
    ("母", "はは", ("mother",), 5),
    ("子供", "こども", ("child", "children"), 5),
    ("大人", "おとな", ("adult",), 5),
    ("一人", "ひとり", ("one person", "alone", "single"), 5),
    ("上手", "じょうず", ("skillful", "proficient", "good at"), 5),
    ("下手", "へた", ("unskillful", "poor", "awkward"), 5),
    ("人気", "にんき", ("popularity", "popular", "public favor"), 4),
    ("行う", "おこなう", ("to perform", "to do", "to conduct", "to carry out"), 4),
    ("おはよう", "おはよう", ("good morning",), 5),
    ("こんにちは", "こんにちは", ("hello", "good afternoon"), 5),
    ("こんばんは", "こんばんは", ("good evening",), 5),
    ("さようなら", "さようなら", ("farewell", "goodbye"), 5),
    ("すみません", "すみません", ("excuse me", "I'm sorry", "thank you"), 5),
    ("お願い", "おねがい", ("request", "wish", "please"), 4),
    ("よろしく", "よろしく", ("well", "properly", "best regards"), 4),
    ("ただいま", "ただいま", ("I'm home", "here I am"), 4),
    ("おかえり", "おかえり", ("welcome home",), 4),
    ("はい", "はい", ("yes", "understood"), 5),
    ("いいえ", "いいえ", ("no", "not at all"), 5),
    ("でも", "でも", ("but", "however", "even"), 5),
    ("だから", "だから", ("so", "therefore"), 5),
    ("しかし", "しかし", ("however", "but"), 5),
    ("もし", "もし", ("if", "in case", "supposing"), 4),
    ("そして", "そして", ("and", "and then", "thus"), 5),
    ("覚悟", "かくご", ("resolution", "readiness", "preparedness"), 1),
    ("矛盾", "むじゅん", ("contradiction", "inconsistency"), 1),
    ("瞬間", "しゅんかん", ("moment", "second", "instant"), 3),
    ("奇跡", "きせき", ("miracle", "wonder", "marvel"), 2),
)

_JLPT_LEVELS: dict[str, int] = {surface: level for surface, _, _, level in _FALLBACK_JA_ROWS}


def fallback_japanese_keys() -> frozenset[str]:
    return frozenset(surface for surface, _, _, _ in _FALLBACK_JA_ROWS)


def contains_kanji(s: str) -> bool:
    return _KANJI_RE.search(s) is not None


def kata_to_hira(text: str) -> str:
    if not text:
        return ""
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if 0x30A1 <= cp <= 0x30F6:
            out.append(chr(cp - 0x60))
        else:
            out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class _FugashiToken:
    surface: str
    start_idx: int
    end_idx: int
    pos1: str
    pos2: str
    orth_base: str
    lemma_base: str
    kana: str
    pron: str
    lform: str = ""


def _clean_unidic_field(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text == "*" else text


def _strip_unidic_lemma_suffix(lemma: str) -> str:
    if not lemma:
        return ""
    dash = lemma.find("-")
    return lemma[:dash] if dash > 0 else lemma


def _group_fugashi_tokens(tokens: list[_FugashiToken]) -> list[list[_FugashiToken]]:
    groups: list[list[_FugashiToken]] = []
    n = len(tokens)
    i = 0
    while i < n:
        head = tokens[i]
        if head.pos1 not in ("動詞", "形容詞"):
            groups.append([head])
            i += 1
            continue

        group: list[_FugashiToken] = [head]
        j = i + 1
        while j < n and tokens[j].start_idx == group[-1].end_idx:
            nxt = tokens[j]
            if nxt.pos1 == "助動詞":
                if nxt.orth_base == "だ":
                    break
                if nxt.orth_base == "です" and group[-1].orth_base not in (
                    "ぬ",
                    "ず",
                    "ない",
                    "ます",
                ):
                    break
                group.append(nxt)
                j += 1
                continue
            if (
                nxt.pos1 == "形容詞"
                and nxt.pos2 == "非自立可能"
                and nxt.orth_base == "ない"
            ):
                group.append(nxt)
                j += 1
                continue
            if (
                nxt.pos1 == "助詞"
                and nxt.pos2 == "接続助詞"
                and nxt.lemma_base == "て"
                and j + 1 < n
            ):
                after = tokens[j + 1]
                if (
                    after.start_idx == nxt.end_idx
                    and after.pos1 == "動詞"
                    and after.pos2 == "非自立可能"
                    and after.orth_base in ("いる", "てる", "おる")
                ):
                    group.append(nxt)
                    group.append(after)
                    j += 2
                    continue
            break

        groups.append(group)
        i = j
    return groups


def _is_ja_char(ch: str) -> bool:
    return _JA_CHAR_RE.match(ch) is not None


def _is_kana_only(s: str) -> bool:
    return bool(s) and _KANA_ONLY_RE.match(s) is not None


def _add_candidate(out: list[str], seen: set[str], surface: str, candidate: str) -> None:
    if candidate and candidate != surface and candidate not in seen:
        seen.add(candidate)
        out.append(candidate)


def _expand_masu_stem(stem: str, surface: str, out: list[str], seen: set[str]) -> None:
    if not stem:
        return
    if stem == "し":
        _add_candidate(out, seen, surface, "する")
    elif stem.endswith("し"):
        _add_candidate(out, seen, surface, stem[:-1] + "す")
        _add_candidate(out, seen, surface, stem[:-1] + "する")
    if stem in ("来", "き"):
        _add_candidate(out, seen, surface, "来る")
        _add_candidate(out, seen, surface, "くる")
    last = stem[-1]
    u_char = _GODAN_I_TO_U.get(last)
    if u_char is not None:
        _add_candidate(out, seen, surface, stem[:-1] + u_char)
    _add_candidate(out, seen, surface, stem + "る")


def _expand_nai_stem(stem: str, surface: str, out: list[str], seen: set[str]) -> None:
    if not stem:
        return
    if stem == "し":
        _add_candidate(out, seen, surface, "する")
    elif stem.endswith("し"):
        _add_candidate(out, seen, surface, stem[:-1] + "する")
    if stem in ("来", "こ"):
        _add_candidate(out, seen, surface, "来る")
        _add_candidate(out, seen, surface, "くる")
    if stem.endswith("く"):
        _add_candidate(out, seen, surface, stem[:-1] + "い")
    last = stem[-1]
    u_char = _GODAN_A_TO_U.get(last)
    if u_char is not None:
        _add_candidate(out, seen, surface, stem[:-1] + u_char)
    _add_candidate(out, seen, surface, stem + "る")


def _expand_te_stem(stem: str, voiced: bool, surface: str, out: list[str], seen: set[str]) -> None:
    if not stem:
        return
    if voiced:
        if stem.endswith("ん"):
            base = stem[:-1]
            if base:
                for ending in ("む", "ぶ", "ぬ"):
                    _add_candidate(out, seen, surface, base + ending)
        elif stem.endswith("い"):
            base = stem[:-1]
            if base:
                _add_candidate(out, seen, surface, base + "ぐ")
        return

    if stem in ("行っ", "いっ"):
        _add_candidate(out, seen, surface, "行く")
        _add_candidate(out, seen, surface, "いく")
    if stem.endswith("っ"):
        base = stem[:-1]
        if base:
            for ending in ("る", "う", "つ"):
                _add_candidate(out, seen, surface, base + ending)
            if base in ("行", "い"):
                _add_candidate(out, seen, surface, base + "く")
    if stem.endswith("い"):
        base = stem[:-1]
        if base:
            _add_candidate(out, seen, surface, base + "く")
    if stem == "し":
        _add_candidate(out, seen, surface, "する")
    elif stem.endswith("し"):
        base = stem[:-1]
        _add_candidate(out, seen, surface, base + "す")
        _add_candidate(out, seen, surface, base + "する")
        _add_candidate(out, seen, surface, base)
    if stem in ("来", "き"):
        _add_candidate(out, seen, surface, "来る")
        _add_candidate(out, seen, surface, "くる")
    _add_candidate(out, seen, surface, stem + "る")


def deinflect_japanese(surface: str) -> list[str]:
    if len(surface) < 2:
        return []

    out: list[str] = []
    seen: set[str] = set()

    for suffix in ("ませんでした", "ました", "ません", "ましょう", "ます"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_masu_stem(surface[: -len(suffix)], surface, out, seen)

    for suffix in ("ていません", "ていました", "ています", "ていない", "ている", "ていた", "てる"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_te_stem(surface[: -len(suffix)], False, surface, out, seen)

    for suffix in ("でいません", "でいました", "でいます", "でない", "でいる", "でいた", "でる"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_te_stem(surface[: -len(suffix)], True, surface, out, seen)

    for suffix in ("くなかった", "くない", "かった", "くて", "ければ"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            stem = surface[: -len(suffix)]
            _add_candidate(out, seen, surface, stem + "い")

    for suffix in ("なかった", "なくて", "ない"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_nai_stem(surface[: -len(suffix)], surface, out, seen)

    for suffix in ("たかった", "たくない", "たい"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_masu_stem(surface[: -len(suffix)], surface, out, seen)

    for suffix in ("た", "て"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_te_stem(surface[: -len(suffix)], False, surface, out, seen)

    for suffix in ("だ", "で"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            _expand_te_stem(surface[: -len(suffix)], True, surface, out, seen)

    if surface.endswith("れば") and len(surface) > 2:
        stem = surface[:-2]
        _add_candidate(out, seen, surface, stem + "る")
    elif surface.endswith("ば") and len(surface) > 2:
        stem = surface[:-1]
        u_char = _GODAN_E_TO_U.get(stem[-1])
        if u_char is not None:
            _add_candidate(out, seen, surface, stem[:-1] + u_char)

    for suffix in ("られる", "させる", "よう"):
        if surface.endswith(suffix) and len(surface) > len(suffix):
            stem = surface[: -len(suffix)]
            _add_candidate(out, seen, surface, stem + "る")

    return out


def _build_fallback_entries() -> dict[str, list[JapaneseEntry]]:
    entries: dict[str, list[JapaneseEntry]] = {}
    for surface, reading, defs, jlpt in _FALLBACK_JA_ROWS:
        entries[surface] = [
            JapaneseEntry(
                surface=surface,
                reading=reading,
                definitions=defs,
                jlpt=jlpt,
            )
        ]
    return entries


def _sense_applies_to_kanji(sense: _JmdictSense, keb: str, reb: str) -> bool:
    if sense.stagk and sense.stagr:
        return keb in sense.stagk or reb in sense.stagr
    if sense.stagk:
        return keb in sense.stagk
    if sense.stagr:
        return reb in sense.stagr
    return True


def _collect_sense_data(
    senses: Sequence[_JmdictSense],
    max_defs: int,
) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    glosses: list[str] = []
    pos_tags: list[str] = []
    all_usually_kana = bool(senses)
    for sense in senses:
        if not sense.usually_kana:
            all_usually_kana = False
        for tag in sense.pos:
            if tag not in pos_tags:
                pos_tags.append(tag)
        for gloss in sense.glosses:
            if gloss not in glosses:
                glosses.append(gloss)
                if len(glosses) >= max_defs:
                    break
    return tuple(glosses[:max_defs]), tuple(pos_tags), all_usually_kana


def _append_unique_entry(
    target: dict[str, list[JapaneseEntry]],
    surface: str,
    entry: JapaneseEntry,
) -> None:
    bucket = target.setdefault(surface, [])
    for existing in bucket:
        if existing.reading == entry.reading and existing.definitions == entry.definitions:
            return
    bucket.append(entry)


def _pos_matches_unidic(jmdict_pos: tuple[str, ...], unidic_pos1: str) -> bool:
    if not jmdict_pos or not unidic_pos1:
        return False
    patterns = _UNIDIC_POS_PATTERNS.get(unidic_pos1)
    if not patterns:
        return False
    lowered = " ".join(jmdict_pos).lower()
    return any(pat in lowered for pat in patterns)


def _select_entry(
    candidates: Sequence[JapaneseEntry],
    preferred_reading: str = "",
    pos1: str = "",
) -> JapaneseEntry:
    if len(candidates) == 1:
        return candidates[0]
    norm_pref = kata_to_hira(preferred_reading) if preferred_reading else ""
    best = candidates[0]
    best_score = -1
    for cand in candidates:
        read_score = 2 if norm_pref and kata_to_hira(cand.reading) == norm_pref else 0
        pos_score = 1 if pos1 and _pos_matches_unidic(cand.pos, pos1) else 0
        score = read_score + pos_score
        if score > best_score:
            best_score = score
            best = cand
    return best


def parse_jmdict_xml_entries(
    stream: BinaryIO,
    max_defs: int = 4,
) -> dict[str, list[JapaneseEntry]]:
    entries: dict[str, list[JapaneseEntry]] = {}
    deferred_uk_kebs: list[tuple[str, JapaneseEntry]] = []
    context = ET.iterparse(stream, events=("end",))
    for _event, elem in context:
        if elem.tag != "entry":
            continue

        kebs: list[str] = []
        for k_ele in elem.findall("k_ele"):
            keb_el = k_ele.find("keb")
            if keb_el is None or not keb_el.text:
                continue
            ke_infs = {inf.text or "" for inf in k_ele.findall("ke_inf")}
            if any("rare" in inf.lower() or "out-dated" in inf.lower() for inf in ke_infs):
                continue
            keb_text = keb_el.text.strip()
            if keb_text and keb_text not in kebs:
                kebs.append(keb_text)

        r_eles: list[tuple[str, frozenset[str], bool]] = []
        for r_ele in elem.findall("r_ele"):
            reb_el = r_ele.find("reb")
            if reb_el is None or not reb_el.text:
                continue
            reb_text = reb_el.text.strip()
            if not reb_text:
                continue
            no_kanji = r_ele.find("re_nokanji") is not None
            re_restr = frozenset(
                el.text.strip()
                for el in r_ele.findall("re_restr")
                if el.text and el.text.strip()
            )
            r_eles.append((reb_text, re_restr, no_kanji))

        senses: list[_JmdictSense] = []
        inherited_pos: tuple[str, ...] = ()
        for sense in elem.findall("sense"):
            raw_pos = tuple(
                el.text.strip() for el in sense.findall("pos") if el.text and el.text.strip()
            )
            if raw_pos:
                inherited_pos = raw_pos
            stagk = frozenset(
                el.text.strip() for el in sense.findall("stagk") if el.text and el.text.strip()
            )
            stagr = frozenset(
                el.text.strip() for el in sense.findall("stagr") if el.text and el.text.strip()
            )
            usually_kana = any(
                misc.text is not None and "usually written using kana alone" in misc.text
                for misc in sense.findall("misc")
            )
            sense_glosses: list[str] = []
            for gloss in sense.findall("gloss"):
                lang = gloss.attrib.get("{http://www.w3.org/XML/1998/namespace}lang", "eng")
                if lang != "eng":
                    continue
                if gloss.text:
                    cleaned = gloss.text.strip()
                    if cleaned and cleaned not in sense_glosses:
                        sense_glosses.append(cleaned)
            if sense_glosses:
                senses.append(
                    _JmdictSense(
                        stagk=stagk,
                        stagr=stagr,
                        pos=inherited_pos,
                        glosses=tuple(sense_glosses),
                        usually_kana=usually_kana,
                    )
                )

        if r_eles and senses:
            for keb in kebs:
                valid_rebs = [
                    reb
                    for reb, re_restr, no_kanji in r_eles
                    if not no_kanji and (not re_restr or keb in re_restr)
                ]
                for reb in valid_rebs:
                    if keb == "今日は" and reb == "こんにちは":
                        continue
                    matching = [s for s in senses if _sense_applies_to_kanji(s, keb, reb)]
                    if not matching:
                        continue
                    defs, pos_tags, all_uk = _collect_sense_data(matching, max_defs)
                    if not defs:
                        continue
                    cand = JapaneseEntry(
                        surface=keb,
                        reading=reb,
                        definitions=defs,
                        jlpt=_JLPT_LEVELS.get(keb),
                        pos=pos_tags,
                    )
                    if all_uk:
                        deferred_uk_kebs.append((keb, cand))
                    else:
                        _append_unique_entry(entries, keb, cand)

            for reb, _re_restr, _no_kanji in r_eles:
                matching = [
                    s for s in senses if not s.stagk and (not s.stagr or reb in s.stagr)
                ]
                if not matching:
                    matching = [s for s in senses if not s.stagr or reb in s.stagr]
                if not matching:
                    continue
                defs, pos_tags, _ = _collect_sense_data(matching, max_defs)
                if not defs:
                    continue
                _append_unique_entry(
                    entries,
                    reb,
                    JapaneseEntry(
                        surface=reb,
                        reading=reb,
                        definitions=defs,
                        jlpt=_JLPT_LEVELS.get(reb),
                        pos=pos_tags,
                    ),
                )

        elem.clear()

    for keb, cand in deferred_uk_kebs:
        _append_unique_entry(entries, keb, cand)

    return entries


def parse_jmdict_xml(
    stream: BinaryIO,
    max_defs: int = 4,
) -> dict[str, JapaneseEntry]:
    multi = parse_jmdict_xml_entries(stream, max_defs=max_defs)
    return {surface: bucket[0] for surface, bucket in multi.items() if bucket}


class JapaneseDictionary:
    def __init__(
        self,
        models_root: Path,
        auto_download: bool = True,
        disable_fallback: bool = False,
        analyzer_mode: Literal["modern", "legacy"] = "modern",
    ) -> None:
        self._models_root = models_root
        self._gz_path = models_root / "JMdict_e.gz"
        self._index_path = models_root / "jmdict_index.json"
        self._auto_download = auto_download
        self._disable_fallback = disable_fallback
        self._analyzer_mode: Literal["modern", "legacy"] = analyzer_mode
        self._lock = threading.RLock()
        self._kakasi_lock = threading.Lock()
        self._tagger_lock = threading.Lock()
        self._kakasi: Any = pykakasi.kakasi()
        self._tagger: Any | None = None
        self._tagger_init_attempted = False
        self._entries: dict[str, list[JapaneseEntry]] = (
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

    def _ensure_tagger(self) -> Any | None:
        if self._analyzer_mode == "legacy":
            return None
        with self._tagger_lock:
            if not self._tagger_init_attempted:
                self._tagger_init_attempted = True
                try:
                    fugashi_mod: Any = importlib.import_module("fugashi")
                    self._tagger = fugashi_mod.Tagger()
                except Exception:
                    self._tagger = None
            return self._tagger

    @property
    def backend_name(self) -> str:
        if self._analyzer_mode == "legacy":
            return "pykakasi+jmdict-maxmatch"
        return (
            "fugashi-unidic+jmdict"
            if self._ensure_tagger() is not None
            else "pykakasi+jmdict-maxmatch"
        )

    def _kakasi_convert(self, text: str) -> list[dict[str, str]]:
        with self._kakasi_lock:
            raw: Any = self._kakasi.convert(text)
        return cast(list[dict[str, str]], raw)

    def _reading_and_romaji(self, text: str) -> tuple[str, str]:
        items = self._kakasi_convert(text)
        hira = "".join(item.get("hira", "") for item in items)
        hepburn = "".join(item.get("hepburn", "") for item in items)
        return hira, hepburn

    def _hepburn_from_kana(self, kana: str) -> str:
        if not kana:
            return ""
        items = self._kakasi_convert(kana)
        return "".join(item.get("hepburn", "") for item in items)

    def _merge_entries(
        self,
        parsed: dict[str, list[JapaneseEntry]],
        mark_ready: bool = True,
    ) -> int:
        merged: dict[str, list[JapaneseEntry]] = {
            key: list(val) for key, val in parsed.items() if val
        }
        if not self._disable_fallback:
            for key, bucket in _build_fallback_entries().items():
                merged.setdefault(key, bucket)
        with self._lock:
            self._entries = merged
            if mark_ready:
                self._ready = True
            return len(self._entries)

    def load_from_gz(self, path: Path | None = None, write_cache: bool = True) -> int:
        target = path or self._gz_path
        with gzip.open(target, "rb") as stream:
            parsed = parse_jmdict_xml_entries(cast(BinaryIO, stream))
        if write_cache:
            self._save_index_cache(parsed)
        return self._merge_entries(parsed, mark_ready=True)

    def load_from_index_json(self, path: Path | None = None) -> int:
        target = path or self._index_path
        raw: Any = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return self.entry_count
        raw_dict = cast(dict[str, Any], raw)
        parsed: dict[str, list[JapaneseEntry]] = {}
        if raw_dict.get("_version") == 2 and isinstance(raw_dict.get("entries"), dict):
            entries_map = cast(dict[str, Any], raw_dict["entries"])
            for surface, val in entries_map.items():
                if not isinstance(val, list):
                    continue
                bucket: list[JapaneseEntry] = []
                for item in cast(list[Any], val):
                    if not isinstance(item, list):
                        continue
                    item_list = cast(list[Any], item)
                    if len(item_list) < 2 or not isinstance(item_list[1], list):
                        continue
                    reading = str(item_list[0])
                    defs = tuple(str(d) for d in cast(list[Any], item_list[1])[:4])
                    pos_tags = (
                        tuple(str(p) for p in cast(list[Any], item_list[2]))
                        if len(item_list) >= 3 and isinstance(item_list[2], list)
                        else ()
                    )
                    bucket.append(
                        JapaneseEntry(
                            surface=surface,
                            reading=reading,
                            definitions=defs,
                            jlpt=_JLPT_LEVELS.get(surface),
                            pos=pos_tags,
                        )
                    )
                if bucket:
                    parsed[surface] = bucket
            return self._merge_entries(parsed, mark_ready=True)

        for surface, val in raw_dict.items():
            if not isinstance(val, list):
                continue
            val_list = cast(list[Any], val)
            if len(val_list) < 2:
                continue
            reading = str(val_list[0])
            raw_defs = val_list[1]
            if not isinstance(raw_defs, list):
                continue
            defs = tuple(str(d) for d in cast(list[Any], raw_defs)[:4])
            parsed[surface] = [
                JapaneseEntry(
                    surface=surface,
                    reading=reading,
                    definitions=defs,
                    jlpt=_JLPT_LEVELS.get(surface),
                )
            ]
        return self._merge_entries(parsed, mark_ready=True)

    def _is_v2_index(self, path: Path) -> bool:
        try:
            with path.open("r", encoding="utf-8") as fh:
                head = fh.read(64)
            return '"_version": 2' in head or '"_version":2' in head
        except OSError:
            return False

    def _save_index_cache(self, parsed: dict[str, list[JapaneseEntry]]) -> None:
        self._index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._index_path.with_suffix(".json.part")
        compact = {
            "_version": 2,
            "entries": {
                surface: [
                    [entry.reading, list(entry.definitions[:4]), list(entry.pos)]
                    for entry in bucket
                ]
                for surface, bucket in parsed.items()
            },
        }
        tmp.write_text(json.dumps(compact, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._index_path)

    def start_background_load(self) -> None:
        with self._lock:
            if self._ready or self._loading:
                return
            if (
                not self._auto_download
                and not self._index_path.exists()
                and not self._gz_path.exists()
            ):
                return
            self._loading = True
        self._thread = threading.Thread(
            target=self._background_worker,
            name="jmdict-loader",
            daemon=True,
        )
        self._thread.start()

    def _download_jmdict_gz(self) -> None:
        self._gz_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._gz_path.with_suffix(self._gz_path.suffix + ".part")
        print("[asr-sidecar] Downloading JMdict_e.gz dictionary ...", flush=True)
        last_err: Exception | None = None
        for url in JMDICT_GZ_URLS:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "pinyin-stream-sidecar/3.0"},
            )
            for attempt in range(2):
                try:
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        data = resp.read()
                    tmp_path.write_bytes(data)
                    tmp_path.replace(self._gz_path)
                    return
                except Exception as exc:
                    last_err = exc
                    if attempt == 0:
                        time.sleep(1.0)
        if last_err is not None:
            raise last_err

    def _background_worker(self) -> None:
        try:
            if self._index_path.exists() and (
                self._is_v2_index(self._index_path) or not self._gz_path.exists()
            ):
                count = self.load_from_index_json(self._index_path)
                print(f"[asr-sidecar] JMdict index ready ({count} entries)", flush=True)
                return
            if not self._gz_path.exists():
                if not self._auto_download:
                    return
                self._download_jmdict_gz()
            count = self.load_from_gz(self._gz_path, write_cache=True)
            print(f"[asr-sidecar] JMdict ready ({count} entries)", flush=True)
        except Exception as exc:
            print(
                f"[asr-sidecar] JMdict unavailable ({exc}); using built-in fallback",
                flush=True,
            )
        finally:
            with self._lock:
                self._loading = False

    def _find_match_at(
        self,
        text: str,
        idx: int,
        entries: dict[str, list[JapaneseEntry]],
    ) -> tuple[int, JapaneseEntry, str | None] | None:
        n = len(text)
        max_len = 0
        while max_len < _MAX_WORD_LEN and idx + max_len < n and _is_ja_char(text[idx + max_len]):
            max_len += 1
        if max_len == 0:
            return None

        for length in range(max_len, 0, -1):
            surface = text[idx : idx + length]
            direct = entries.get(surface)
            if direct:
                return length, direct[0], None
            if length >= 2:
                for lemma in deinflect_japanese(surface):
                    bucket = entries.get(lemma)
                    if bucket:
                        return length, bucket[0], lemma
        return None

    def _make_matched_segment(
        self,
        surface: str,
        start_idx: int,
        end_idx: int,
        entry: JapaneseEntry,
        lemma: str | None,
    ) -> DictSegment:
        has_kanji = contains_kanji(surface)
        if lemma is None and has_kanji and _is_kana_only(entry.reading):
            reading = entry.reading
            _, romaji = self._reading_and_romaji(entry.reading)
        else:
            hira, romaji = self._reading_and_romaji(surface)
            reading = hira if has_kanji else ""

        jlpt = entry.jlpt if entry.jlpt is not None else _JLPT_LEVELS.get(lemma or surface)
        level_label = f"JLPT N{jlpt}" if jlpt is not None else None
        return DictSegment(
            text=surface,
            simplified=surface,
            traditional=surface,
            pinyin=reading,
            definitions=list(entry.definitions[:4]),
            hsk_level=None,
            start_idx=start_idx,
            end_idx=end_idx,
            reading=reading,
            romanization=romaji,
            lemma=lemma,
            level_label=level_label,
        )

    def _emit_unmatched_run(self, run: str, base_idx: int, segments: list[DictSegment]) -> None:
        items = self._kakasi_convert(run)
        if items and "".join(item.get("orig", "") for item in items) == run:
            cursor = base_idx
            for item in items:
                orig = item.get("orig", "")
                if not orig:
                    continue
                end = cursor + len(orig)
                has_kanji = contains_kanji(orig)
                reading = item.get("hira", "") if has_kanji else ""
                romaji = item.get("hepburn", "")
                segments.append(
                    DictSegment(
                        text=orig,
                        simplified=orig,
                        traditional=orig,
                        pinyin=reading,
                        definitions=[],
                        hsk_level=None,
                        start_idx=cursor,
                        end_idx=end,
                        reading=reading,
                        romanization=romaji,
                        lemma=None,
                        level_label=None,
                    )
                )
                cursor = end
            return

        hira, romaji = self._reading_and_romaji(run)
        reading = hira if contains_kanji(run) else ""
        segments.append(
            DictSegment(
                text=run,
                simplified=run,
                traditional=run,
                pinyin=reading,
                definitions=[],
                hsk_level=None,
                start_idx=base_idx,
                end_idx=base_idx + len(run),
                reading=reading,
                romanization=romaji,
                lemma=None,
                level_label=None,
            )
        )

    def _append_non_ja_span(
        self,
        text: str,
        start: int,
        end: int,
        segments: list[DictSegment],
    ) -> None:
        idx = start
        while idx < end:
            ch = text[idx]
            if ch.isascii() and ch.isalnum():
                tok_end = idx + 1
                while tok_end < end and text[tok_end].isascii() and text[tok_end].isalnum():
                    tok_end += 1
                token = text[idx:tok_end]
                segments.append(
                    DictSegment(
                        text=token,
                        simplified=token,
                        traditional=token,
                        pinyin="",
                        definitions=[],
                        hsk_level=None,
                        start_idx=idx,
                        end_idx=tok_end,
                        reading="",
                        romanization="",
                        lemma=None,
                        level_label=None,
                    )
                )
                idx = tok_end
            else:
                segments.append(
                    DictSegment(
                        text=ch,
                        simplified=ch,
                        traditional=ch,
                        pinyin="",
                        definitions=[],
                        hsk_level=None,
                        start_idx=idx,
                        end_idx=idx + 1,
                        reading="",
                        romanization="",
                        lemma=None,
                        level_label=None,
                    )
                )
                idx += 1

    def _token_hira_reading(self, tok: _FugashiToken) -> str:
        raw_kana = tok.kana or tok.pron
        if raw_kana:
            return kata_to_hira(raw_kana)
        if contains_kanji(tok.surface):
            hira, _ = self._reading_and_romaji(tok.surface)
            return hira
        return kata_to_hira(tok.surface)

    def _segment_with_fugashi(
        self,
        text: str,
        entries: dict[str, list[JapaneseEntry]],
        tagger: Any,
    ) -> list[DictSegment] | None:
        with self._tagger_lock:
            raw_nodes: Any = tagger(text)

        tokens: list[_FugashiToken] = []
        cursor = 0
        for node in raw_nodes:
            surf = str(getattr(node, "surface", ""))
            if not surf:
                continue
            pos = text.find(surf, cursor)
            if pos == -1:
                return None
            feature: Any = getattr(node, "feature", None)
            pos1 = _clean_unidic_field(getattr(feature, "pos1", ""))
            pos2 = _clean_unidic_field(getattr(feature, "pos2", ""))
            orth_base = _clean_unidic_field(getattr(feature, "orthBase", ""))
            lemma_raw = _clean_unidic_field(getattr(feature, "lemma", ""))
            lemma_base = _strip_unidic_lemma_suffix(lemma_raw)
            kana = _clean_unidic_field(getattr(feature, "kana", ""))
            pron = _clean_unidic_field(getattr(feature, "pron", ""))
            lform = _clean_unidic_field(getattr(feature, "lForm", ""))
            tokens.append(
                _FugashiToken(
                    surface=surf,
                    start_idx=pos,
                    end_idx=pos + len(surf),
                    pos1=pos1,
                    pos2=pos2,
                    orth_base=orth_base,
                    lemma_base=lemma_base,
                    kana=kana,
                    pron=pron,
                    lform=lform,
                )
            )
            cursor = pos + len(surf)

        groups = _group_fugashi_tokens(tokens)
        segments: list[DictSegment] = []
        emit_cursor = 0

        for group in groups:
            start_idx = group[0].start_idx
            end_idx = group[-1].end_idx
            if start_idx > emit_cursor:
                self._append_non_ja_span(text, emit_cursor, start_idx, segments)

            surface = text[start_idx:end_idx]
            emit_cursor = end_idx

            if not any(_is_ja_char(ch) for ch in surface):
                self._append_non_ja_span(text, start_idx, end_idx, segments)
                continue

            head = group[0]
            hira_reading = "".join(self._token_hira_reading(tok) for tok in group)
            lemma_reading = kata_to_hira(head.lform) if head.lform else hira_reading
            has_kanji = contains_kanji(surface)
            reading = hira_reading if has_kanji else ""
            romaji = self._hepburn_from_kana(hira_reading)

            entry: JapaneseEntry | None = None
            lemma: str | None = None

            if len(group) == 1:
                direct_bucket = entries.get(surface)
                if direct_bucket:
                    entry = _select_entry(
                        direct_bucket,
                        preferred_reading=hira_reading,
                        pos1=head.pos1,
                    )
                    lemma = None
                else:
                    for cand in (head.orth_base, head.lemma_base):
                        if cand and cand != surface:
                            found_bucket = entries.get(cand)
                            if found_bucket:
                                entry = _select_entry(
                                    found_bucket,
                                    preferred_reading=lemma_reading,
                                    pos1=head.pos1,
                                )
                                lemma = cand
                                break
                    if entry is None and head.orth_base and head.orth_base != surface:
                        lemma = head.orth_base
            else:
                for cand in (head.orth_base, head.lemma_base, surface):
                    if not cand:
                        continue
                    found_bucket = entries.get(cand)
                    if found_bucket:
                        pref = hira_reading if cand == surface else lemma_reading
                        entry = _select_entry(
                            found_bucket,
                            preferred_reading=pref,
                            pos1=head.pos1,
                        )
                        lemma = cand if cand != surface else None
                        break
                if entry is None:
                    fallback_lemma = head.orth_base or head.lemma_base
                    if fallback_lemma and fallback_lemma != surface:
                        lemma = fallback_lemma

            defs = list(entry.definitions[:4]) if entry is not None else []
            jlpt = (
                entry.jlpt
                if entry is not None and entry.jlpt is not None
                else _JLPT_LEVELS.get(lemma or surface)
            )
            level_label = f"JLPT N{jlpt}" if jlpt is not None else None
            segments.append(
                DictSegment(
                    text=surface,
                    simplified=surface,
                    traditional=surface,
                    pinyin=reading,
                    definitions=defs,
                    hsk_level=None,
                    start_idx=start_idx,
                    end_idx=end_idx,
                    reading=reading,
                    romanization=romaji,
                    lemma=lemma,
                    level_label=level_label,
                )
            )

        if emit_cursor < len(text):
            self._append_non_ja_span(text, emit_cursor, len(text), segments)

        return segments

    def _segment_with_maxmatch(
        self,
        text: str,
        entries: dict[str, list[JapaneseEntry]],
    ) -> list[DictSegment]:
        segments: list[DictSegment] = []
        n = len(text)
        idx = 0

        while idx < n:
            ch = text[idx]
            if not _is_ja_char(ch):
                if ch.isascii() and ch.isalnum():
                    end = idx + 1
                    while end < n and text[end].isascii() and text[end].isalnum():
                        end += 1
                    self._append_non_ja_span(text, idx, end, segments)
                    idx = end
                else:
                    self._append_non_ja_span(text, idx, idx + 1, segments)
                    idx += 1
                continue

            match = self._find_match_at(text, idx, entries)
            if match is not None:
                length, entry, lemma = match
                surface = text[idx : idx + length]
                segments.append(
                    self._make_matched_segment(surface, idx, idx + length, entry, lemma)
                )
                idx += length
                continue

            run_start = idx
            idx += 1
            while idx < n and _is_ja_char(text[idx]):
                if self._find_match_at(text, idx, entries) is not None:
                    break
                idx += 1
            self._emit_unmatched_run(text[run_start:idx], run_start, segments)

        return segments

    def segment_and_lookup(self, text: str) -> list[DictSegment]:
        if not text:
            return []

        with self._lock:
            entries = self._entries

        tagger = self._ensure_tagger()
        if tagger is not None:
            fugashi_segments = self._segment_with_fugashi(text, entries, tagger)
            if fugashi_segments is not None:
                return fugashi_segments

        return self._segment_with_maxmatch(text, entries)
