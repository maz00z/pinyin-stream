import {
  annotateMandarin,
  containsChinese,
  formatAnnotatedPinyin,
  type AnnotatedToken
} from "../subtitles";
import type { LanguageAnnotator, LanguageInfo } from "./types";

export class MandarinAnnotator implements LanguageAnnotator {
  public readonly info: LanguageInfo = {
    code: "zh",
    label: "Mandarin (zh) — Pinyin + CC-CEDICT",
    shortLabel: "ZH",
    supportsToneColors: true,
    supportsPinyinMode: true,
    supportsOfflineDict: true
  };

  public containsTargetScript(text: string): boolean {
    return containsChinese(text);
  }

  public annotate(text: string): readonly AnnotatedToken[] {
    return annotateMandarin(text);
  }

  public formatReading(text: string): string {
    return formatAnnotatedPinyin(text);
  }
}
