const HANGUL_BASE = 0xac00;
const HANGUL_END = 0xd7a3;
const MEDIAL_COUNT = 21;
const FINAL_COUNT = 28;
const INITIAL_NIEUN_INDEX = 2;
const INITIAL_RIEUL_INDEX = 5;
const SILENT_INITIAL_INDEX = 11;
const FINAL_NIEUN_INDEX = 4;
const FINAL_RIEUL_INDEX = 8;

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

export function romanizeKoreanSyllable(ch: string): string {
  if (ch.length === 0) {
    return "";
  }
  const cp = ch.codePointAt(0);
  if (cp !== undefined) {
    const parts = decomposeHangulCodePoint(cp);
    if (parts !== null) {
      const lead = INITIALS[parts.leadIdx] ?? "";
      const vowel = MEDIALS[parts.vowelIdx] ?? "";
      const tail = FINALS[parts.tailIdx] ?? "";
      return `${lead}${vowel}${tail}`;
    }
  }
  return COMPAT_JAMO_MAP[ch] ?? ch;
}

export function romanizeKorean(text: string): string {
  if (text.length === 0) {
    return "";
  }
  const chars = Array.from(text);
  const decomposed: ReadonlyArray<DecomposedHangul | null> = chars.map((ch) => {
    const cp = ch.codePointAt(0);
    return cp !== undefined ? decomposeHangulCodePoint(cp) : null;
  });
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

    const prevParts = i > 0 ? (decomposed[i - 1] ?? null) : null;
    const nextParts = decomposed[i + 1] ?? null;

    const leadAssimilatesToLiquid =
      prevParts !== null &&
      ((prevParts.tailIdx === FINAL_RIEUL_INDEX &&
        (parts.leadIdx === INITIAL_RIEUL_INDEX || parts.leadIdx === INITIAL_NIEUN_INDEX)) ||
        (prevParts.tailIdx === FINAL_NIEUN_INDEX && parts.leadIdx === INITIAL_RIEUL_INDEX));

    const tailAssimilatesToLiquid =
      parts.tailIdx === FINAL_NIEUN_INDEX &&
      nextParts !== null &&
      nextParts.leadIdx === INITIAL_RIEUL_INDEX;

    const liaisesToVowel =
      parts.tailIdx > 0 && nextParts !== null && nextParts.leadIdx === SILENT_INITIAL_INDEX;

    const lead = leadAssimilatesToLiquid ? "l" : (INITIALS[parts.leadIdx] ?? "");
    const vowel = MEDIALS[parts.vowelIdx] ?? "";
    const tail = tailAssimilatesToLiquid
      ? "l"
      : liaisesToVowel
        ? (FINALS_BEFORE_VOWEL[parts.tailIdx] ?? "")
        : (FINALS[parts.tailIdx] ?? "");
    out.push(`${lead}${vowel}${tail}`);
  }

  return out.join("");
}
