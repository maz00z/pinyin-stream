from __future__ import annotations

from dataclasses import dataclass

from .languages import (
    LanguageCode,
    contains_target_script,
    count_script_chars,
    get_language_pack,
)
from .protocol import TimedCue, TimedTokenSpan, clean_sensevoice_text

HARD_BREAK_CHARS = frozenset("。？！?!…")
SOFT_BREAK_CHARS = frozenset("，；、,;")
PHRASE_PIVOTS = (
    "但是",
    "因为",
    "所以",
    "如果",
    "然后",
    "就是",
    "其实",
    "而且",
    "不过",
    "虽然",
    "可是",
    "还是",
    "或者",
    "应该",
    "觉得",
    "知道",
)

TARGET_MIN_HANZI = 4
MERGE_MAX_HANZI = 11
HARD_MAX_HANZI = 14
MERGE_MAX_DURATION_SEC = 2.8
MIN_CUE_DURATION_SEC = 0.75


@dataclass(frozen=True)
class TimedToken:
    text: str
    rel_sec: float


@dataclass
class _Clause:
    tokens: list[TimedToken]
    hard_end: bool

    @property
    def text(self) -> str:
        return "".join(t.text for t in self.tokens).strip()

    @property
    def hanzi_count(self) -> int:
        return sum(1 for ch in self.text if "\u4e00" <= ch <= "\u9fff")

    def script_count(self, language: LanguageCode) -> int:
        return count_script_chars(self.text, language)

    @property
    def start_rel(self) -> float:
        return self.tokens[0].rel_sec if self.tokens else 0.0

    @property
    def end_rel(self) -> float:
        return self.tokens[-1].rel_sec if self.tokens else 0.0


def _uses_word_spaces(language: LanguageCode) -> bool:
    return language in ("ko", "auto")


def _normalize_timed_tokens(
    raw_tokens: list[str],
    raw_timestamps: list[float],
    language: LanguageCode = "zh",
) -> list[TimedToken]:
    if not raw_tokens or len(raw_tokens) != len(raw_timestamps):
        return []

    preserve_spaces = _uses_word_spaces(language)
    normalized: list[TimedToken] = []
    for raw_tok, ts in zip(raw_tokens, raw_timestamps, strict=True):
        rel = max(0.0, float(ts))
        had_leading_space = preserve_spaces and (
            raw_tok.startswith("▁") or raw_tok.startswith(" ")
        )
        cleaned = clean_sensevoice_text(raw_tok.replace("▁", " "))
        if not cleaned:
            if (
                preserve_spaces
                and raw_tok.strip() == ""
                and raw_tok != ""
                and normalized
                and normalized[-1].text != " "
            ):
                normalized.append(TimedToken(text=" ", rel_sec=rel))
            continue
        if had_leading_space and normalized and normalized[-1].text != " ":
            normalized.append(TimedToken(text=" ", rel_sec=rel))
        if len(cleaned) == 1:
            normalized.append(TimedToken(text=cleaned, rel_sec=rel))
        else:
            for ch in cleaned:
                if ch.isspace():
                    if preserve_spaces and normalized and normalized[-1].text != " ":
                        normalized.append(TimedToken(text=" ", rel_sec=rel))
                else:
                    normalized.append(TimedToken(text=ch, rel_sec=rel))
    while normalized and normalized[-1].text == " ":
        normalized.pop()
    return normalized


def _synthetic_timed_tokens(
    text: str,
    duration_sec: float,
    language: LanguageCode = "zh",
) -> list[TimedToken]:
    cleaned = clean_sensevoice_text(text)
    preserve_spaces = _uses_word_spaces(language)
    chars = list(cleaned) if preserve_spaces else [ch for ch in cleaned if not ch.isspace()]
    if not chars:
        return []
    span = max(0.2, duration_sec)
    step = span / max(1, len(chars))
    return [TimedToken(text=ch, rel_sec=round(i * step, 3)) for i, ch in enumerate(chars)]


def _trim_clause_tokens(tokens: list[TimedToken]) -> list[TimedToken]:
    start = 0
    end = len(tokens)
    while start < end and tokens[start].text.isspace():
        start += 1
    while end > start and tokens[end - 1].text.isspace():
        end -= 1
    return tokens[start:end]


