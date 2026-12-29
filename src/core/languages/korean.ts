const HANGUL_BASE = 0xac00;
const HANGUL_END = 0xd7a3;
const MEDIAL_COUNT = 21;
const FINAL_COUNT = 28;

const INITIAL_GIYEOK = 0;
const INITIAL_NIEUN = 2;
const INITIAL_DIGEUT = 3;
const INITIAL_RIEUL = 5;
const INITIAL_MIEUM = 6;
const INITIAL_BIEUP = 7;
const INITIAL_IEUNG = 11;
const INITIAL_JIEUT = 12;
const INITIAL_HIEUT = 18;

const MEDIAL_I = 20;

const FINAL_GIYEOK = 1;
const FINAL_SSANG_GIYEOK = 2;
const FINAL_GIYEOK_SIOT = 3;
const FINAL_NIEUN = 4;
const FINAL_NIEUN_JIEUT = 5;
const FINAL_NIEUN_HIEUT = 6;
const FINAL_DIGEUT = 7;
const FINAL_RIEUL = 8;
const FINAL_RIEUL_GIYEOK = 9;
const FINAL_RIEUL_BIEUP = 11;
const FINAL_RIEUL_TIEUT = 13;
const FINAL_RIEUL_PIEUP = 14;
const FINAL_RIEUL_HIEUT = 15;
const FINAL_BIEUP = 17;
const FINAL_BIEUP_SIOT = 18;
const FINAL_SIOT = 19;
const FINAL_SSANG_SIOT = 20;
const FINAL_JIEUT = 22;
const FINAL_CHIEUT = 23;
const FINAL_KIEUK = 24;
const FINAL_TIEUT = 25;
const FINAL_PIEUP = 26;
const FINAL_HIEUT = 27;

const VELAR_STOP_FINALS = new Set<number>([
  FINAL_GIYEOK,
  FINAL_SSANG_GIYEOK,
  FINAL_GIYEOK_SIOT,
  FINAL_RIEUL_GIYEOK,
  FINAL_KIEUK
]);

const ALVEOLAR_STOP_FINALS = new Set<number>([
  FINAL_DIGEUT,
  FINAL_SIOT,
  FINAL_SSANG_SIOT,
  FINAL_JIEUT,
  FINAL_CHIEUT,
  FINAL_TIEUT,
  FINAL_HIEUT
]);

const BILABIAL_STOP_FINALS = new Set<number>([
  FINAL_RIEUL_PIEUP,
  FINAL_BIEUP,
  FINAL_BIEUP_SIOT,
  FINAL_PIEUP
]);

const ASPIRATED_INITIAL_MAP: ReadonlyMap<number, string> = new Map<number, string>([
  [INITIAL_GIYEOK, "k"],
  [INITIAL_DIGEUT, "t"],
  [INITIAL_BIEUP, "p"],
  [INITIAL_JIEUT, "ch"]
]);

const INITIALS: readonly string[] = [
  "g",
  "kk",
  "n",
  "d",
  "tt",
  "r",
  "m",
  "b",
  "pp",
  "s",
  "ss",
  "",
  "j",
  "jj",
  "ch",
  "k",
  "t",
  "p",
  "h"
];

const MEDIALS: readonly string[] = [
  "a",
  "ae",
  "ya",
  "yae",
  "eo",
  "e",
  "yeo",
  "ye",
  "o",
  "wa",
  "wae",
  "oe",
  "yo",
  "u",
  "wo",
  "we",
  "wi",
  "yu",
  "eu",
  "ui",
  "i"
];

const FINALS: readonly string[] = [
  "",
  "k",
  "k",
  "k",
  "n",
  "n",
  "n",
  "t",
  "l",
  "k",
  "m",
  "l",
  "l",
  "l",
  "p",
  "l",
  "m",
  "p",
  "p",
  "t",
  "t",
  "ng",
  "t",
  "t",
  "k",
  "t",
  "p",
  "t"
];

const FINALS_BEFORE_VOWEL: readonly string[] = [
  "",
  "g",
  "kk",
  "ks",
  "n",
  "nj",
  "n",
  "d",
  "r",
  "lg",
  "lm",
  "lb",
  "ls",
  "lt",
  "lp",
  "r",
  "m",
  "b",
  "ps",
  "s",
  "ss",
  "ng",
  "j",
  "ch",
  "k",
  "t",
  "p",
  ""
];

