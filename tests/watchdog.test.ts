import { describe, expect, it } from "vitest";
import {
  computeBufferedAheadSec,
  createWatchdogState,
  DEFAULT_WATCHDOG_CONFIG,
  stepWatchdog,
  type PlaybackSample
} from "../src/core/watchdog";

function baseSample(overrides: Partial<PlaybackSample> = {}): PlaybackSample {
  return {
    nowMs: 10_000,
    currentTime: 120,
    duration: 3_600,
    paused: false,
    ended: false,
    readyState: 4,
    networkState: 2,
    bufferedRanges: [{ start: 100, end: 150 }],
    hasError: false,
    userPaused: false,
    enabled: true,
    isBlobSource: true,
    ...overrides
  };
}

describe("watchdog deterministic state machine", () => {
  it("stays silent during healthy playback", () => {
    let state = createWatchdogState();
    for (let sec = 0; sec < 30; sec += 1) {
      const res = stepWatchdog(
        state,
        baseSample({ nowMs: 1_000 * sec, currentTime: 10 + sec })
      );
      expect(res.action.type).toBe("none");
      state = res.state;
    }
    expect(state.recoveriesCount).toBe(0);
    expect(state.tier).toBe(0);
  });

  it("never fights intentional user pause", () => {
    let state = createWatchdogState();
    state = stepWatchdog(state, baseSample({ nowMs: 1_000, currentTime: 40 })).state;
    state = stepWatchdog(state, baseSample({ nowMs: 2_000, currentTime: 41 })).state;

    for (let sec = 3; sec < 120; sec += 1) {
      const res = stepWatchdog(
        state,
        baseSample({
          nowMs: 1_000 * sec,
          currentTime: 41,
          paused: true,
          userPaused: true
        })
      );
      expect(res.action.type).toBe("none");
      state = res.state;
    }
    expect(state.recoveriesCount).toBe(0);
  });

  it("does NOT reset tier when our own micro_seek moves currentTime (regression)", () => {
    let state = createWatchdogState();
    let simulatedVideoTime = 200;

    state = stepWatchdog(state, baseSample({ nowMs: 1_000, currentTime: simulatedVideoTime })).state;
    simulatedVideoTime = 201;
    state = stepWatchdog(state, baseSample({ nowMs: 2_000, currentTime: simulatedVideoTime })).state;

    const actions: string[] = [];
    for (let t = 3_000; t <= 20_000; t += 1_000) {
      const res = stepWatchdog(
        state,
        baseSample({
          nowMs: t,
          currentTime: simulatedVideoTime,
          bufferedRanges: [{ start: 180, end: 201 }],
          isBlobSource: true
        })
      );
      state = res.state;
      if (res.action.type !== "none") {
        actions.push(res.action.type);
        if (res.action.type === "micro_seek" || res.action.type === "rekick_play") {
          simulatedVideoTime = res.action.targetTime;
        }
      }
    }

    expect(actions).toEqual(["micro_seek", "rekick_play", "hard_reload"]);
    expect(state.tier).toBe(3);
  });

  it("uses softReloadVideo at tier 2 for direct non-blob sources", () => {
    let state = createWatchdogState();
    state = stepWatchdog(
      state,
      baseSample({ nowMs: 1_000, currentTime: 100, isBlobSource: false })
    ).state;
    state = stepWatchdog(
      state,
      baseSample({ nowMs: 2_000, currentTime: 101, isBlobSource: false })
    ).state;

    let tier2SoftReload = false;
    for (let t = 3_000; t <= 14_000; t += 1_000) {
      const res = stepWatchdog(
        state,
        baseSample({
          nowMs: t,
          currentTime: 101,
          bufferedRanges: [{ start: 90, end: 101 }],
          isBlobSource: false
        })
      );
      state = res.state;
      if (res.action.type === "rekick_play") {
        tier2SoftReload = res.action.softReloadVideo;
      }
    }
    expect(tier2SoftReload).toBe(true);
  });

  it("steps slightly back inside buffer when bufferedAhead is empty", () => {
    let state = createWatchdogState();
    state = stepWatchdog(state, baseSample({ nowMs: 1_000, currentTime: 50 })).state;
    state = stepWatchdog(state, baseSample({ nowMs: 2_000, currentTime: 51 })).state;
    state = stepWatchdog(
      state,
      baseSample({ nowMs: 3_000, currentTime: 51, bufferedRanges: [{ start: 30, end: 51 }] })
    ).state;
    const nudge = stepWatchdog(
      state,
      baseSample({ nowMs: 8_500, currentTime: 51, bufferedRanges: [{ start: 30, end: 51 }] })
    );
    expect(nudge.action.type).toBe("micro_seek");
    if (nudge.action.type === "micro_seek") {
      expect(nudge.action.targetTime).toBeCloseTo(50.5, 2);
    }
  });

  it("resets tier only after organic progress past recovery baseline", () => {
    let state = createWatchdogState();
    state = stepWatchdog(state, baseSample({ nowMs: 1_000, currentTime: 50 })).state;
    state = stepWatchdog(state, baseSample({ nowMs: 2_000, currentTime: 51 })).state;
    state = stepWatchdog(state, baseSample({ nowMs: 3_000, currentTime: 51 })).state;
    const nudge = stepWatchdog(state, baseSample({ nowMs: 8_500, currentTime: 51 }));
    expect(nudge.action.type).toBe("micro_seek");
    state = nudge.state;
    expect(state.tier).toBe(1);

    const notYetRecovered = stepWatchdog(state, baseSample({ nowMs: 9_500, currentTime: 51.4 }));
    expect(notYetRecovered.state.tier).toBe(1);

    const recovered = stepWatchdog(state, baseSample({ nowMs: 10_500, currentTime: 52.2 }));
    expect(recovered.action.type).toBe("none");
    expect(recovered.state.tier).toBe(0);
    expect(recovered.state.stalledSinceMs).toBeNull();
  });

  it("enforces reload budget to prevent infinite reload loops", () => {
    const now = 500_000;
    let state = createWatchdogState([now - 60_000, now - 30_000, now - 10_000]);
    state = stepWatchdog(state, baseSample({ nowMs: now, currentTime: 88, hasError: true })).state;
    const res = stepWatchdog(
      state,
      baseSample({
        nowMs: now + DEFAULT_WATCHDOG_CONFIG.errorReloadAfterMs,
        currentTime: 88,
        hasError: true
      })
    );
    expect(res.action).toEqual({ type: "budget_exhausted", reloadsInWindow: 3 });
  });

  it("computes buffered ahead seconds accurately", () => {
    expect(
      computeBufferedAheadSec(100, [
        { start: 0, end: 50 },
        { start: 95, end: 118.5 }
      ])
    ).toBeCloseTo(18.5, 2);
    expect(computeBufferedAheadSec(60, [{ start: 0, end: 50 }])).toBe(0);
  });
});
