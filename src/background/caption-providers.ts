import { z } from "zod";
import {
  buildSearchQueries,
  matchesEpisodeNumber,
  scoreVerifiedCandidate,
  titleMatchesDrama,
  verifyChineseSubtitleContent
} from "../core/caption-pipeline";
import type { BackgroundSearchResult, CaptionCandidate } from "../core/schemas";

const ImdbSuggestionSchema = z.object({
  d: z
    .array(
      z.object({
        id: z.string(),
        l: z.string().optional(),
        qid: z.string().optional()
      })
    )
    .optional()
});

const OpenSubtitlesV3ResponseSchema = z.object({
  subtitles: z
    .array(
      z.object({
        id: z.string().optional(),
        url: z.string().url(),
        lang: z.string().optional(),
        subtitleFileName: z.string().optional(),
        movieReleaseName: z.string().optional()
      })
    )
    .optional()
});

const WyzieItemSchema = z.object({
  id: z.union([z.string(), z.number()]).optional(),
  url: z.string().url(),
  language: z.string().optional(),
  display: z.string().optional(),
  fileName: z.string().optional(),
  ai: z.boolean().optional()
});

const WyzieResponseSchema = z.array(WyzieItemSchema);

interface RawCandidate {
  readonly id: string;
  readonly provider: "opensubtitles" | "subtitlecat" | "wyzie";
  readonly label: string;
  readonly languageTag: string;
  readonly isTranslated: boolean;
  readonly url: string;
  readonly exactEpisodeMatch: boolean;
}

const REQUEST_TIMEOUT_MS = 10_000;
const MAX_VERIFY_CANDIDATES = 8;

async function fetchTextSafe(url: string): Promise<string | null> {
  try {
    const response = await fetch(url, {
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS)
    });
    if (!response.ok) {
      return null;
    }
    return await response.text();
  } catch {
    return null;
  }
}

async function fetchJsonSafe(url: string): Promise<unknown> {
  try {
    const response = await fetch(url, {
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS)
    });
    if (!response.ok) {
      return null;
    }
    return await response.json();
  } catch {
    return null;
  }
}

export async function resolveImdbId(dramaTitle: string): Promise<string | null> {
  const url = `https://v3.sg.media-imdb.com/suggestion/x/${encodeURIComponent(dramaTitle)}.json`;
  const raw = await fetchJsonSafe(url);
  const parsed = ImdbSuggestionSchema.safeParse(raw);
  if (!parsed.success || !parsed.data.d) {
    return null;
  }

  const seriesMatch = parsed.data.d.find(
    (item) =>
      item.id.startsWith("tt") &&
      (item.qid === "tvSeries" || item.qid === "tvMiniSeries")
  );
  if (seriesMatch) {
    return seriesMatch.id;
  }
  const anyTitle = parsed.data.d.find((item) => item.id.startsWith("tt"));
  return anyTitle?.id ?? null;
}

async function fetchOpenSubtitlesCandidates(
  imdbId: string,
  season: number,
  episode: number
): Promise<readonly RawCandidate[]> {
  const epInt = Math.trunc(episode);
  const url = `https://opensubtitles-v3.strem.io/subtitles/series/${encodeURIComponent(imdbId)}:${season}:${epInt}.json`;
  const raw = await fetchJsonSafe(url);
  const parsed = OpenSubtitlesV3ResponseSchema.safeParse(raw);
  if (!parsed.success || !parsed.data.subtitles) {
    return [];
  }

  const zhSubs = parsed.data.subtitles.filter((sub) =>
    /^(zh|zho|chi|zht|chs|cmn)/i.test(sub.lang ?? "")
  );

  return zhSubs.slice(0, 4).map((sub, idx) => ({
    id: `os-${sub.id ?? idx}`,
    provider: "opensubtitles",
    label: sub.subtitleFileName || sub.movieReleaseName || `OpenSubtitles #${idx + 1}`,
    languageTag: sub.lang ?? "zho",
    isTranslated: false,
    url: sub.url,
    exactEpisodeMatch: true
  }));
}