const COMPAT_JAMO_MAP: Readonly<Record<string, string>> = {
  ㄱ: "g",
  ㄲ: "kk",
  ㄴ: "n",
  ㄷ: "d",
  ㄸ: "tt",
  ㄹ: "r",
  ㅁ: "m",
  ㅂ: "b",
  ㅃ: "pp",
  ㅅ: "s",
  ㅆ: "ss",
  ㅇ: "",
  ㅈ: "j",
  ㅉ: "jj",
  ㅊ: "ch",
  ㅋ: "k",
  ㅌ: "t",
  ㅍ: "p",
  ㅎ: "h",
  ㅏ: "a",
  ㅐ: "ae",
  ㅑ: "ya",
  ㅒ: "yae",
  ㅓ: "eo",
  ㅔ: "e",
  ㅕ: "yeo",
  ㅖ: "ye",
  ㅗ: "o",
  ㅘ: "wa",
  ㅙ: "wae",
  ㅚ: "oe",
  ㅛ: "yo",
  ㅜ: "u",
  ㅝ: "wo",
  ㅞ: "we",
  ㅟ: "wi",
  ㅠ: "yu",
  ㅡ: "eu",
  ㅢ: "ui",
  ㅣ: "i"
};

interface DecomposedHangul {
  readonly leadIdx: number;
  readonly vowelIdx: number;
  readonly tailIdx: number;
}

interface BoundaryResolution {
  readonly tail: string;
  readonly nextLead: string;
}

function decomposeHangulCodePoint(cp: number): DecomposedHangul | null {
  if (cp < HANGUL_BASE || cp > HANGUL_END) {
    return null;
  }
  const offset = cp - HANGUL_BASE;
  const tailIdx = offset % FINAL_COUNT;
  const vowelIdx = Math.floor(offset / FINAL_COUNT) % MEDIAL_COUNT;
  const leadIdx = Math.floor(offset / (MEDIAL_COUNT * FINAL_COUNT));
  return { leadIdx, vowelIdx, tailIdx };
}

function resolveBoundary(
  tailIdx: number,
  nextLeadIdx: number,
  nextVowelIdx: number
): BoundaryResolution {
  const defaultTail = FINALS[tailIdx] ?? "";
  const defaultNextLead = INITIALS[nextLeadIdx] ?? "";

  if (tailIdx === 0) {
    return { tail: "", nextLead: defaultNextLead };
  }

  if (nextLeadIdx === INITIAL_IEUNG && nextVowelIdx === MEDIAL_I) {
    if (tailIdx === FINAL_DIGEUT) {
      return { tail: "", nextLead: "j" };
    }
    if (tailIdx === FINAL_TIEUT) {
      return { tail: "", nextLead: "ch" };
    }
    if (tailIdx === FINAL_RIEUL_TIEUT) {
      return { tail: "l", nextLead: "ch" };
    }
  }

  const aspiratedFromCodaH = ASPIRATED_INITIAL_MAP.get(nextLeadIdx);
  if (aspiratedFromCodaH !== undefined) {
    if (tailIdx === FINAL_HIEUT) {
      return { tail: "", nextLead: aspiratedFromCodaH };
    }
    if (tailIdx === FINAL_NIEUN_HIEUT) {
      return { tail: "n", nextLead: aspiratedFromCodaH };
    }
    if (tailIdx === FINAL_RIEUL_HIEUT) {
      return { tail: "l", nextLead: aspiratedFromCodaH };
    }
  }

  if (nextLeadIdx === INITIAL_HIEUT) {
    if (
      tailIdx === FINAL_GIYEOK ||
      tailIdx === FINAL_SSANG_GIYEOK ||
      tailIdx === FINAL_KIEUK
    ) {
      return { tail: "", nextLead: "k" };
    }
    if (tailIdx === FINAL_RIEUL_GIYEOK) {
      return { tail: "l", nextLead: "k" };
    }
    if (tailIdx === FINAL_DIGEUT || tailIdx === FINAL_TIEUT) {
      return { tail: "", nextLead: nextVowelIdx === MEDIAL_I ? "ch" : "t" };
    }
    if (tailIdx === FINAL_BIEUP || tailIdx === FINAL_PIEUP) {
      return { tail: "", nextLead: "p" };
    }
    if (tailIdx === FINAL_RIEUL_BIEUP) {
      return { tail: "l", nextLead: "p" };
    }
    if (tailIdx === FINAL_JIEUT || tailIdx === FINAL_CHIEUT) {
      return { tail: "", nextLead: "ch" };
    }
    if (tailIdx === FINAL_NIEUN_JIEUT) {
      return { tail: "n", nextLead: "ch" };
    }
  }

  if (
    (tailIdx === FINAL_RIEUL &&
      (nextLeadIdx === INITIAL_RIEUL || nextLeadIdx === INITIAL_NIEUN)) ||
    (tailIdx === FINAL_NIEUN && nextLeadIdx === INITIAL_RIEUL)
  ) {
    return { tail: "l", nextLead: "l" };
  }

  if (nextLeadIdx === INITIAL_NIEUN || nextLeadIdx === INITIAL_MIEUM) {
    if (VELAR_STOP_FINALS.has(tailIdx)) {
      return { tail: "ng", nextLead: defaultNextLead };
    }
    if (ALVEOLAR_STOP_FINALS.has(tailIdx)) {
      return { tail: "n", nextLead: defaultNextLead };
    }
    if (BILABIAL_STOP_FINALS.has(tailIdx)) {
      return { tail: "m", nextLead: defaultNextLead };
    }
  }

  if (nextLeadIdx === INITIAL_IEUNG) {
    return { tail: FINALS_BEFORE_VOWEL[tailIdx] ?? "", nextLead: "" };
  }

  return { tail: defaultTail, nextLead: defaultNextLead };
}

