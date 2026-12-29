import { CantoneseAnnotator, JapaneseAnnotator, KoreanAnnotator } from "./cjk";
import { MandarinAnnotator } from "./mandarin";
import type { LanguageAnnotator, LanguageInfo, TargetLanguage } from "./types";

const ANNOTATORS: Readonly<Record<TargetLanguage, LanguageAnnotator>> = {
  zh: new MandarinAnnotator(),
  ja: new JapaneseAnnotator(),
  ko: new KoreanAnnotator(),
  yue: new CantoneseAnnotator()
};

export const TARGET_LANGUAGES: readonly LanguageInfo[] = [
  ANNOTATORS.zh.info,
  ANNOTATORS.ja.info,
  ANNOTATORS.ko.info,
  ANNOTATORS.yue.info
];

export function resolveLanguageAnnotator(lang: TargetLanguage): LanguageAnnotator {
  return ANNOTATORS[lang];
}

export { CantoneseAnnotator, JapaneseAnnotator, KoreanAnnotator, MandarinAnnotator };
export type { LanguageAnnotator, LanguageInfo, TargetLanguage };
