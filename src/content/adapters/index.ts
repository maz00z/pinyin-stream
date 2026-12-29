import { GenericSiteAdapter } from "./generic";
import { KisskhSiteAdapter } from "./kisskh";
import { NetflixSiteAdapter } from "./netflix";
import type { SiteAdapter } from "./types";
import { YouTubeSiteAdapter } from "./youtube";

export { GenericSiteAdapter } from "./generic";
export { queryAllDeep } from "./helpers";
export { KisskhSiteAdapter, isKisskhHostname } from "./kisskh";
export { NetflixSiteAdapter } from "./netflix";
export type { EpisodeInfo, LayoutApplyResult, SiteAdapter } from "./types";
export { YouTubeSiteAdapter } from "./youtube";

const ADAPTERS: readonly SiteAdapter[] = [
  new KisskhSiteAdapter(),
  new YouTubeSiteAdapter(),
  new NetflixSiteAdapter(),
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
