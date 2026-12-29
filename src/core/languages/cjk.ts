import type { AnnotatedToken } from "../subtitles";
import type { LanguageAnnotator, LanguageInfo } from "./types";

const JAPANESE_SCRIPT_RE = /[\u3040-\u30ff\u4e00-\u9fff]/;
const KOREAN_SCRIPT_RE = /[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/;
const CANTONESE_SCRIPT_RE = /[\u4e00-\u9fff]/;

function annotateByTargetScript(
  text: string,
  scriptCharRe: RegExp
): readonly AnnotatedToken[] {
  if (text.trim().length === 0) {
    return [];
  }
  const tokens: AnnotatedToken[] = [];
  let nonTargetBuf = "";

  const flushNonTarget = (): void => {
    if (nonTargetBuf.length > 0) {
      tokens.push({
        origin: nonTargetBuf,
        pinyin: "",
        tone: 5,
        isZh: false
      });
      nonTargetBuf = "";
    }
  };

  for (const ch of Array.from(text)) {
    if (scriptCharRe.test(ch)) {
      flushNonTarget();
      tokens.push({
        origin: ch,
        pinyin: "",
        tone: 5,
        isZh: true
      });
    } else {
      nonTargetBuf += ch;
    }
  }
  flushNonTarget();
  return tokens;
}

export class JapaneseAnnotator implements LanguageAnnotator {
  public readonly info: LanguageInfo = {
    code: "ja",
    label: "Japanese (ja) — Beta ASR + Karaoke",
    shortLabel: "JA",
    supportsToneColors: false,
    supportsPinyinMode: false,
    supportsOfflineDict: false
  };

  public containsTargetScript(text: string): boolean {
    return JAPANESE_SCRIPT_RE.test(text);
  }

  public annotate(text: string): readonly AnnotatedToken[] {
    return annotateByTargetScript(text, JAPANESE_SCRIPT_RE);
  }

  public formatReading(_text: string): string {
    return "";
  }
}

export class KoreanAnnotator implements LanguageAnnotator {
  public readonly info: LanguageInfo = {
    code: "ko",
    label: "Korean (ko) — Beta ASR + Karaoke",
    shortLabel: "KO",
    supportsToneColors: false,
    supportsPinyinMode: false,
    supportsOfflineDict: false
  };

  public containsTargetScript(text: string): boolean {
    return KOREAN_SCRIPT_RE.test(text);
  }

  public annotate(text: string): readonly AnnotatedToken[] {
    return annotateByTargetScript(text, KOREAN_SCRIPT_RE);
  }

  public formatReading(_text: string): string {
    return "";
  }
}

export class CantoneseAnnotator implements LanguageAnnotator {
  public readonly info: LanguageInfo = {
    code: "yue",
    label: "Cantonese (yue) — Beta ASR + Karaoke",
    shortLabel: "YUE",
    supportsToneColors: false,
    supportsPinyinMode: false,
    supportsOfflineDict: false
  };

  public containsTargetScript(text: string): boolean {
    return CANTONESE_SCRIPT_RE.test(text);
  }

  public annotate(text: string): readonly AnnotatedToken[] {
    return annotateByTargetScript(text, CANTONESE_SCRIPT_RE);
  }

  public formatReading(_text: string): string {
    return "";
  }
}