def _split_into_initial_clauses(
    tokens: list[TimedToken],
    language: LanguageCode = "zh",
) -> list[_Clause]:
    clauses: list[_Clause] = []
    buf: list[TimedToken] = []
    allow_ascii_period = _uses_word_spaces(language)

    for idx, tok in enumerate(tokens):
        buf.append(tok)
        is_ascii_sentence_end = (
            allow_ascii_period
            and tok.text == "."
            and (idx == 0 or not tokens[idx - 1].text.isdigit())
        )
        if tok.text in HARD_BREAK_CHARS or is_ascii_sentence_end:
            trimmed = _trim_clause_tokens(buf)
            if trimmed:
                clauses.append(_Clause(tokens=trimmed, hard_end=True))
            buf = []
        elif tok.text in SOFT_BREAK_CHARS:
            trimmed = _trim_clause_tokens(buf)
            if trimmed:
                clauses.append(_Clause(tokens=trimmed, hard_end=False))
            buf = []

    trimmed = _trim_clause_tokens(buf)
    if trimmed:
        clauses.append(_Clause(tokens=trimmed, hard_end=True))
    return clauses


def _join_clause_tokens(
    left: list[TimedToken],
    right: list[TimedToken],
    language: LanguageCode,
) -> list[TimedToken]:
    if not left:
        return list(right)
    if not right:
        return list(left)
    if (
        _uses_word_spaces(language)
        and not left[-1].text.isspace()
        and not right[0].text.isspace()
    ):
        return [*left, TimedToken(text=" ", rel_sec=right[0].rel_sec), *right]
    return [*left, *right]


def _merge_small_clauses(
    clauses: list[_Clause],
    language: LanguageCode = "zh",
) -> list[_Clause]:
    if len(clauses) <= 1:
        return clauses

    pack = get_language_pack(language)
    min_chars = pack.target_min_chars
    merge_max_chars = pack.target_max_chars
    hard_cap_chars = pack.hard_cap_chars

    merged: list[_Clause] = []
    i = 0
    while i < len(clauses):
        cur = clauses[i]
        cur_count = cur.script_count(language)
        if (
            cur_count < min_chars
            and not cur.hard_end
            and i + 1 < len(clauses)
            and cur_count + clauses[i + 1].script_count(language) <= hard_cap_chars
        ):
            nxt = clauses[i + 1]
            clauses[i + 1] = _Clause(
                tokens=_join_clause_tokens(cur.tokens, nxt.tokens, language),
                hard_end=nxt.hard_end,
            )
            i += 1
            continue

        if merged:
            prev = merged[-1]
            combined_chars = prev.script_count(language) + cur_count
            combined_span = max(0.0, cur.end_rel - prev.start_rel)

            if (
                cur_count < min_chars
                and combined_chars <= hard_cap_chars
                and combined_span <= 3.5
            ):
                merged[-1] = _Clause(
                    tokens=_join_clause_tokens(prev.tokens, cur.tokens, language),
                    hard_end=cur.hard_end,
                )
                i += 1
                continue

            if (
                not prev.hard_end
                and combined_chars <= merge_max_chars
                and combined_span <= MERGE_MAX_DURATION_SEC
            ):
                merged[-1] = _Clause(
                    tokens=_join_clause_tokens(prev.tokens, cur.tokens, language),
                    hard_end=cur.hard_end,
                )
                i += 1
                continue

        merged.append(cur)
        i += 1

    return merged


