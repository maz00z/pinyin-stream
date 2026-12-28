from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .protocol import TimedCue, TimedTokenSpan

_ENTRY_SPLIT_PATTERN = re.compile(r"[\r\n,，;；]+")
_ARROW_TOKENS = ("=>", "->", "→")


@dataclass(frozen=True)
class GlossaryRules:
    replacements: tuple[tuple[str, str], ...] = ()
    terms: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.replacements and not self.terms


def parse_glossary(raw: str) -> GlossaryRules:
    if not raw or not raw.strip():
        return GlossaryRules()

    replacement_map: dict[str, str] = {}
    terms_seen: set[str] = set()
    terms_ordered: list[str] = []

    def add_term(term: str) -> None:
        cleaned = term.strip()
        if cleaned and cleaned not in terms_seen:
            terms_seen.add(cleaned)
            terms_ordered.append(cleaned)

    for entry in _ENTRY_SPLIT_PATTERN.split(raw):
        item = entry.strip()
        if not item:
            continue

        matched_arrow: str | None = None
        for arrow in _ARROW_TOKENS:
            if arrow in item:
                matched_arrow = arrow
                break

        if matched_arrow is not None:
            left, right = item.split(matched_arrow, 1)
            src = left.strip()
            dst = right.strip()
            if src and dst:
                replacement_map[src] = dst
                add_term(dst)
        else:
            add_term(item)

    sorted_replacements = tuple(
        sorted(replacement_map.items(), key=lambda pair: (-len(pair[0]), pair[0]))
    )
    return GlossaryRules(replacements=sorted_replacements, terms=tuple(terms_ordered))


def apply_glossary(text: str, rules: GlossaryRules) -> str:
    if not text or not rules.replacements:
        return text
    updated = text
    for src, dst in rules.replacements:
        if src in updated:
            updated = updated.replace(src, dst)
    return updated


def apply_glossary_to_cue(cue: TimedCue, rules: GlossaryRules) -> TimedCue:
    if not rules.replacements:
        return cue
    updated_text = apply_glossary(cue.text, rules)
    if updated_text == cue.text:
        return cue

    if not cue.tokens:
        return cue.model_copy(update={"text": updated_text})

    chars = [ch for ch in updated_text if not ch.isspace()]
    if not chars:
        return cue.model_copy(update={"text": updated_text, "tokens": []})

    if len(chars) == len(cue.tokens):
        updated_tokens = [
            TimedTokenSpan(text=ch, start_sec=span.start_sec, end_sec=span.end_sec)
            for ch, span in zip(chars, cue.tokens, strict=True)
        ]
        return cue.model_copy(update={"text": updated_text, "tokens": updated_tokens})

    duration = max(0.0, cue.end_sec - cue.start_sec)
    step = duration / len(chars)
    rebuilt: list[TimedTokenSpan] = []
    prev_end = cue.start_sec
    for idx, ch in enumerate(chars):
        raw_start = round(cue.start_sec + idx * step, 3)
        start_s = max(cue.start_sec, prev_end, min(cue.end_sec, raw_start))
        end_s = (
            cue.end_sec
            if idx == len(chars) - 1
            else max(start_s, min(cue.end_sec, round(cue.start_sec + (idx + 1) * step, 3)))
        )
        rebuilt.append(TimedTokenSpan(text=ch, start_sec=start_s, end_sec=end_s))
        prev_end = end_s

    return cue.model_copy(update={"text": updated_text, "tokens": rebuilt})


def build_whisper_prompt(terms: Sequence[str], max_terms: int = 40) -> str:
    unique: list[str] = []
    seen: set[str] = set()
    for term in terms:
        cleaned = term.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            unique.append(cleaned)
            if len(unique) >= max_terms:
                break
    if not unique:
        return ""
    joined = "、".join(unique)
    return f"简体中文电视剧对话，人名和专有名词：{joined}。"
