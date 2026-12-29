import type { TargetLanguage } from "../schemas";
import type { AnnotatedToken } from "../subtitles";

export type { TargetLanguage };

export interface LanguageInfo {
  readonly code: TargetLanguage;
  readonly label: string;
  readonly shortLabel: string;
  readonly supportsToneColors: boolean;
  readonly supportsPinyinMode: boolean;
  readonly supportsOfflineDict: boolean;
}

export interface LanguageAnnotator {
  readonly info: LanguageInfo;
  containsTargetScript(text: string): boolean;
  annotate(text: string): readonly AnnotatedToken[];
  formatReading(text: string): string;
}