def _find_best_split_index(
    tokens: list[TimedToken],
    language: LanguageCode = "zh",
) -> int:
    n = len(tokens)
    mid = n // 2
    lo = max(4, n // 3)
    hi = min(n - 4, (2 * n) // 3)
    if lo >= hi:
        return mid

    if language in ("zh", "yue"):
        joined = "".join(t.text for t in tokens)
        best_pivot_idx: int | None = None
        best_pivot_dist = n
        for pivot in PHRASE_PIVOTS:
            start_search = lo
            while start_search < hi:
                idx = joined.find(pivot, start_search, hi)
                if idx == -1:
                    break
                dist = abs(idx - mid)
                if dist < best_pivot_dist:
                    best_pivot_dist = dist
                    best_pivot_idx = idx
                start_search = idx + 1
        if best_pivot_idx is not None:
            return best_pivot_idx

    if _uses_word_spaces(language):
        best_space_idx: int | None = None
        best_space_dist = n
        for idx in range(lo, hi + 1):
            if tokens[idx].text.isspace():
                dist = abs(idx - mid)
                if dist < best_space_dist:
                    best_space_dist = dist
                    best_space_idx = idx
        if best_space_idx is not None:
            return best_space_idx

    best_gap = 0.0
    best_gap_idx: int | None = None
    for idx in range(lo, hi + 1):
        gap = tokens[idx].rel_sec - tokens[idx - 1].rel_sec
        if gap > best_gap:
            best_gap = gap
            best_gap_idx = idx
    if best_gap_idx is not None and best_gap >= 0.14:
        return best_gap_idx

    return mid


def _split_overlong_clause(
    clause: _Clause,
    language: LanguageCode = "zh",
) -> list[_Clause]:
    pack = get_language_pack(language)
    if clause.script_count(language) <= pack.hard_cap_chars or len(clause.tokens) <= 8:
        return [clause]

    split_idx = _find_best_split_index(clause.tokens, language)
    left_tokens = _trim_clause_tokens(clause.tokens[:split_idx])
    right_tokens = _trim_clause_tokens(clause.tokens[split_idx:])
    if not left_tokens or not right_tokens:
        return [clause]
    left = _Clause(tokens=left_tokens, hard_end=False)
    right = _Clause(tokens=right_tokens, hard_end=clause.hard_end)
    return [
        *_split_overlong_clause(left, language),
        *_split_overlong_clause(right, language),
    ]


def _build_token_spans(
    clause_tokens: list[TimedToken],
    seg_start_sec: float,
    cue_start: float,
    cue_end: float,
) -> list[TimedTokenSpan]:
    filtered = [tok for tok in clause_tokens if tok.text and not tok.text.isspace()]
    n = len(filtered)
    if n == 0:
        return []

    starts: list[float] = [
        min(cue_end, max(cue_start, seg_start_sec + tok.rel_sec)) for tok in filtered
    ]
    for i in range(1, n):
        if starts[i] < starts[i - 1]:
            starts[i] = starts[i - 1]

    idx = 0
    while idx < n:
        run_end = idx
        while run_end + 1 < n and starts[run_end + 1] <= starts[idx] + 1e-6:
            run_end += 1
        if run_end > idx:
            upper = starts[run_end + 1] if run_end + 1 < n else cue_end
            if upper > starts[idx]:
                count = run_end - idx + 1
                step = (upper - starts[idx]) / count
                base = starts[idx]
                for offset in range(count):
                    starts[idx + offset] = base + offset * step
        idx = run_end + 1

    spans: list[TimedTokenSpan] = []
    prev_end = cue_start
    for i, tok in enumerate(filtered):
        raw_start = starts[i]
        raw_end = starts[i + 1] if i + 1 < n else cue_end
        tok_start = max(cue_start, prev_end, min(cue_end, round(raw_start, 3)))
        tok_end = cue_end if i == n - 1 else max(tok_start, min(cue_end, round(raw_end, 3)))
        spans.append(TimedTokenSpan(text=tok.text, start_sec=tok_start, end_sec=tok_end))
        prev_end = tok_end

    return spans


def segment_utterance_to_learner_cues(
    raw_tokens: list[str],
    raw_timestamps: list[float],
    fallback_text: str,
    seg_start_sec: float,
    seg_end_sec: float,
    language: LanguageCode = "zh",
) -> list[TimedCue]:
    seg_duration = max(0.2, seg_end_sec - seg_start_sec)
    tokens = _normalize_timed_tokens(raw_tokens, raw_timestamps, language=language)
    if not tokens or count_script_chars("".join(t.text for t in tokens), language) == 0:
        tokens = _synthetic_timed_tokens(fallback_text, seg_duration, language=language)
    if not tokens:
        return []

    clauses = _split_into_initial_clauses(tokens, language=language)
    clauses = _merge_small_clauses(clauses, language=language)

    final_clauses: list[_Clause] = []
    for clause in clauses:
        final_clauses.extend(_split_overlong_clause(clause, language=language))

    valid_clauses = [
        c for c in final_clauses if c.text and contains_target_script(c.text, language)
    ]
    if not valid_clauses:
        return []

    cues: list[TimedCue] = []
    for idx, clause in enumerate(valid_clauses):
        start_sec = max(seg_start_sec, seg_start_sec + clause.start_rel)
        if idx + 1 < len(valid_clauses):
            next_start = max(start_sec + 0.25, seg_start_sec + valid_clauses[idx + 1].start_rel)
            end_sec = min(seg_end_sec, next_start)
        else:
            tail_end = max(clause.end_rel + 0.45, clause.start_rel + MIN_CUE_DURATION_SEC)
            end_sec = min(seg_end_sec, seg_start_sec + tail_end)
            if end_sec <= start_sec + 0.2:
                end_sec = max(seg_end_sec, start_sec + MIN_CUE_DURATION_SEC)

        if cues and start_sec < cues[-1].end_sec:
            start_sec = cues[-1].end_sec
        if end_sec <= start_sec + 0.15:
            end_sec = start_sec + 0.4

        cue_start = round(start_sec, 2)
        cue_end = round(end_sec, 2)
        token_spans = _build_token_spans(clause.tokens, seg_start_sec, cue_start, cue_end)

        cues.append(
            TimedCue(
                start_sec=cue_start,
                end_sec=cue_end,
                text=clause.text,
                tokens=token_spans,
            )
        )

    return cues
