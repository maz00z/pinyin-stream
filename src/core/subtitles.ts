import { pinyin } from "pinyin-pro";
import type { TimedTokenSpan } from "./schemas";

export interface SubtitleCue {
  readonly startSec: number;
  readonly endSec: number;
  readonly text: string;
  readonly tokens?: readonly TimedTokenSpan[];
}

export type MandarinTone = 1 | 2 | 3 | 4 | 5;

export type KaraokeTokenState = "upcoming" | "active" | "spoken";

export interface AnnotatedToken {
  readonly origin: string;
  readonly pinyin: string;
  readonly tone: MandarinTone;
  readonly isZh: boolean;
}

export type TrackLanguageRole = "zh" | "ja" | "ko" | "en" | "other";

const CJK_REGEX = /[\u4e00-\u9fff]/;

export function containsChinese(text: string): boolean {
  return CJK_REGEX.test(text);
}

export function classifyTrackLanguage(label: string, language: string): TrackLanguageRole {
  const combined = `${label} ${language}`.toLowerCase();
  if (
    /\b(zh|zho|chi|cmn|cn|yue)\b/.test(combined) ||
    combined.includes("chinese") ||
    combined.includes("mandarin") ||
    combined.includes("cantonese") ||
    combined.includes("中文") ||
    combined.includes("简体") ||
    combined.includes("繁体") ||
    combined.includes("繁體") ||
    combined.includes("汉语") ||
    combined.includes("粤语") ||
    combined.includes("粵語")
  ) {
    return "zh";
  }
  if (
    /\b(ja|jpn|jp)\b/.test(combined) ||
    combined.includes("japanese") ||
    combined.includes("日本語") ||
    combined.includes("にほんご")
  ) {
    return "ja";
  }
  if (
    /\b(ko|kor|kr)\b/.test(combined) ||
    combined.includes("korean") ||
    combined.includes("한국어") ||
    combined.includes("한글")
  ) {
    return "ko";
  }
  if (/\b(en|eng)\b/.test(combined) || combined.includes("english")) {
    return "en";
  }
  return "other";
}

function normalizeTone(num: number): MandarinTone {
  if (num === 1 || num === 2 || num === 3 || num === 4) {
    return num;
  }
  return 5;
}

export function annotateMandarin(text: string): readonly AnnotatedToken[] {
  if (text.trim().length === 0) {
    return [];
  }
  const tokens = pinyin(text, {
    type: "all",
    toneType: "symbol",
    nonZh: "consecutive"
  });

  return tokens.map((token) => ({
    origin: token.origin,
    pinyin: token.pinyin,
    tone: normalizeTone(token.num),
    isZh: token.isZh
  }));
}

export function formatAnnotatedPinyin(text: string): string {
  const tokens = annotateMandarin(text);
  const parts: string[] = [];
  for (const token of tokens) {
    if (token.isZh && token.pinyin.length > 0) {
      parts.push(token.pinyin);
    }
  }
  return parts.join(" ");
}

export function classifyKaraokeTokenState(
  startSec: number,
  endSec: number,
  currentTimeSec: number,
  offsetSec = 0
): KaraokeTokenState {
  const target = currentTimeSec - offsetSec;
  const effectiveEnd = Math.max(endSec, startSec + 0.08);
  if (target < startSec) {
    return "upcoming";
  }
  if (target <= effectiveEnd) {
    return "active";
  }
  return "spoken";
}

export function alignAnnotatedTokensToTimings(
  annotated: readonly AnnotatedToken[],
  timings: readonly TimedTokenSpan[]
): readonly (TimedTokenSpan | null)[] {
  if (timings.length === 0) {
    return annotated.map(() => null);
  }

  const expandedChars: { readonly ch: string; readonly span: TimedTokenSpan }[] = [];
  for (const span of timings) {
    const chars = Array.from(span.text.trim());
    if (chars.length === 0) {
      continue;
    }
    const totalDur = Math.max(0.04, span.endSec - span.startSec);
    const perChar = totalDur / chars.length;
    for (let i = 0; i < chars.length; i += 1) {
      const ch = chars[i];
      if (!ch) {
        continue;
      }
      expandedChars.push({
        ch,
        span: {
          text: ch,
          startSec: span.startSec + perChar * i,
          endSec: span.startSec + perChar * (i + 1)
        }
      });
    }
  }

  let cursor = 0;
  const aligned: (TimedTokenSpan | null)[] = [];

  for (const token of annotated) {
    if (!token.isZh) {
      aligned.push(null);
      continue;
    }
    const tokenChars = Array.from(token.origin);
    if (tokenChars.length === 0) {
      aligned.push(null);
      continue;
    }
    let firstSpan: TimedTokenSpan | null = null;
    let lastSpan: TimedTokenSpan | null = null;
    let nextCursor = cursor;

    for (const targetCh of tokenChars) {
      const searchLimit = Math.min(expandedChars.length, nextCursor + 6);
      for (let i = nextCursor; i < searchLimit; i += 1) {
        const candidate = expandedChars[i];
        if (candidate && candidate.ch === targetCh) {
          if (firstSpan === null) {
            firstSpan = candidate.span;
          }
          lastSpan = candidate.span;
          nextCursor = i + 1;
          break;
        }
      }
    }

    if (firstSpan !== null && lastSpan !== null) {
      cursor = nextCursor;
      aligned.push(
        tokenChars.length === 1
          ? firstSpan
          : {
              text: token.origin,
              startSec: firstSpan.startSec,
              endSec: Math.max(firstSpan.endSec, lastSpan.endSec)
            }
      );
    } else {
      aligned.push(null);
    }
  }

  return aligned;
}

