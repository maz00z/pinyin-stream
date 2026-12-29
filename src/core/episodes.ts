export interface EpisodeCandidate {
  readonly index: number;
  readonly label: string;
  readonly isActive: boolean;
  readonly disabled: boolean;
}

export interface ParsedEpisode extends EpisodeCandidate {
  readonly episodeNumber: number;
}

export interface EpisodeResolution {
  readonly currentNumber: number | null;
  readonly nextCandidate: ParsedEpisode | null;
  readonly totalNumeric: number;
}

export function parseEpisodeNumber(rawLabel: string): number | null {
  const cleaned = rawLabel.trim();
  if (cleaned.length === 0) {
    return null;
  }

  const exactNumeric = /^(\d+(?:\.\d+)?)$/.exec(cleaned);
  if (exactNumeric?.[1] !== undefined) {
    const num = Number(exactNumeric[1]);
    return Number.isFinite(num) ? num : null;
  }

  const prefixed = /^(?:ep|episode)\.?\s*(\d+(?:\.\d+)?)$/i.exec(cleaned);
  if (prefixed?.[1] !== undefined) {
    const num = Number(prefixed[1]);
    return Number.isFinite(num) ? num : null;
  }

  return null;
}

export function extractEpisodeNumberFromUrl(rawUrl: string): number | null {
  try {
    const parsed = new URL(rawUrl);
    const pathMatch = /episode[-_\s]?(\d+(?:\.\d+)?)/i.exec(parsed.pathname);
    if (pathMatch?.[1] !== undefined) {
      const num = Number(pathMatch[1]);
      return Number.isFinite(num) ? num : null;
    }
    const queryEp = parsed.searchParams.get("episode") ?? parsed.searchParams.get("e");
    if (queryEp !== null) {
      const num = Number(queryEp);
      return Number.isFinite(num) ? num : null;
    }
  } catch {
    return null;
  }
  return null;
}

export function buildEpisodeKey(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const normalizedOrigin =
      parsed.origin !== "null"
        ? parsed.origin.toLowerCase()
        : `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}`;
    const id = parsed.searchParams.get("id") ?? "";
    const ep = parsed.searchParams.get("ep") ?? "";
    const videoId = parsed.searchParams.get("v") ?? "";
    const pageNum = parsed.searchParams.get("p") ?? "";
    const normalizedPath = parsed.pathname.replace(/\/+$/, "").toLowerCase();
    let key = `${normalizedOrigin}${normalizedPath}|id=${id}|ep=${ep}`;
    if (videoId.length > 0) {
      key += `|v=${videoId}`;
    }
    if (pageNum.length > 0) {
      key += `|p=${pageNum}`;
    }
    return key;
  } catch {
    return rawUrl;
  }
}

export function resolveNextEpisode(
  candidates: readonly EpisodeCandidate[],
  fallbackCurrentNumber: number | null
): EpisodeResolution {
  const numericEpisodes: ParsedEpisode[] = [];
  for (const candidate of candidates) {
    const episodeNumber = parseEpisodeNumber(candidate.label);
    if (episodeNumber !== null) {
      numericEpisodes.push({ ...candidate, episodeNumber });
    }
  }

  numericEpisodes.sort((a, b) => a.episodeNumber - b.episodeNumber);

  const activeFromButtons = numericEpisodes.find((ep) => ep.isActive)?.episodeNumber ?? null;
  const currentNumber = activeFromButtons ?? fallbackCurrentNumber;

  if (currentNumber === null) {
    return {
      currentNumber: null,
      nextCandidate: null,
      totalNumeric: numericEpisodes.length
    };
  }

  const nextCandidate =
    numericEpisodes.find((ep) => !ep.disabled && ep.episodeNumber > currentNumber) ?? null;

  return {
    currentNumber,
    nextCandidate,
    totalNumeric: numericEpisodes.length
  };
}
