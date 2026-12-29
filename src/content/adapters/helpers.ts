export function hostnameMatches(hostname: string, domain: string): boolean {
  const lower = hostname.toLowerCase();
  return lower === domain || lower.endsWith(`.${domain}`);
}

export function isHttpUrl(raw: string): boolean {
  return raw.startsWith("http://") || raw.startsWith("https://");
}

export function readFirstNonEmptyText(doc: Document, selectors: readonly string[]): string {
  for (const selector of selectors) {
    const el = doc.querySelector<HTMLElement>(selector);
    const text = el?.textContent?.trim() ?? "";
    if (text.length > 0) {
      return text;
    }
  }
  return "";
}

export function ensureRelativePosition(doc: Document, host: HTMLElement): HTMLElement {
  host.classList.add("kkx-overlay-host");
  const computedPosition = doc.defaultView?.getComputedStyle(host).position ?? "";
  if (
    host.style.position.length === 0 &&
    (computedPosition.length === 0 || computedPosition === "static")
  ) {
    host.style.position = "relative";
  }
  return host;
}

export function extractEpisodeFromText(text: string): number | null {
  const patterns = [
    /\b(?:ep|episode)\.?\s*(\d+(?:\.\d+)?)\b/i,
    /\bs\d{1,2}\s*[:.-]?\s*e(\d+(?:\.\d+)?)\b/i,
    /第\s*(\d+)\s*[集话話期]/
  ];
  for (const pattern of patterns) {
    const match = pattern.exec(text);
    if (match?.[1] !== undefined) {
      const num = Number(match[1]);
      if (Number.isFinite(num) && num > 0) {
        return num;
      }
    }
  }
  return null;
}

export function isDomElementVisible(doc: Document, el: HTMLElement): boolean {
  let cur: HTMLElement | null = el;
  while (cur !== null && cur !== doc.documentElement) {
    if (cur.hidden) {
      return false;
    }
    if (cur.style.display === "none" || cur.style.visibility === "hidden") {
      return false;
    }
    const computed = doc.defaultView?.getComputedStyle(cur);
    if (computed && (computed.display === "none" || computed.visibility === "hidden")) {
      return false;
    }
    cur = cur.parentElement;
  }
  return true;
}
