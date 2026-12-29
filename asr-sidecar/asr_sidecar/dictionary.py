from __future__ import annotations

import gzip
import re
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .protocol import DictSegment

CEDICT_GZ_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
_CEDICT_LINE_RE = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]+)\]\s+/(.+)/\s*$")
_SYLLABLE_RE = re.compile(r"^([a-zA-ZüÜ:]+)([1-5])$")
_MAX_WORD_LEN = 8

_TONE_MARKS: dict[str, tuple[str, str, str, str]] = {
    "a": ("ā", "á", "ǎ", "à"),
    "e": ("ē", "é", "ě", "è"),
    "i": ("ī", "í", "ǐ", "ì"),
    "o": ("ō", "ó", "ǒ", "ò"),
    "u": ("ū", "ú", "ǔ", "ù"),
    "ü": ("ǖ", "ǘ", "ǚ", "ǜ"),
    "A": ("Ā", "Á", "Ǎ", "À"),
    "E": ("Ē", "É", "Ě", "È"),
    "I": ("Ī", "Í", "Ǐ", "Ì"),
    "O": ("Ō", "Ó", "Ǒ", "Ò"),
    "U": ("Ū", "Ú", "Ǔ", "Ù"),
    "Ü": ("Ǖ", "Ǘ", "Ǚ", "Ǜ"),
}

_HSK_LEVELS: dict[str, int] = {
    "我": 1,
    "你": 1,
    "他": 1,
    "她": 1,
    "我们": 1,
    "你好": 1,
    "谢谢": 1,
    "对不起": 1,
    "没关系": 1,
    "是": 1,
    "不": 1,
    "很": 1,
    "好": 1,
    "的": 1,
    "了": 1,
    "吗": 1,
    "呢": 1,
    "吧": 1,
    "什么": 1,
    "怎么": 1,
    "朋友": 1,
    "喜欢": 1,
    "今天": 1,
    "明天": 1,
    "现在": 1,
    "同学": 1,
    "老师": 1,
    "没有": 1,
    "知道": 2,
    "觉得": 2,
    "因为": 2,
    "所以": 2,
    "但是": 2,
    "可以": 2,
    "一起": 2,
    "时间": 2,
    "已经": 2,
    "可能": 2,
    "准备": 2,
    "开始": 2,
    "希望": 2,
    "帮助": 2,
    "咖啡": 2,
    "放心": 3,
    "其实": 3,
    "如果": 3,
    "应该": 3,
    "了解": 3,
    "一般": 3,
    "总是": 3,
    "决定": 3,
    "相信": 3,
    "担心": 3,
    "迟到": 3,
    "叔叔": 3,
    "主动": 4,
    "开心": 4,
    "故意": 4,
    "原来": 4,
    "虽然": 4,
    "可是": 4,
    "不过": 4,
    "而且": 4,
    "运动会": 4,
    "健谈": 6,
}


@dataclass(frozen=True)
class CedictEntry:
    traditional: str
    simplified: str
    pinyin: str
    definitions: tuple[str, ...]


_FALLBACK_CEDICT_LINES: tuple[str, ...] = (
    "你好 你好 [ni3 hao3] /hello/hi/",
    "我們 我们 [wo3 men5] /we/us/ourselves/",
    "因為 因为 [yin1 wei4] /because/owing to/on account of/",
    "所以 所以 [suo3 yi3] /therefore/as a result/so/",
    "但是 但是 [dan4 shi4] /but/however/",
    "其實 其实 [qi2 shi2] /actually/in fact/really/",
    "如果 如果 [ru2 guo3] /if/in case/in the event that/",
    "應該 应该 [ying1 gai1] /ought to/should/must/",
    "喜歡 喜欢 [xi3 huan5] /to like/to be fond of/",
    "朋友 朋友 [peng2 you5] /friend/",
    "謝謝 谢谢 [xie4 xie5] /to thank/thanks/",
    "對不起 对不起 [dui4 bu5 qi3] /I'm sorry/excuse me/",
    "沒關係 没关系 [mei2 guan1 xi5] /it doesn't matter/",
    "什麼 什么 [shen2 me5] /what?/who?/something/",
    "怎麼 怎么 [zen3 me5] /how?/what?/why?/",
    "知道 知道 [zhi1 dao5] /to know/to become aware of/",
    "覺得 觉得 [jue2 de5] /to think/to feel/",
    "放心 放心 [fang4 xin1] /to feel relieved/to rest assured/",
    "今天 今天 [jin1 tian1] /today/at the present/",
    "時間 时间 [shi2 jian1] /time/period/",
    "咖啡 咖啡 [ka1 fei1] /coffee/",
    "手沖 手冲 [shou3 chong1] /pour-over (coffee)/hand-brewed/",
    "便宜 便宜 [pian2 yi5] /cheap/inexpensive/small advantages/to let sb off lightly/",
    "健談 健谈 [jian4 tan2] /talkative/conversational/loquacious/",
    "主動 主动 [zhu3 dong4] /to take the initiative/active/voluntary/",
    "了解 了解 [liao3 jie3] /to understand/to realize/to find out/",
    "一般 一般 [yi1 ban1] /same/ordinary/generally/typically/",
    "遇到 遇到 [yu4 dao4] /to meet/to run into/to come across/",
    "叔叔 叔叔 [shu1 shu5] /father's younger brother/uncle/",
    "同學 同学 [tong2 xue2] /classmate/fellow student/",
    "遲到 迟到 [chi2 dao4] /to arrive late/",
    "故意 故意 [gu4 yi4] /deliberately/on purpose/",
    "運動會 运动会 [yun4 dong4 hui4] /sports meet/athletic meeting/",
    "開心 开心 [kai1 xin1] /to feel happy/to rejoice/",
    "一起 一起 [yi1 qi3] /together/in the same place/",
    "已經 已经 [yi3 jing1] /already/",
    "可以 可以 [ke3 yi3] /can/may/possible/able to/",
    "真的 真的 [zhen1 de5] /really/truly/",
    "不是 不是 [bu4 shi4] /no/is not/not/",
    "都會 都会 [dou1 hui4] /all will/always will/",
    "很 很 [hen3] /very/quite/",
    "我 我 [wo3] /I/me/my/",
    "你 你 [ni3] /you/",
    "他 他 [ta1] /he/him/",
    "她 她 [ta1] /she/her/",
    "的 的 [de5] /possessive or descriptive particle/",
    "了 了 [le5] /completed action marker/",
    "吧 吧 [ba5] /modal particle indicating suggestion/",
    "嗎 吗 [ma5] /question particle/",
    "啊 啊 [a5] /modal particle showing affirmation or surprise/",
    "顧 顾 [Gu4] /surname Gu/to look after/",
)