async function fetchWyzieCandidates(
  imdbId: string,
  season: number,
  episode: number,
  apiKey: string,
  allowTranslated: boolean
): Promise<readonly RawCandidate[]> {
  const trimmedKey = apiKey.trim();
  if (trimmedKey.length === 0) {
    return [];
  }
  const epInt = Math.trunc(episode);
  const url =
    `https://sub.wyzie.io/search?id=${encodeURIComponent(imdbId)}` +
    `&season=${season}&episode=${epInt}&language=zh-CN,zh,zh-TW` +
    `&key=${encodeURIComponent(trimmedKey)}`;
  const raw = await fetchJsonSafe(url);
  const parsed = WyzieResponseSchema.safeParse(raw);
  if (!parsed.success) {
    return [];
  }

  return parsed.data
    .filter((item) => allowTranslated || item.ai !== true)
    .slice(0, 4)
    .map((item, idx) => ({
      id: `wyzie-${String(item.id ?? idx)}`,
      provider: "wyzie",
      label: item.fileName || item.display || `Wyzie Chinese #${idx + 1}`,
      languageTag: item.language ?? "zh-CN",
      isTranslated: item.ai === true,
      url: item.url,
      exactEpisodeMatch: true
    }));
}

async function fetchSubtitleCatCandidates(
  dramaTitle: string,
  season: number,
  episode: number
): Promise<readonly RawCandidate[]> {
  const queries = buildSearchQueries(dramaTitle, season, episode);
  const matchedPages = new Map<string, string>();

  const pagesHtml = await Promise.all(
    queries.map((q) =>
      fetchTextSafe(`https://www.subtitlecat.com/index.php?search=${encodeURIComponent(q)}`)
    )
  );

  for (const html of pagesHtml) {
    if (!html) {
      continue;
    }
    const regex = /href="(subs\/[^"]+\.html)"[^>]*>([^<]+)</gi;
    let match = regex.exec(html);
    while (match !== null) {
      const href = match[1];
      const title = match[2]?.trim() ?? "";
      if (
        href &&
        title.length > 0 &&
        titleMatchesDrama(title, dramaTitle) &&
        matchesEpisodeNumber(title, episode, season) &&
        !matchedPages.has(href)
      ) {
        matchedPages.set(href, title);
      }
      match = regex.exec(html);
    }
  }

  const pageEntries = Array.from(matchedPages.entries()).slice(0, 5);
  const detailResults = await Promise.all(
    pageEntries.map(async ([href, pageTitle]) => {
      const detailHtml = await fetchTextSafe(`https://www.subtitlecat.com/${href}`);
      if (!detailHtml) {
        return [] as RawCandidate[];
      }

      const found: RawCandidate[] = [];
      const seenUrls = new Set<string>();
      const srtRegex = /href="([^"]+\.srt)"/gi;
      let srtMatch = srtRegex.exec(detailHtml);
      while (srtMatch !== null) {
        const rawHref = srtMatch[1];
        if (!rawHref) {
          srtMatch = srtRegex.exec(detailHtml);
          continue;
        }
        const isZhCn = /[-_]zh[-_]?cn\.srt$/i.test(rawHref);
        const isZhTw = /[-_]zh[-_]?tw\.srt$/i.test(rawHref);
        const isZhGeneric = /[-_](?:zh|chi|chs|cht)\.srt$/i.test(rawHref);
        if (!isZhCn && !isZhTw && !isZhGeneric) {
          srtMatch = srtRegex.exec(detailHtml);
          continue;
        }

        const absoluteUrl = rawHref.startsWith("http")
          ? rawHref
          : `https://www.subtitlecat.com/${rawHref.replace(/^\/+/, "")}`;
        const encodedUrl = encodeURI(decodeURI(absoluteUrl));
        if (seenUrls.has(encodedUrl)) {
          srtMatch = srtRegex.exec(detailHtml);
          continue;
        }
        seenUrls.add(encodedUrl);

        const langTag = isZhCn ? "zh-CN" : isZhTw ? "zh-TW" : "zh";
        found.push({
          id: `subcat-${href}-${langTag}`,
          provider: "subtitlecat",
          label: `${pageTitle} (${langTag})`,
          languageTag: langTag,
          isTranslated: true,
          url: encodedUrl,
          exactEpisodeMatch: true
        });
        srtMatch = srtRegex.exec(detailHtml);
      }
      return found;
    })
  );

  return detailResults.flat();
}

