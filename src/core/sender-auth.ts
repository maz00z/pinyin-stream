import type { WebExtMessageSender } from "./webext";

const EXTENSION_URL_PREFIX_RE = /^(?:chrome|moz)-extension:\/\/[^/]+\//i;

export function isExtensionPageSender(
  sender: WebExtMessageSender,
  extensionBaseUrl: string,
  extensionId?: string | undefined
): boolean {
  if (!EXTENSION_URL_PREFIX_RE.test(extensionBaseUrl)) {
    return false;
  }
  const senderUrl = sender.url;
  if (typeof senderUrl !== "string" || !senderUrl.startsWith(extensionBaseUrl)) {
    return false;
  }
  if (extensionId !== undefined && sender.id !== undefined && sender.id !== extensionId) {
    return false;
  }
  return true;
}

export function isActiveTabSender(sender: WebExtMessageSender): boolean {
  return sender.tab?.active === true;
}