def _mark_single_syllable(token: str) -> str:
    normalized = (
        token.replace("u:", "ü")
        .replace("U:", "Ü")
        .replace("v", "ü")
        .replace("V", "Ü")
    )
    match = _SYLLABLE_RE.match(normalized)
    if match is None:
        return token

    letters, tone_str = match.group(1), match.group(2)
    tone = int(tone_str)
    if tone == 5:
        return letters

    lower = letters.lower()
    target_idx = -1

    for preferred in ("a", "e"):
        pos = lower.find(preferred)
        if pos != -1:
            target_idx = pos
            break

    if target_idx == -1:
        ou_pos = lower.find("ou")
        if ou_pos != -1:
            target_idx = ou_pos

    if target_idx == -1:
        for idx in range(len(lower) - 1, -1, -1):
            if lower[idx] in _TONE_MARKS:
                target_idx = idx
                break

    if target_idx == -1:
        return letters

    vowel = letters[target_idx]
    marked = _TONE_MARKS[vowel][tone - 1]
    return f"{letters[:target_idx]}{marked}{letters[target_idx + 1 :]}"


def numbered_pinyin_to_marked(raw_pinyin: str) -> str:
    if not raw_pinyin:
        return ""
    return " ".join(_mark_single_syllable(part) for part in raw_pinyin.split())


def _clean_definitions(raw_defs: str, max_defs: int = 4) -> tuple[str, ...]:
    parts = [item.strip() for item in raw_defs.split("/") if item.strip()]
    primary: list[str] = []
    secondary: list[str] = []
    for item in parts:
        if item.startswith(("CL:", "variant of ", "old variant")):
            secondary.append(item)
        else:
            primary.append(item)
    ordered = primary + secondary
    return tuple(ordered[:max_defs])


_PREFERRED_SPOKEN_PINYIN: dict[str, tuple[str, ...]] = {
    "便宜": ("pián yi", "pián yí"),
}


def parse_cedict_lines(lines: list[str] | tuple[str, ...]) -> dict[str, CedictEntry]:
    entries: dict[str, CedictEntry] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _CEDICT_LINE_RE.match(line)
        if match is None:
            continue
        traditional, simplified, raw_pinyin, raw_defs = match.groups()
        defs = _clean_definitions(raw_defs)
        if not defs:
            continue
        marked_pinyin = numbered_pinyin_to_marked(raw_pinyin)
        candidate = CedictEntry(
            traditional=traditional,
            simplified=simplified,
            pinyin=marked_pinyin,
            definitions=defs,
        )
        existing = entries.get(simplified)
        if existing is None:
            entries[simplified] = candidate
        else:
            preferred = _PREFERRED_SPOKEN_PINYIN.get(simplified)
            if preferred is not None:
                existing_preferred = existing.pinyin in preferred
                candidate_preferred = candidate.pinyin in preferred
                if candidate_preferred and not existing_preferred:
                    entries[simplified] = candidate
                continue
            existing_is_proper = bool(existing.pinyin) and existing.pinyin[0].isupper()
            candidate_is_proper = bool(candidate.pinyin) and candidate.pinyin[0].isupper()
            existing_is_variant = existing.definitions[0].startswith(("variant of ", "surname "))
            candidate_is_variant = candidate.definitions[0].startswith(("variant of ", "surname "))
            if (existing_is_proper and not candidate_is_proper) or (
                existing_is_variant and not candidate_is_variant
            ):
                entries[simplified] = candidate
    return entries


