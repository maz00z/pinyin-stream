import {
  CachedCaptionEntrySchema,
  CachedCaptionStoreSchema,
  DEFAULT_SETTINGS,
  ReloadBudgetSchema,
  ResumeRecordSchema,
  ResumeStoreSchema,
  UserSettingsSchema,
  type CachedCaptionEntry,
  type ResumeRecord,
  type UserSettings
} from "../core/schemas";

import { webext } from "../core/webext";

const SETTINGS_KEY = "kkx_settings_v1";
const RESUME_KEY = "kkx_resume_v1";
const RELOAD_BUDGET_KEY = "kkx_reload_budget_v1";
const CAPTION_CACHE_KEY = "kkx_caption_cache_v1";
const MAX_RESUME_ENTRIES = 100;
const MAX_CACHED_CAPTIONS = 15;

export async function loadSettings(): Promise<UserSettings> {
  const raw = await webext.storage.local.get(SETTINGS_KEY);
  const parsed = UserSettingsSchema.safeParse(raw[SETTINGS_KEY]);
  return parsed.success ? parsed.data : DEFAULT_SETTINGS;
}

export async function saveSettings(settings: UserSettings): Promise<void> {
  const validated = UserSettingsSchema.parse(settings);
  await webext.storage.local.set({ [SETTINGS_KEY]: validated });
}

export async function loadResumeRecord(episodeKey: string): Promise<ResumeRecord | null> {
  const raw = await webext.storage.local.get(RESUME_KEY);
  const storeParsed = ResumeStoreSchema.safeParse(raw[RESUME_KEY]);
  if (!storeParsed.success) {
    return null;
  }
  const entry = storeParsed.data[episodeKey];
  return entry ?? null;
}

export async function saveResumeRecord(record: ResumeRecord): Promise<void> {
  const validated = ResumeRecordSchema.parse(record);
  const raw = await webext.storage.local.get(RESUME_KEY);
  const storeParsed = ResumeStoreSchema.safeParse(raw[RESUME_KEY]);
  const store: Record<string, ResumeRecord> = storeParsed.success ? { ...storeParsed.data } : {};
  store[validated.episodeKey] = validated;

  const entries = Object.entries(store);
  if (entries.length > MAX_RESUME_ENTRIES) {
    entries.sort(([, a], [, b]) => b.updatedAtMs - a.updatedAtMs);
    const trimmed = Object.fromEntries(entries.slice(0, MAX_RESUME_ENTRIES));
    await webext.storage.local.set({ [RESUME_KEY]: trimmed });
    return;
  }

  await webext.storage.local.set({ [RESUME_KEY]: store });
}

export async function loadReloadTimestamps(): Promise<readonly number[]> {
  const raw = await webext.storage.local.get(RELOAD_BUDGET_KEY);
  const parsed = ReloadBudgetSchema.safeParse(raw[RELOAD_BUDGET_KEY]);
  return parsed.success ? parsed.data.timestamps : [];
}

export async function saveReloadTimestamps(timestamps: readonly number[]): Promise<void> {
  const validated = ReloadBudgetSchema.parse({ timestamps: [...timestamps] });
  await webext.storage.local.set({ [RELOAD_BUDGET_KEY]: validated });
}

export async function loadCachedCaption(episodeKey: string): Promise<CachedCaptionEntry | null> {
  const raw = await webext.storage.local.get(CAPTION_CACHE_KEY);
  const storeParsed = CachedCaptionStoreSchema.safeParse(raw[CAPTION_CACHE_KEY]);
  if (!storeParsed.success) {
    return null;
  }
  return storeParsed.data[episodeKey] ?? null;
}

export async function saveCachedCaption(entry: CachedCaptionEntry): Promise<void> {
  const validated = CachedCaptionEntrySchema.parse(entry);
  const raw = await webext.storage.local.get(CAPTION_CACHE_KEY);
  const storeParsed = CachedCaptionStoreSchema.safeParse(raw[CAPTION_CACHE_KEY]);
  const store: Record<string, CachedCaptionEntry> = storeParsed.success
    ? { ...storeParsed.data }
    : {};
  store[validated.episodeKey] = validated;

  const entries = Object.entries(store);
  if (entries.length > MAX_CACHED_CAPTIONS) {
    entries.sort(([, a], [, b]) => b.updatedAtMs - a.updatedAtMs);
    const trimmed = Object.fromEntries(entries.slice(0, MAX_CACHED_CAPTIONS));
    await webext.storage.local.set({ [CAPTION_CACHE_KEY]: trimmed });
    return;
  }

  await webext.storage.local.set({ [CAPTION_CACHE_KEY]: store });
}
