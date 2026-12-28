export type WebExtApi = typeof browser;
export type WebExtPort = browser.runtime.Port;
export type WebExtMessageSender = browser.runtime.MessageSender;

interface WebExtGlobal {
  readonly browser?: WebExtApi;
  readonly chrome?: WebExtApi;
}

function resolveWebExt(): WebExtApi | undefined {
  const g = globalThis as unknown as WebExtGlobal;
  return g.browser ?? g.chrome;
}

function hasNativeBrowserNamespace(): boolean {
  const g = globalThis as unknown as WebExtGlobal;
  return g.browser !== undefined;
}

export const webext: WebExtApi =
  resolveWebExt() ??
  new Proxy({} as WebExtApi, {
    get(_target, prop) {
      const api = resolveWebExt();
      if (api === undefined) {
        throw new Error(`WebExtension API unavailable when accessing ${String(prop)}`);
      }
      return Reflect.get(api, prop, api);
    }
  });

export function addAsyncMessageListener<TResponse>(
  handler: (
    rawMessage: unknown,
    sender: WebExtMessageSender
  ) => Promise<TResponse> | undefined
): void {
  webext.runtime.onMessage.addListener(
    (
      rawMessage: unknown,
      sender: WebExtMessageSender,
      sendResponse: (response?: unknown) => void
    ): boolean | Promise<TResponse> | undefined => {
      const result = handler(rawMessage, sender);
      if (result === undefined) {
        return undefined;
      }
      if (hasNativeBrowserNamespace()) {
        return result;
      }
      void result.then(
        (value) => {
          sendResponse(value);
        },
        () => {
          sendResponse(undefined);
        }
      );
      return true;
    }
  );
}
