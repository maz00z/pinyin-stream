import fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  DEFAULT_SIDECAR_URL,
  DEFAULT_SIDECAR_WS_URL,
  normalizeSidecarUrls
} from "../src/core/schemas";
import { findActiveCueWithLinger, type SubtitleCue } from "../src/core/subtitles";
import {
  createWatchdogState,
  DEFAULT_WATCHDOG_CONFIG,
  stepWatchdog,
  type BufferedRange,
  type PlaybackSample,
  type WatchdogConfig
} from "../src/core/watchdog";

interface WatchdogTickSpec {
  readonly dtMs: number;
  readonly kind: "advance" | "stall" | "seek" | "user_pause" | "error" | "ended" | "disabled";
  readonly deltaSec: number;
  readonly seekSec: number;
  readonly paused: boolean;
  readonly isBlobSource: boolean;
  readonly bufferedAheadSec: number;
}

const watchdogTickArb: fc.Arbitrary<WatchdogTickSpec> = fc.record({
  dtMs: fc.integer({ min: 100, max: 12_000 }),
  kind: fc.constantFrom(
    "advance" as const,
    "stall" as const,
    "seek" as const,
    "user_pause" as const,
    "error" as const,
    "ended" as const,
    "disabled" as const
  ),
  deltaSec: fc.double({ min: 0.1, max: 5, noNaN: true, noDefaultInfinity: true }),
  seekSec: fc.double({ min: 0, max: 3_500, noNaN: true, noDefaultInfinity: true }),
  paused: fc.boolean(),
  isBlobSource: fc.boolean(),
  bufferedAheadSec: fc.double({ min: 0, max: 60, noNaN: true, noDefaultInfinity: true })
});

const sortedNonOverlappingCuesArb: fc.Arbitrary<readonly SubtitleCue[]> = fc
  .array(
    fc.record({
      gapMs: fc.integer({ min: 10, max: 5_000 }),
      durMs: fc.integer({ min: 100, max: 6_000 })
    }),
    { minLength: 0, maxLength: 40 }
  )
  .map((specs) => {
    const cues: SubtitleCue[] = [];
    let cursorMs = 0;
    for (let i = 0; i < specs.length; i += 1) {
      const spec = specs[i];
      if (!spec) {
        continue;
      }
      cursorMs += spec.gapMs;
      const startSec = cursorMs / 1_000;
      cursorMs += spec.durMs;
      const endSec = cursorMs / 1_000;
      cues.push({
        startSec,
        endSec,
        text: `句${i}`
      });
    }
    return cues;
  });

const ipv4OctetArb = fc.integer({ min: 0, max: 255 });
const ipv4Arb = fc
  .tuple(
    fc.integer({ min: 1, max: 223 }),
    ipv4OctetArb,
    ipv4OctetArb,
    fc.integer({ min: 1, max: 254 })
  )
  .map(([a, b, c, d]) => `${a}.${b}.${c}.${d}`);

const dnsLabelArb = fc.stringMatching(/^[a-z][a-z0-9-]{0,10}[a-z0-9]$/);
const hostnameArb = fc.oneof(
  ipv4Arb,
  fc.constant("localhost"),
  dnsLabelArb,
  fc.tuple(dnsLabelArb, dnsLabelArb).map(([a, b]) => `${a}.${b}.local`),
  fc.tuple(dnsLabelArb, dnsLabelArb).map(([a, b]) => `${a}.${b}.ts.net`)
);

