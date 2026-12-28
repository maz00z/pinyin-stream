interface HlsLikeInstance {
  recoverMediaError?: () => void;
  startLoad?: (startPosition?: number) => void;
}

interface HlsLikeConstructor {
  new (config?: Record<string, unknown>): HlsLikeInstance;
  version?: string;
}

function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isHlsConstructor(value: unknown): value is HlsLikeConstructor {
  return typeof value === "function";
}

function isHlsInstance(value: unknown): value is HlsLikeInstance {
  return typeof value === "object" && value !== null;
}

(function installHlsBufferTuner(): void {
  const globalTarget: Record<string, unknown> = window as unknown as Record<string, unknown>;
  if (globalTarget["__kkxHlsHooked"] === true) {
    return;
  }
  globalTarget["__kkxHlsHooked"] = true;

  let activeInstance: HlsLikeInstance | null = null;
  let hookedCount = 0;

  const TUNED_HLS_DEFAULTS: Record<string, unknown> = {
    maxBufferLength: 60,
    maxMaxBufferLength: 120,
    maxBufferHole: 0.8,
    backBufferLength: 30,
    lowLatencyMode: false,
    fragLoadingMaxRetry: 12,
    manifestLoadingMaxRetry: 8,
    levelLoadingMaxRetry: 8,
    fragLoadingTimeOut: 30_000,
    fragLoadingRetryDelay: 1_000,
    fragLoadingMaxRetryTimeout: 16_000
  };

  function wrapHlsConstructor(OriginalHls: HlsLikeConstructor): HlsLikeConstructor {
    return new Proxy(OriginalHls, {
      construct(target, argArray, newTarget) {
        const firstArg: unknown = argArray[0];
        const userConfig: Record<string, unknown> = isObjectRecord(firstArg) ? firstArg : {};
        const userMaxBuf = Number(userConfig["maxBufferLength"] ?? 0);
        const userMaxMaxBuf = Number(userConfig["maxMaxBufferLength"] ?? 0);
        const userFragRetry = Number(userConfig["fragLoadingMaxRetry"] ?? 0);

        const mergedConfig: Record<string, unknown> = {
          ...TUNED_HLS_DEFAULTS,
          ...userConfig,
          maxBufferLength: Math.max(Number.isFinite(userMaxBuf) ? userMaxBuf : 0, 60),
          maxMaxBufferLength: Math.max(Number.isFinite(userMaxMaxBuf) ? userMaxMaxBuf : 0, 120),
          fragLoadingMaxRetry: Math.max(Number.isFinite(userFragRetry) ? userFragRetry : 0, 12)
        };
        const nextArgs = [mergedConfig, ...argArray.slice(1)];
        const created: unknown = Reflect.construct(target, nextArgs, newTarget);
        if (isHlsInstance(created)) {
          activeInstance = created;
        }
        hookedCount += 1;
        window.postMessage(
          {
            source: "kkx-hls-hook",
            type: "hls_created",
            version: target.version ?? null,
            hookedCount
          },
          window.location.origin
        );
        return created as object;
      }
    });
  }

  const initialHls = globalTarget["Hls"];
  let currentValue: unknown = isHlsConstructor(initialHls)
    ? wrapHlsConstructor(initialHls)
    : initialHls;

  Object.defineProperty(window, "Hls", {
    configurable: true,
    enumerable: true,
    get() {
      return currentValue;
    },
    set(nextVal: unknown) {
      currentValue = isHlsConstructor(nextVal) ? wrapHlsConstructor(nextVal) : nextVal;
    }
  });

  window.addEventListener("kkx:hls-recover", () => {
    if (!activeInstance) {
      return;
    }
    try {
      activeInstance.recoverMediaError?.();
      activeInstance.startLoad?.();
      window.postMessage(
        { source: "kkx-hls-hook", type: "hls_recovered" },
        window.location.origin
      );
    } catch {
      return;
    }
  });
})();
