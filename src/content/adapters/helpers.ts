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

function isHtmlElement(node: Node | null | undefined): node is HTMLElement {
  return node !== null && node !== undefined && node.nodeType === 1 && "style" in node;
}

function getShadowHostElement(node: Node | null | undefined): HTMLElement | null {
  if (node === null || node === undefined || node.nodeType !== 11 || !("host" in node)) {
    return null;
  }
  const host = (node as ShadowRoot).host;
  return isHtmlElement(host) ? host : null;
}

export function resolveOutermostShadowHost(node: Node, maxDepth = 10): HTMLElement | null {
  let root: Node = node.getRootNode();
  let outermost: HTMLElement | null = null;
  let depth = 0;
  while (depth < maxDepth) {
    const host = getShadowHostElement(root);
    if (!host) {
      break;
    }
    outermost = host;
    root = host.getRootNode();
    depth += 1;
  }
  return outermost;
}

export function queryAllDeep<T extends Element>(
  root: Document | ShadowRoot | Element,
  selector: string,
  maxDepth = 10
): T[] {
  const results: T[] = [];
  const seenMatches = new Set<T>();
  const visitedRoots = new Set<Node>();

  const walk = (node: Document | ShadowRoot | Element, depth: number): void => {
    if (depth > maxDepth || visitedRoots.has(node)) {
      return;
    }
    visitedRoots.add(node);

    const matches = node.querySelectorAll<T>(selector);
    for (let i = 0; i < matches.length; i += 1) {
      const match = matches[i];
      if (match && !seenMatches.has(match)) {
        seenMatches.add(match);
        results.push(match);
      }
    }

    if ("shadowRoot" in node && node.shadowRoot !== null) {
      walk(node.shadowRoot, depth + 1);
    }

    const descendants = node.querySelectorAll("*");
    for (let i = 0; i < descendants.length; i += 1) {
      const descendant = descendants[i];
      if (descendant && descendant.shadowRoot !== null) {
        walk(descendant.shadowRoot, depth + 1);
      }
    }
  };

  walk(root, 0);
  return results;
}

export function isDomElementVisible(doc: Document, el: HTMLElement): boolean {
  let cur: HTMLElement | null = el;
  const visited = new Set<HTMLElement>();
  while (cur !== null && cur !== doc.documentElement && !visited.has(cur)) {
    visited.add(cur);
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
    cur = cur.parentElement ?? getShadowHostElement(cur.parentNode);
  }
  return true;
}

const BLOCK_TEXT_TAGS = new Set(["DIV", "P", "LI", "SECTION", "ARTICLE", "HEADER", "FOOTER"]);

export function readVisibleElementText(doc: Document, container: HTMLElement): string {
  const lines: string[] = [];
  let currentLine = "";

  const flushLine = (): void => {
    const trimmed = currentLine.trim();
    if (trimmed.length > 0) {
      lines.push(trimmed);
    }
    currentLine = "";
  };

  const walk = (node: Node, depth: number): void => {
    if (depth > 16) {
      return;
    }
    if (node.nodeType === 3) {
      const text = (node.textContent ?? "").replace(/\s+/g, " ");
      if (text.length > 0) {
        currentLine += text;
      }
      return;
    }
    if (!isHtmlElement(node)) {
      return;
    }
    if (node.tagName === "BR") {
      flushLine();
      return;
    }
    if (node !== container && !isDomElementVisible(doc, node)) {
      return;
    }
    const isBlock = node !== container && BLOCK_TEXT_TAGS.has(node.tagName);
    if (isBlock) {
      flushLine();
    }
    const children = node.shadowRoot ? node.shadowRoot.childNodes : node.childNodes;
    for (let i = 0; i < children.length; i += 1) {
      const child = children[i];
      if (child) {
        walk(child, depth + 1);
      }
    }
    if (isBlock) {
      flushLine();
    }
  };

  walk(container, 0);
  flushLine();
  return lines.join("\n").trim();
}