describe("property-based / mini-DST invariants", () => {
  it("stepWatchdog enforces reload budget, user-pause safety, and monotonic stall tiers", () => {
    fc.assert(
      fc.property(
        fc.integer({ min: 1, max: 5 }),
        fc.array(watchdogTickArb, { minLength: 1, maxLength: 80 }),
        (maxHardReloadsPerWindow, ticks) => {
          const config: WatchdogConfig = {
            ...DEFAULT_WATCHDOG_CONFIG,
            maxHardReloadsPerWindow
          };
          let state = createWatchdogState();
          let nowMs = 1_000;
          let currentTime = 0;
          const duration = 3_600;

          for (const tick of ticks) {
            nowMs += tick.dtMs;
            if (tick.kind === "advance") {
              currentTime = Math.min(duration - 1, currentTime + tick.deltaSec);
            } else if (tick.kind === "seek") {
              currentTime = tick.seekSec;
            }

            const bufferedRanges: readonly BufferedRange[] =
              tick.bufferedAheadSec > 0
                ? [
                    {
                      start: Math.max(0, currentTime - 5),
                      end: Math.min(duration, currentTime + tick.bufferedAheadSec)
                    }
                  ]
                : [];

            const sample: PlaybackSample = {
              nowMs,
              currentTime,
              duration,
              paused:
                tick.kind === "advance"
                  ? false
                  : tick.kind === "user_pause"
                    ? true
                    : tick.paused,
              ended: tick.kind === "ended",
              readyState: tick.kind === "stall" ? 2 : 4,
              networkState: 2,
              bufferedRanges,
              hasError: tick.kind === "error",
              userPaused: tick.kind === "user_pause",
              enabled: tick.kind !== "disabled",
              isBlobSource: tick.isBlobSource
            };

            const prevState = state;
            const res = stepWatchdog(prevState, sample, config);
            state = res.state;

            expect(state.hardReloadTimestamps.length).toBeLessThanOrEqual(
              config.maxHardReloadsPerWindow
            );
            expect(state.tier).toBeGreaterThanOrEqual(0);
            expect(state.tier).toBeLessThanOrEqual(3);
            expect(state.recoveriesCount).toBeGreaterThanOrEqual(prevState.recoveriesCount);

            if (sample.userPaused) {
              expect(res.action.type).toBe("none");
            }

            if (
              prevState.stalledSinceMs !== null &&
              state.stalledSinceMs === prevState.stalledSinceMs
            ) {
              expect(state.tier).toBeGreaterThanOrEqual(prevState.tier);
            }

            if (res.action.type === "micro_seek" || res.action.type === "rekick_play") {
              currentTime = res.action.targetTime;
            }
          }
        }
      ),
      { numRuns: 200 }
    );
  });

  it("findActiveCueWithLinger returns exact hits and non-overlapping linger hits", () => {
    fc.assert(
      fc.property(
        sortedNonOverlappingCuesArb,
        fc.double({ min: -10, max: 300, noNaN: true, noDefaultInfinity: true }),
        fc.double({ min: -30, max: 30, noNaN: true, noDefaultInfinity: true }),
        fc.double({ min: 0, max: 3, noNaN: true, noDefaultInfinity: true }),
        (cues, currentTimeSec, offsetSec, lingerSec) => {
          const target = currentTimeSec - offsetSec;
          const result = findActiveCueWithLinger(cues, currentTimeSec, offsetSec, lingerSec);
          const exactHit =
            cues.find((cue) => target >= cue.startSec && target <= cue.endSec) ?? null;

          if (exactHit !== null) {
            expect(result).toEqual(exactHit);
            return;
          }

          if (result !== null) {
            expect(lingerSec).toBeGreaterThan(0);
            expect(result.endSec).toBeLessThan(target);
            expect(target - result.endSec).toBeLessThanOrEqual(lingerSec);

            const laterActive = cues.some(
              (cue) => target >= cue.startSec && target <= cue.endSec
            );
            expect(laterActive).toBe(false);

            const laterStarted = cues.some(
              (cue) => cue.startSec > result.startSec && cue.startSec <= target
            );
            expect(laterStarted).toBe(false);
          } else {
            const preceding = [...cues].reverse().find((cue) => cue.startSec <= target);
            if (preceding && lingerSec > 0) {
              expect(target - preceding.endSec).toBeGreaterThan(lingerSec);
            }
          }
        }
      ),
      { numRuns: 300 }
    );

    fc.assert(
      fc.property(
        sortedNonOverlappingCuesArb.filter((cues) => cues.length > 0),
        fc.double({ min: 0, max: 1, noNaN: true, noDefaultInfinity: true }),
        fc.integer({ min: -30, max: 30 }),
        fc.double({ min: 0, max: 2, noNaN: true, noDefaultInfinity: true }),
        fc.nat(),
        (cues, fraction, offsetSec, lingerSec, rawIdx) => {
          const cue = cues[rawIdx % cues.length];
          if (!cue) {
            return;
          }
          const exactTarget = cue.startSec + fraction * (cue.endSec - cue.startSec);
          const currentTimeSec = exactTarget + offsetSec;
          const resolvedTarget = currentTimeSec - offsetSec;
          if (resolvedTarget < cue.startSec || resolvedTarget > cue.endSec) {
            return;
          }
          const result = findActiveCueWithLinger(cues, currentTimeSec, offsetSec, lingerSec);
          expect(result).toEqual(cue);
        }
      ),
      { numRuns: 250 }
    );
  });

  it("normalizeSidecarUrls always produces valid paired http(s)/ws(s) URLs with no trailing slash", () => {
    fc.assert(
      fc.property(fc.string(), (raw) => {
        const res = normalizeSidecarUrls(raw);
        expect(res.httpBaseUrl).toMatch(/^https?:\/\/.+/);
        expect(res.wsUrl).toMatch(/^wss?:\/\/.+/);
        expect(res.httpBaseUrl.endsWith("/")).toBe(false);
        expect(res.wsUrl.endsWith("/")).toBe(false);

        const httpParsed = new URL(res.httpBaseUrl);
        const wsParsed = new URL(res.wsUrl);
        expect(httpParsed.protocol === "https:").toBe(wsParsed.protocol === "wss:");
        expect(res.httpBaseUrl.replace(/^https?:/, "")).toBe(
          res.wsUrl.replace(/^wss?:/, "")
        );

        expect(normalizeSidecarUrls(res.httpBaseUrl)).toEqual(res);
        expect(normalizeSidecarUrls(res.wsUrl)).toEqual(res);
      }),
      { numRuns: 400 }
    );

    fc.assert(
      fc.property(
        fc.constantFrom("", "http://", "https://", "ws://", "wss://"),
        hostnameArb,
        fc.option(fc.integer({ min: 1, max: 65_535 }), { nil: null }),
        fc.constantFrom("", "/", "///", "/asr", "/asr/"),
        (scheme, host, port, suffix) => {
          const portPart = port !== null ? `:${port}` : "";
          const input = `${scheme}${host}${portPart}${suffix}`;
          const res = normalizeSidecarUrls(input);
          const expectSecure = scheme === "https://" || scheme === "wss://";
          const expectedHttpProto = expectSecure ? "https:" : "http:";
          const expectedWsProto = expectSecure ? "wss:" : "ws:";
          const expectedPath = suffix.replace(/\/+$/, "");

          const defaultPort = expectSecure ? 443 : 80;
          const expectedPortPart =
            port !== null && port !== defaultPort ? `:${port}` : "";
          const expectedHost = new URL(`${expectedHttpProto}//${host}${expectedPortPart}`).host;

          expect(res.httpBaseUrl).toBe(`${expectedHttpProto}//${expectedHost}${expectedPath}`);
          expect(res.wsUrl).toBe(`${expectedWsProto}//${expectedHost}${expectedPath}`);
          expect(res.httpBaseUrl.endsWith("/")).toBe(false);
          expect(res.wsUrl.endsWith("/")).toBe(false);
        }
      ),
      { numRuns: 300 }
    );

    expect(normalizeSidecarUrls("")).toEqual({
      httpBaseUrl: DEFAULT_SIDECAR_URL,
      wsUrl: DEFAULT_SIDECAR_WS_URL
    });
    expect(normalizeSidecarUrls("ftp://192.168.1.5:8766")).toEqual({
      httpBaseUrl: DEFAULT_SIDECAR_URL,
      wsUrl: DEFAULT_SIDECAR_WS_URL
    });
  });
});