export async function runCaptionSearchPipeline(input: {
  readonly dramaTitle: string;
  readonly season: number;
  readonly episode: number;
  readonly wyzieApiKey: string;
  readonly allowTranslated?: boolean;
}): Promise<BackgroundSearchResult> {
  const allowTranslated = input.allowTranslated === true;
  const notes: string[] = [];
  const imdbId = await resolveImdbId(input.dramaTitle);
  if (imdbId) {
    notes.push(`Resolved IMDb ${imdbId}`);
  } else {
    notes.push("No IMDb ID match — using title search");
  }

  const [osRaw, wyzieRaw, subcatRaw] = await Promise.all([
    imdbId ? fetchOpenSubtitlesCandidates(imdbId, input.season, input.episode) : Promise.resolve([]),
    imdbId
      ? fetchWyzieCandidates(imdbId, input.season, input.episode, input.wyzieApiKey, allowTranslated)
      : Promise.resolve([]),
    allowTranslated
      ? fetchSubtitleCatCandidates(input.dramaTitle, input.season, input.episode)
      : Promise.resolve([])
  ]);

  const rawPool: RawCandidate[] = [...osRaw, ...wyzieRaw, ...subcatRaw];
  const uniqueByUrl = new Map<string, RawCandidate>();
  for (const cand of rawPool) {
    if (!uniqueByUrl.has(cand.url)) {
      uniqueByUrl.set(cand.url, cand);
    }
  }

  const toVerify = Array.from(uniqueByUrl.values()).slice(0, MAX_VERIFY_CANDIDATES);
  const verifiedList: { readonly meta: CaptionCandidate; readonly content: string }[] = [];
  let rejectedCount = 0;

  await Promise.all(
    toVerify.map(async (raw) => {
      const content = await fetchTextSafe(raw.url);
      if (!content) {
        rejectedCount += 1;
        return;
      }
      const check = verifyChineseSubtitleContent(content);
      if (!check.valid) {
        rejectedCount += 1;
        notes.push(`Rejected ${raw.provider}: ${check.reason ?? "invalid"}`);
        return;
      }

      const score = scoreVerifiedCandidate({
        provider: raw.provider,
        label: raw.label,
        languageTag: raw.languageTag,
        isTranslated: raw.isTranslated,
        cuesCount: check.cuesCount,
        cjkRatio: check.cjkRatio,
        exactEpisodeMatch: raw.exactEpisodeMatch
      });

      verifiedList.push({
        meta: {
          id: raw.id,
          provider: raw.provider,
          label: raw.label,
          languageTag: raw.languageTag,
          isTranslated: raw.isTranslated,
          url: raw.url,
          score,
          cuesCount: check.cuesCount,
          cjkRatio: check.cjkRatio,
          sampleLine: check.sampleLine
        },
        content
      });
    })
  );

  verifiedList.sort((a, b) => b.meta.score - a.meta.score);
  const best = verifiedList[0] ?? null;

  return {
    imdbId,
    candidates: verifiedList.map((entry) => entry.meta),
    bestContent: best ? best.content : null,
    bestCandidateId: best ? best.meta.id : null,
    rejectedCount,
    notes
  };
}

export async function fetchVerifiedCaptionUrl(url: string): Promise<string | null> {
  const content = await fetchTextSafe(url);
  if (!content) {
    return null;
  }
  const check = verifyChineseSubtitleContent(content);
  return check.valid ? content : null;
}
