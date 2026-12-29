export interface WebExtRegisteredContentScript {
  readonly id: string;
  readonly matches?: readonly string[];
  readonly excludeMatches?: readonly string[];
  readonly js?: readonly string[];
  readonly css?: readonly string[];
  readonly allFrames?: boolean;
  readonly persistAcrossSessions?: boolean;
  readonly runAt?: "document_start" | "document_end" | "document_idle";
}

export interface WebExtContentScriptFilter {
  readonly ids?: readonly string[];
}

export interface WebExtInjectionTarget {
  readonly tabId: number;
  readonly allFrames?: boolean;
  readonly frameIds?: readonly number[];
}

export interface WebExtInjectionResult {
  readonly frameId: number;
  readonly result?: unknown;
  readonly error?: unknown;
}

export interface WebExtTabSendMessageOptions {
  readonly frameId?: number;
}

export interface WebExtScriptingApi {
  executeScript(injection: {
    readonly target: WebExtInjectionTarget;
    readonly files?: readonly string[];
    readonly func?: () => unknown;
    readonly injectImmediately?: boolean;
  }): Promise<readonly WebExtInjectionResult[]>;
  insertCSS(injection: {
    readonly target: WebExtInjectionTarget;
    readonly files?: readonly string[];
    readonly css?: string;
  }): Promise<void>;
  registerContentScripts(
    scripts: readonly WebExtRegisteredContentScript[]
  ): Promise<void>;
  unregisterContentScripts(filter?: WebExtContentScriptFilter): Promise<void>;
  getRegisteredContentScripts(
    filter?: WebExtContentScriptFilter
  ): Promise<readonly WebExtRegisteredContentScript[]>;
}

export type WebExtTabsApi = Omit<typeof browser.tabs, "sendMessage"> & {
  sendMessage(
    tabId: number,
    message: unknown,
    options?: WebExtTabSendMessageOptions
  ): Promise<unknown>;
};

export type WebExtApi = Omit<typeof browser, "scripting" | "tabs"> & {
  readonly scripting: WebExtScriptingApi;
  readonly tabs: WebExtTabsApi;
};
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
