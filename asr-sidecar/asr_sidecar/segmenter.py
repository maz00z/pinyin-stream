from __future__ import annotations

from dataclasses import dataclass

from .protocol import TimedCue, TimedTokenSpan, clean_sensevoice_text, contains_hanzi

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

    @property
    def start_rel(self) -> float:
        return self.tokens[0].rel_sec if self.tokens else 0.0

    @property
    def end_rel(self) -> float:
        return self.tokens[-1].rel_sec if self.tokens else 0.0


def _count_hanzi(text: str) -> int:
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def _normalize_timed_tokens(
    raw_tokens: list[str],
    raw_timestamps: list[float],
) -> list[TimedToken]:
    if not raw_tokens or len(raw_tokens) != len(raw_timestamps):
        return []

    normalized: list[TimedToken] = []
    for raw_tok, ts in zip(raw_tokens, raw_timestamps, strict=True):
        cleaned = clean_sensevoice_text(raw_tok.replace("▁", " "))
        if not cleaned:
            continue
        rel = max(0.0, float(ts))
        if len(cleaned) == 1:
            normalized.append(TimedToken(text=cleaned, rel_sec=rel))
        else:
            for ch in cleaned:
                if not ch.isspace():
                    normalized.append(TimedToken(text=ch, rel_sec=rel))
    return normalized


def _synthetic_timed_tokens(text: str, duration_sec: float) -> list[TimedToken]:
    cleaned = clean_sensevoice_text(text)
    chars = [ch for ch in cleaned if not ch.isspace()]
    if not chars:
        return []
    span = max(0.2, duration_sec)
    step = span / max(1, len(chars))
    return [TimedToken(text=ch, rel_sec=round(i * step, 3)) for i, ch in enumerate(chars)]


def _split_into_initial_clauses(tokens: list[TimedToken]) -> list[_Clause]:
    clauses: list[_Clause] = []
    buf: list[TimedToken] = []

    for tok in tokens:
        buf.append(tok)
        if tok.text in HARD_BREAK_CHARS:
            clauses.append(_Clause(tokens=buf, hard_end=True))
            buf = []
        elif tok.text in SOFT_BREAK_CHARS:
            clauses.append(_Clause(tokens=buf, hard_end=False))
            buf = []

    if buf:
        clauses.append(_Clause(tokens=buf, hard_end=True))
    return clauses


def _merge_small_clauses(clauses: list[_Clause]) -> list[_Clause]:
    if len(clauses) <= 1:
        return clauses

    merged: list[_Clause] = []
    i = 0
    while i < len(clauses):
        cur = clauses[i]
        if (
            cur.hanzi_count < TARGET_MIN_HANZI
            and not cur.hard_end
            and i + 1 < len(clauses)
            and cur.hanzi_count + clauses[i + 1].hanzi_count <= HARD_MAX_HANZI
        ):
            nxt = clauses[i + 1]
            clauses[i + 1] = _Clause(tokens=[*cur.tokens, *nxt.tokens], hard_end=nxt.hard_end)
            i += 1
            continue

        if merged:
            prev = merged[-1]
            combined_hanzi = prev.hanzi_count + cur.hanzi_count
            combined_span = max(0.0, cur.end_rel - prev.start_rel)

            if (
                cur.hanzi_count < TARGET_MIN_HANZI
                and combined_hanzi <= HARD_MAX_HANZI
                and combined_span <= 3.5
            ):
                merged[-1] = _Clause(tokens=[*prev.tokens, *cur.tokens], hard_end=cur.hard_end)
                i += 1
                continue

            if (
                not prev.hard_end
                and combined_hanzi <= MERGE_MAX_HANZI
                and combined_span <= MERGE_MAX_DURATION_SEC
            ):
                merged[-1] = _Clause(tokens=[*prev.tokens, *cur.tokens], hard_end=cur.hard_end)
                i += 1
                continue

        merged.append(cur)
        i += 1

    return merged


def _find_best_split_index(tokens: list[TimedToken]) -> int:
    n = len(tokens)
    mid = n // 2
    lo = max(4, n // 3)
    hi = min(n - 4, (2 * n) // 3)
    if lo >= hi:
        return mid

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


def _split_overlong_clause(clause: _Clause) -> list[_Clause]:
    if clause.hanzi_count <= HARD_MAX_HANZI or len(clause.tokens) <= 8:
        return [clause]

    split_idx = _find_best_split_index(clause.tokens)
    left = _Clause(tokens=clause.tokens[:split_idx], hard_end=False)
    right = _Clause(tokens=clause.tokens[split_idx:], hard_end=clause.hard_end)
    return [*_split_overlong_clause(left), *_split_overlong_clause(right)]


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
) -> list[TimedCue]:
    seg_duration = max(0.2, seg_end_sec - seg_start_sec)
    tokens = _normalize_timed_tokens(raw_tokens, raw_timestamps)
    if not tokens or _count_hanzi("".join(t.text for t in tokens)) == 0:
        tokens = _synthetic_timed_tokens(fallback_text, seg_duration)
    if not tokens:
        return []

    clauses = _split_into_initial_clauses(tokens)
    clauses = _merge_small_clauses(clauses)

    final_clauses: list[_Clause] = []
    for clause in clauses:
        final_clauses.extend(_split_overlong_clause(clause))

    valid_clauses = [c for c in final_clauses if c.text and contains_hanzi(c.text)]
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
