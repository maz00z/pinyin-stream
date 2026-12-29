import {
  BackgroundResponseSchema,
  type BackgroundRequest,
  type DictLookupResult,
  type DictSegment,
  type TargetLanguage
} from "../core/schemas";
import { webext } from "../core/webext";

export interface ResolvedDictSpan {
  readonly segment: DictSegment;
  readonly startIdx: number;
  readonly endIdx: number;
}

export type DictLookupOutcome =
  | { readonly ok: true; readonly result: DictLookupResult }
  | { readonly ok: false; readonly offline: boolean; readonly error: string };

const MAX_CACHE_ENTRIES = 200;

export function resolveSegmentAtCharIndex(
  segments: readonly DictSegment[],
  fullText: string,
  charIndex: number
): ResolvedDictSpan | null {
  if (charIndex < 0 || segments.length === 0) {
    return null;
  }

  let cursor = 0;
  let fallbackSingleChar: ResolvedDictSpan | null = null;
  const targetChar = Array.from(fullText)[charIndex];

  for (const segment of segments) {
    let startIdx: number;
    let endIdx: number;

    if (segment.startIdx !== undefined && segment.endIdx !== undefined) {
      startIdx = segment.startIdx;
      endIdx = segment.endIdx;
    } else {
      const segChars = Array.from(segment.word);
      const foundPos = findCodePointIndex(fullText, segment.word, cursor);
      if (foundPos === -1) {
        continue;
      }
      startIdx = foundPos;
      endIdx = foundPos + segChars.length;
      cursor = endIdx;
    }

    if (charIndex >= startIdx && charIndex < endIdx) {
      return { segment, startIdx, endIdx };
    }

    if (
      fallbackSingleChar === null &&
      targetChar !== undefined &&
      segment.word === targetChar
    ) {
      fallbackSingleChar = { segment, startIdx: charIndex, endIdx: charIndex + 1 };
    }
  }

  return fallbackSingleChar;
}

export function findCodePointIndex(
  haystack: string,
  needle: string,
  startCpIndex: number
): number {
  const hayChars = Array.from(haystack);
  const needleChars = Array.from(needle);
  if (needleChars.length === 0) {
    return -1;
  }
  for (let i = Math.max(0, startCpIndex); i <= hayChars.length - needleChars.length; i += 1) {
    let match = true;
    for (let j = 0; j < needleChars.length; j += 1) {
      if (hayChars[i + j] !== needleChars[j]) {
        match = false;
        break;
      }
    }
    if (match) {
      return i;
    }
  }
  return -1;
}

function makeCacheKey(text: string, language: TargetLanguage): string {
  return `${language}:${text.trim()}`;
}

export class DictionaryClient {
  private readonly cache = new Map<string, DictLookupResult>();
  private readonly inflight = new Map<string, Promise<DictLookupOutcome>>();

  public getCached(text: string, language: TargetLanguage = "zh"): DictLookupResult | null {
    const trimmed = text.trim();
    if (trimmed.length === 0) {
      return null;
    }
    return this.cache.get(makeCacheKey(trimmed, language)) ?? null;
  }

  public setCached(
    text: string,
    result: DictLookupResult,
    language: TargetLanguage = "zh"
  ): void {
    const trimmed = text.trim();
    if (trimmed.length === 0) {
      return;
    }
    const cacheKey = makeCacheKey(trimmed, language);
    if (this.cache.size >= MAX_CACHE_ENTRIES && !this.cache.has(cacheKey)) {
      const oldestKey = this.cache.keys().next().value;
      if (oldestKey !== undefined) {
        this.cache.delete(oldestKey);
      }
    }
    this.cache.set(cacheKey, result);
  }

  public async lookup(
    text: string,
    language: TargetLanguage = "zh"
  ): Promise<DictLookupOutcome> {
    const trimmed = text.trim();
    if (trimmed.length === 0) {
      return { ok: false, offline: false, error: "Empty query" };
    }

    const cacheKey = makeCacheKey(trimmed, language);
    const cached = this.cache.get(cacheKey);
    if (cached) {
      return { ok: true, result: cached };
    }

    const existing = this.inflight.get(cacheKey);
    if (existing) {
      return existing;
    }

    const promise = this.fetchFromBackground(trimmed, language, cacheKey).finally(() => {
      this.inflight.delete(cacheKey);
    });
    this.inflight.set(cacheKey, promise);
    return promise;
  }

  private async fetchFromBackground(
    trimmedText: string,
    language: TargetLanguage,
    cacheKey: string
  ): Promise<DictLookupOutcome> {
    try {
      const req: BackgroundRequest = { type: "lookup_dict", text: trimmedText, language };
      const raw: unknown = await webext.runtime.sendMessage(req);
      const parsed = BackgroundResponseSchema.safeParse(raw);
      if (!parsed.success) {
        return { ok: false, offline: true, error: "Invalid dictionary response" };
      }
      if (!parsed.data.ok) {
        return { ok: false, offline: true, error: parsed.data.error };
      }
      if (!parsed.data.dictResult) {
        return { ok: false, offline: true, error: "Dictionary unavailable" };
      }

      if (this.cache.size >= MAX_CACHE_ENTRIES) {
        const oldestKey = this.cache.keys().next().value;
        if (oldestKey !== undefined) {
          this.cache.delete(oldestKey);
        }
      }
      this.cache.set(cacheKey, parsed.data.dictResult);
      return { ok: true, result: parsed.data.dictResult };
    } catch (err) {
      const message = err instanceof Error ? err.message : "Local sidecar offline";
      return { ok: false, offline: true, error: message };
    }
  }
}