function parseTimestampSec(raw: string): number | null {
  const cleaned = raw.trim().replace(",", ".");
  const parts = cleaned.split(":");
  if (parts.length < 2 || parts.length > 3) {
    return null;
  }
  const nums = parts.map((p) => Number(p));
  if (nums.some((n) => !Number.isFinite(n) || n < 0)) {
    return null;
  }
  if (nums.length === 3) {
    const h = nums[0] ?? 0;
    const m = nums[1] ?? 0;
    const s = nums[2] ?? 0;
    return h * 3600 + m * 60 + s;
  }
  const m = nums[0] ?? 0;
  const s = nums[1] ?? 0;
  return m * 60 + s;
}

function cleanCueText(raw: string): string {
  return raw
    .replace(/\{\\[^}]*\}/g, "")
    .replace(/<[^>]+>/g, "")
    .replace(/\r/g, "")
    .trim();
}

export function parseSubtitleText(rawText: string): readonly SubtitleCue[] {
  const normalized = rawText.replace(/^\uFEFF/, "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split(/\n{2,}/);
  const cues: SubtitleCue[] = [];

  for (const block of blocks) {
    const lines = block
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line.length > 0);
    if (lines.length === 0) {
      continue;
    }

    const timeLineIndex = lines.findIndex((line) => line.includes("-->"));
    if (timeLineIndex === -1) {
      continue;
    }

    const timeLine = lines[timeLineIndex];
    if (timeLine === undefined) {
      continue;
    }
    const [rawStart, rawEndPart] = timeLine.split("-->");
    if (rawStart === undefined || rawEndPart === undefined) {
      continue;
    }
    const rawEnd = rawEndPart.trim().split(/\s+/)[0] ?? "";
    const startSec = parseTimestampSec(rawStart);
    const endSec = parseTimestampSec(rawEnd);
    if (startSec === null || endSec === null || endSec <= startSec) {
      continue;
    }

    const text = cleanCueText(lines.slice(timeLineIndex + 1).join("\n"));
    if (text.length === 0) {
      continue;
    }

    cues.push({ startSec, endSec, text });
  }

  cues.sort((a, b) => a.startSec - b.startSec);
  return cues;
}

export function findActiveCue(
  cues: readonly SubtitleCue[],
  currentTimeSec: number,
  offsetSec = 0
): SubtitleCue | null {
  if (cues.length === 0 || !Number.isFinite(currentTimeSec)) {
    return null;
  }

  const target = currentTimeSec - offsetSec;
  let lo = 0;
  let hi = cues.length - 1;
  let candidateIndex = -1;

  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const cue = cues[mid];
    if (!cue) {
      break;
    }
    if (cue.startSec <= target) {
      candidateIndex = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }

  for (let i = candidateIndex; i >= 0 && i >= candidateIndex - 5; i -= 1) {
    const cue = cues[i];
    if (cue && target >= cue.startSec && target <= cue.endSec) {
      return cue;
    }
  }

  return null;
}

export function findActiveCueWithLinger(
  cues: readonly SubtitleCue[],
  currentTimeSec: number,
  offsetSec = 0,
  lingerSec = 0.45
): SubtitleCue | null {
  const exact = findActiveCue(cues, currentTimeSec, offsetSec);
  if (exact) {
    return exact;
  }
  if (lingerSec <= 0 || cues.length === 0 || !Number.isFinite(currentTimeSec)) {
    return null;
  }

  const target = currentTimeSec - offsetSec;
  let lo = 0;
  let hi = cues.length - 1;
  let candidateIndex = -1;

  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const cue = cues[mid];
    if (!cue) {
      break;
    }
    if (cue.startSec <= target) {
      candidateIndex = mid;
      lo = mid + 1;
    } else {
      hi = mid - 1;
    }
  }

  if (candidateIndex < 0) {
    return null;
  }
  const prev = cues[candidateIndex];
  if (!prev) {
    return null;
  }
  if (target > prev.endSec && target - prev.endSec <= lingerSec) {
    return prev;
  }
  return null;
}

export const SAMPLE_MANDARIN_CUE: { readonly zh: string; readonly en: string } = {
  zh: "你好，我今天没时间喝手冲咖啡。",
  en: "Hi, I don't have time to drink pour-over coffee today."
};
