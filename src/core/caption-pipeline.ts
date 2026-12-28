import { parseSubtitleText } from "./subtitles";

export interface DramaMetadata {
  readonly dramaTitle: string;
  readonly season: number;
  readonly episode: number | null;
}

export type CaptionProviderName = "opensubtitles" | "subtitlecat" | "wyzie";

export interface CaptionCandidateMeta {
  readonly id: string;
  readonly provider: CaptionProviderName;
  readonly label: string;
  readonly languageTag: string;
  readonly isTranslated: boolean;
  readonly url: string;
  readonly score: number;
  readonly cuesCount: number;
  readonly cjkRatio: number;
  readonly sampleLine: string;
}

export interface SubtitleVerificationResult {
  readonly valid: boolean;
  readonly cuesCount: number;
  readonly cjkRatio: number;
  readonly sampleLine: string;
  readonly reason?: string;
}

const CJK_CHAR_REGEX = /[\u4e00-\u9fff]/g;
const MIN_VERIFIED_CUES = 10;
const MIN_CJK_RATIO = 0.15;

export function cleanDramaTitle(rawTitle: string): string {
  return rawTitle
    .replace(/\s*\|\s*kisskh.*$/i, "")
    .replace(/\s*[-–—]\s*episode\s*\d+.*$/i, "")
    .replace(/\(\s*(?:19|20)\d{2}\s*\)/g, "")
    .replace(/\bseason\s*\d+\b/gi, "")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function extractSeasonNumber(rawTitle: string, rawUrl: string): number {
  const combined = `${rawTitle} ${rawUrl}`;
  const match = /\b(?:season|s)\s*[-_]?(\d{1,2})\b/i.exec(combined);
  if (match?.[1] !== undefined) {
    const num = Number(match[1]);
    if (Number.isInteger(num) && num >= 1 && num <= 20) {
      return num;
    }
  }
  return 1;
}

export function extractDramaTitleFromUrl(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const match = /\/Drama\/([^/?#]+)/i.exec(parsed.pathname);
    if (match?.[1] !== undefined) {
      return cleanDramaTitle(decodeURIComponent(match[1]));
    }
  } catch {
    return "";
  }
  return "";
}

export function extractDramaMeta(
  cardTitle: string | null,
  rawUrl: string,
  episodeNumber: number | null
): DramaMetadata {
  const cleanedCard = cardTitle ? cleanDramaTitle(cardTitle) : "";
  const dramaTitle = cleanedCard.length > 0 ? cleanedCard : extractDramaTitleFromUrl(rawUrl);
  const season = extractSeasonNumber(cardTitle ?? "", rawUrl);
  return {
    dramaTitle,
    season,
    episode: episodeNumber
  };
}

export function buildSearchQueries(
  dramaTitle: string,
  season: number,
  episode: number | null
): readonly string[] {
  const base = cleanDramaTitle(dramaTitle);
  if (base.length === 0) {
    return [];
  }
  if (episode === null) {
    return [base];
  }
  const epInt = Math.trunc(episode);
  const ep2 = String(epInt).padStart(2, "0");
  const s2 = String(season).padStart(2, "0");
  const raw = [
    `${base} E${ep2}`,
    `${base} S${s2}E${ep2}`,
    `${base} EP${ep2}`,
    `${base} Episode ${epInt}`,
    base
  ];
  return Array.from(new Set(raw));
}

export function matchesEpisodeNumber(
  candidateTitle: string,
  episode: number,
  season = 1
): boolean {
  const epInt = Math.trunc(episode);
  const epStr = String(epInt);
  const ep2 = epStr.padStart(2, "0");
  const s2 = String(season).padStart(2, "0");
  const normalized = candidateTitle.replace(/[._-]+/g, " ");

  const strictPatterns = [
    new RegExp(`\\bs0?${season}\\s*e0?${epInt}\\b`, "i"),
    new RegExp(`\\bs${s2}e${ep2}\\b`, "i"),
    new RegExp(`\\bep(?:isode)?\\s*0?${epInt}\\b`, "i"),
    new RegExp(`\\be0?${epInt}\\b`, "i"),
    new RegExp(`\\(${epInt}\\)`)
  ];

  return strictPatterns.some((pattern) => pattern.test(normalized));
}

export function titleMatchesDrama(candidateTitle: string, dramaTitle: string): boolean {
  const stopWords = new Set(["the", "a", "an", "of", "in", "to", "and", "for", "on", "at"]);
  const tokenize = (text: string): string[] =>
    text
      .toLowerCase()
      .replace(/[^a-z0-9\u4e00-\u9fff]+/g, " ")
      .trim()
      .split(/\s+/)
      .filter((t) => t.length > 0 && !stopWords.has(t));

  const dramaTokens = tokenize(dramaTitle);
  if (dramaTokens.length === 0) {
    return true;
  }
  const candidateTokens = new Set(tokenize(candidateTitle));
  let matched = 0;
  for (const token of dramaTokens) {
    if (candidateTokens.has(token)) {
      matched += 1;
    }
  }
  return matched / dramaTokens.length >= 0.6;
}

export function verifyChineseSubtitleContent(rawContent: string): SubtitleVerificationResult {
  const cues = parseSubtitleText(rawContent);
  if (cues.length < MIN_VERIFIED_CUES) {
    return {
      valid: false,
      cuesCount: cues.length,
      cjkRatio: 0,
      sampleLine: cues[0]?.text ?? "",
      reason: `Too few cues (${cues.length})`
    };
  }

  let nonWsChars = 0;
  let cjkChars = 0;
  let sampleLine = "";

  for (const cue of cues) {
    const stripped = cue.text.replace(/\s+/g, "");
    nonWsChars += stripped.length;
    const matches = stripped.match(CJK_CHAR_REGEX);
    const count = matches ? matches.length : 0;
    cjkChars += count;
    if (sampleLine.length === 0 && count >= 3) {
      sampleLine = cue.text.replace(/\n+/g, " ").slice(0, 80);
    }
  }

  const cjkRatio = nonWsChars > 0 ? cjkChars / nonWsChars : 0;
  if (cjkRatio < MIN_CJK_RATIO) {
    return {
      valid: false,
      cuesCount: cues.length,
      cjkRatio: Math.round(cjkRatio * 1000) / 1000,
      sampleLine: cues[0]?.text.slice(0, 80) ?? "",
      reason: `Not Chinese text (CJK ratio ${(cjkRatio * 100).toFixed(1)}%)`
    };
  }

  return {
    valid: true,
    cuesCount: cues.length,
    cjkRatio: Math.round(cjkRatio * 1000) / 1000,
    sampleLine: sampleLine || cues[0]?.text.slice(0, 80) || ""
  };
}

export function scoreVerifiedCandidate(input: {
  readonly provider: CaptionProviderName;
  readonly label: string;
  readonly languageTag: string;
  readonly isTranslated: boolean;
  readonly cuesCount: number;
  readonly cjkRatio: number;
  readonly exactEpisodeMatch: boolean;
}): number {
  let score = 0;
  if (input.exactEpisodeMatch) {
    score += 100;
  }
  if (!input.isTranslated) {
    score += 60;
  } else {
    score += 25;
  }
  if (input.provider === "opensubtitles") {
    score += 25;
  } else if (input.provider === "wyzie") {
    score += 20;
  } else {
    score += 15;
  }
  if (/zh[-_]?cn|chs|simp/i.test(input.languageTag)) {
    score += 15;
  }
  if (/(web-?dl|webrip|nf|netflix|youku|viki|wetv|iqiyi)/i.test(input.label)) {
    score += 10;
  }
  if (input.cuesCount >= 200) {
    score += 12;
  } else if (input.cuesCount >= 80) {
    score += 6;
  }
  score += Math.round(Math.min(1, input.cjkRatio) * 10);
  return score;
}