def fallback_cedict_keys() -> frozenset[str]:
    return frozenset(parse_cedict_lines(_FALLBACK_CEDICT_LINES).keys())


def _is_hanzi(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


class CedictDictionary:
    def __init__(
        self,
        cedict_path: Path,
        auto_download: bool = True,
        disable_fallback: bool = False,
    ) -> None:
        self._cedict_path = cedict_path
        self._auto_download = auto_download
        self._disable_fallback = disable_fallback
        self._lock = threading.RLock()
        self._entries: dict[str, CedictEntry] = (
            {} if disable_fallback else parse_cedict_lines(_FALLBACK_CEDICT_LINES)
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

    @property
    def backend_name(self) -> str:
        return "cedict-maxmatch"

    def load_from_lines(self, lines: list[str] | tuple[str, ...], mark_ready: bool = True) -> int:
        parsed = parse_cedict_lines(lines)
        merged = dict(parsed)
        if not self._disable_fallback:
            for key, entry in parse_cedict_lines(_FALLBACK_CEDICT_LINES).items():
                merged.setdefault(key, entry)
        with self._lock:
            self._entries = merged
            if mark_ready:
                self._ready = True
            return len(self._entries)

    def load_from_file(self, path: Path | None = None) -> int:
        target = path or self._cedict_path
        content = target.read_text(encoding="utf-8", errors="replace").splitlines()
        return self.load_from_lines(content, mark_ready=True)

    def start_background_load(self) -> None:
        with self._lock:
            if self._ready or self._loading:
                return
            self._loading = True
        self._thread = threading.Thread(
            target=self._background_worker,
            name="cedict-loader",
            daemon=True,
        )
        self._thread.start()

    def _download_and_decompress(self) -> None:
        self._cedict_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._cedict_path.with_suffix(self._cedict_path.suffix + ".part")
        print("[asr-sidecar] Downloading CC-CEDICT dictionary ...", flush=True)
        req = urllib.request.Request(
            CEDICT_GZ_URL,
            headers={"User-Agent": "pinyin-stream-sidecar/2.0"},
        )
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    compressed = resp.read()
                raw_bytes = gzip.decompress(compressed)
                tmp_path.write_bytes(raw_bytes)
                tmp_path.replace(self._cedict_path)
                return
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(1.5)
        if last_err is not None:
            raise last_err

    def _background_worker(self) -> None:
        try:
            if not self._cedict_path.exists():
                if not self._auto_download:
                    return
                self._download_and_decompress()
            count = self.load_from_file(self._cedict_path)
            print(f"[asr-sidecar] CC-CEDICT ready ({count} entries)", flush=True)
        except Exception as exc:
            print(
                f"[asr-sidecar] CC-CEDICT unavailable ({exc}); using built-in fallback",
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
        n = len(text)
        idx = 0

        while idx < n:
            ch = text[idx]
            if not _is_hanzi(ch):
                if ch.isascii() and ch.isalnum():
                    end = idx + 1
                    while end < n and text[end].isascii() and text[end].isalnum():
                        end += 1
                    token = text[idx:end]
                    segments.append(
                        DictSegment(
                            text=token,
                            simplified=token,
                            traditional=token,
                            pinyin="",
                            definitions=[],
                            hsk_level=None,
                            start_idx=idx,
                            end_idx=end,
                            reading="",
                            romanization="",
                            lemma=None,
                            level_label=None,
                        )
                    )
                    idx = end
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
                continue

            matched: CedictEntry | None = None
            matched_len = 0
            max_span = min(_MAX_WORD_LEN, n - idx)
            for length in range(max_span, 0, -1):
                candidate = text[idx : idx + length]
                entry = entries.get(candidate)
                if entry is not None:
                    matched = entry
                    matched_len = length
                    break

            if matched is not None:
                hsk = _HSK_LEVELS.get(matched.simplified)
                segments.append(
                    DictSegment(
                        text=matched.simplified,
                        simplified=matched.simplified,
                        traditional=matched.traditional,
                        pinyin=matched.pinyin,
                        definitions=list(matched.definitions[:4]),
                        hsk_level=hsk,
                        start_idx=idx,
                        end_idx=idx + matched_len,
                        reading=matched.pinyin,
                        romanization=matched.pinyin,
                        lemma=None,
                        level_label=f"HSK {hsk}" if hsk is not None else None,
                    )
                )
                idx += matched_len
            else:
                hsk = _HSK_LEVELS.get(ch)
                segments.append(
                    DictSegment(
                        text=ch,
                        simplified=ch,
                        traditional=ch,
                        pinyin="",
                        definitions=[],
                        hsk_level=hsk,
                        start_idx=idx,
                        end_idx=idx + 1,
                        reading="",
                        romanization="",
                        lemma=None,
                        level_label=f"HSK {hsk}" if hsk is not None else None,
                    )
                )
                idx += 1

        return segments