export function romanizeKoreanSyllable(ch: string): string {
  if (ch.length === 0) {
    return "";
  }
  const normalized = ch.normalize("NFC");
  const cp = normalized.codePointAt(0);
  if (cp !== undefined) {
    const parts = decomposeHangulCodePoint(cp);
    if (parts !== null) {
      const lead = INITIALS[parts.leadIdx] ?? "";
      const vowel = MEDIALS[parts.vowelIdx] ?? "";
      const tail = FINALS[parts.tailIdx] ?? "";
      return `${lead}${vowel}${tail}`;
    }
  }
  return COMPAT_JAMO_MAP[normalized] ?? normalized;
}

export function romanizeKorean(text: string): string {
  if (text.length === 0) {
    return "";
  }
  const normalized = text.normalize("NFC");
  const chars = Array.from(normalized);
  const decomposed: ReadonlyArray<DecomposedHangul | null> = chars.map((ch) => {
    const cp = ch.codePointAt(0);
    return cp !== undefined ? decomposeHangulCodePoint(cp) : null;
  });

  const resolvedLeads: string[] = decomposed.map((parts) =>
    parts !== null ? (INITIALS[parts.leadIdx] ?? "") : ""
  );
  const resolvedTails: string[] = decomposed.map((parts) =>
    parts !== null ? (FINALS[parts.tailIdx] ?? "") : ""
  );

  for (let i = 0; i < decomposed.length - 1; i += 1) {
    const curr = decomposed[i] ?? null;
    const next = decomposed[i + 1] ?? null;
    if (curr === null || next === null) {
      continue;
    }
    const boundary = resolveBoundary(curr.tailIdx, next.leadIdx, next.vowelIdx);
    resolvedTails[i] = boundary.tail;
    resolvedLeads[i + 1] = boundary.nextLead;
  }

  const out: string[] = [];
  for (let i = 0; i < chars.length; i += 1) {
    const ch = chars[i];
    if (ch === undefined) {
      continue;
    }
    const parts = decomposed[i] ?? null;
    if (parts === null) {
      out.push(COMPAT_JAMO_MAP[ch] ?? ch);
      continue;
    }
    const lead = resolvedLeads[i] ?? "";
    const vowel = MEDIALS[parts.vowelIdx] ?? "";
    const tail = resolvedTails[i] ?? "";
    out.push(`${lead}${vowel}${tail}`);
  }

  return out.join("");
}
