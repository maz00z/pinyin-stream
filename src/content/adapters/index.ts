import { GenericSiteAdapter } from "./generic";
import { KisskhSiteAdapter } from "./kisskh";
import type { SiteAdapter } from "./types";

export { GenericSiteAdapter } from "./generic";
export { KisskhSiteAdapter, isKisskhHostname } from "./kisskh";
export type { EpisodeInfo, LayoutApplyResult, SiteAdapter } from "./types";

const ADAPTERS: readonly SiteAdapter[] = [
  new KisskhSiteAdapter(),
  new GenericSiteAdapter()
];

const FALLBACK_ADAPTER = new GenericSiteAdapter();

export function resolveSiteAdapter(url: URL): SiteAdapter {
  for (const adapter of ADAPTERS) {
    if (adapter.matches(url)) {
      return adapter;
    }
  }
  return FALLBACK_ADAPTER;
}
