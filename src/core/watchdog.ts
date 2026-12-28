export interface BufferedRange {
  readonly start: number;
  readonly end: number;
}

export interface PlaybackSample {
  readonly nowMs: number;
  readonly currentTime: number;
  readonly duration: number;
  readonly paused: boolean;
  readonly ended: boolean;
  readonly readyState: number;
  readonly networkState: number;
  readonly bufferedRanges: readonly BufferedRange[];
  readonly hasError: boolean;
  readonly userPaused: boolean;
  readonly enabled: boolean;
  readonly isBlobSource?: boolean;
}

export interface WatchdogConfig {
  readonly nudgeAfterMs: number;
  readonly tier2AfterMs: number;
  readonly hardReloadAfterMs: number;
  readonly errorReloadAfterMs: number;
  readonly maxHardReloadsPerWindow: number;
  readonly reloadWindowMs: number;
  readonly minProgressEpsilonSec: number;
  readonly recoveryConfirmDeltaSec: number;
}

export const DEFAULT_WATCHDOG_CONFIG: WatchdogConfig = {
  nudgeAfterMs: 5_000,
  tier2AfterMs: 10_000,
  hardReloadAfterMs: 15_000,
  errorReloadAfterMs: 3_000,
  maxHardReloadsPerWindow: 3,
  reloadWindowMs: 300_000,
  minProgressEpsilonSec: 0.08,
  recoveryConfirmDeltaSec: 0.65
};

export interface WatchdogState {
  readonly lastTime: number;
  readonly lastProgressMs: number | null;
  readonly stalledSinceMs: number | null;
  readonly tier: 0 | 1 | 2 | 3;
  readonly recoveryBaselineTime: number | null;
  readonly wasPlaying: boolean;
  readonly recoveriesCount: number;
  readonly hardReloadTimestamps: readonly number[];
}

export type WatchdogAction =
  | { readonly type: "none" }
  | { readonly type: "micro_seek"; readonly targetTime: number; readonly attempt: 1 }
  | {
      readonly type: "rekick_play";
      readonly targetTime: number;
      readonly softReloadVideo: boolean;
      readonly attempt: 2;
    }
  | { readonly type: "hard_reload"; readonly resumeTime: number }
  | { readonly type: "budget_exhausted"; readonly reloadsInWindow: number };

export interface WatchdogStepResult {
  readonly state: WatchdogState;
  readonly action: WatchdogAction;
}

export function createWatchdogState(hardReloadTimestamps: readonly number[] = []): WatchdogState {
  return {
    lastTime: 0,
    lastProgressMs: null,
    stalledSinceMs: null,
    tier: 0,
    recoveryBaselineTime: null,
    wasPlaying: false,
    recoveriesCount: 0,
    hardReloadTimestamps
  };
}

export function pruneReloadTimestamps(
  timestamps: readonly number[],
  nowMs: number,
  windowMs: number
): readonly number[] {
  return timestamps.filter((ts) => nowMs >= ts && nowMs - ts <= windowMs);
}

export function computeBufferedAheadSec(
  currentTime: number,
  ranges: readonly BufferedRange[]
): number {
  for (const range of ranges) {
    if (currentTime >= range.start - 0.1 && currentTime <= range.end) {
      return Math.max(0, range.end - currentTime);
    }
  }
  return 0;
}

export function computeRecoverySeekTarget(
  currentTime: number,
  duration: number,
  ranges: readonly BufferedRange[],
  fallbackDeltaSec: number,
  maxGapJumpSec: number
): number {
  const maxSafeTime = duration > 1 ? Math.max(0, duration - 0.5) : Number.POSITIVE_INFINITY;
  for (const range of ranges) {
    if (range.start > currentTime && range.start - currentTime <= maxGapJumpSec) {
      return Math.min(range.start + 0.15, maxSafeTime);
    }
  }

  const ahead = computeBufferedAheadSec(currentTime, ranges);
  if (ahead >= 0.4) {
    return Math.min(Math.max(0, currentTime + fallbackDeltaSec), maxSafeTime);
  }

  // When buffer ahead is empty, stepping slightly back inside an existing buffered range
  // forces HLS.js / Firefox MSE pipelines to re-evaluate and re-fetch the next segment
  // instead of seeking past the buffered edge into empty data.
  for (const range of ranges) {
    if (currentTime >= range.start && currentTime <= range.end + 0.25) {
      const backStep = Math.max(range.start, currentTime - 0.5);
      if (currentTime - backStep >= 0.15) {
        return backStep;
      }
    }
  }

  return Math.min(Math.max(0, currentTime + fallbackDeltaSec), maxSafeTime);
}

export function stepWatchdog(
  state: WatchdogState,
  sample: PlaybackSample,
  config: WatchdogConfig = DEFAULT_WATCHDOG_CONFIG
): WatchdogStepResult {
  const prunedReloads = pruneReloadTimestamps(
    state.hardReloadTimestamps,
    sample.nowMs,
    config.reloadWindowMs
  );

  if (!sample.enabled || sample.ended || sample.userPaused) {
    return {
      state: {
        ...state,
        lastTime: sample.currentTime,
        stalledSinceMs: null,
        tier: 0,
        recoveryBaselineTime: null,
        hardReloadTimestamps: prunedReloads
      },
      action: { type: "none" }
    };
  }

  const organicProgress =
    !sample.paused &&
    !sample.hasError &&
    (state.recoveryBaselineTime !== null
      ? sample.currentTime >= state.recoveryBaselineTime + config.recoveryConfirmDeltaSec
      : sample.currentTime - state.lastTime >= config.minProgressEpsilonSec);

  if (organicProgress) {
    return {
      state: {
        ...state,
        lastTime: sample.currentTime,
        lastProgressMs: sample.nowMs,
        stalledSinceMs: null,
        tier: 0,
        recoveryBaselineTime: null,
        wasPlaying: true,
        hardReloadTimestamps: prunedReloads
      },
      action: { type: "none" }
    };
  }

  const activePlaybackExpected =
    !sample.paused || sample.hasError || (state.wasPlaying && sample.currentTime > 0);

  if (!activePlaybackExpected) {
    return {
      state: {
        ...state,
        lastTime: sample.currentTime,
        stalledSinceMs: null,
        tier: 0,
        recoveryBaselineTime: null,
        hardReloadTimestamps: prunedReloads
      },
      action: { type: "none" }
    };
  }

  const stalledSinceMs = state.stalledSinceMs ?? sample.nowMs;
  const stalledMs = Math.max(0, sample.nowMs - stalledSinceMs);

  const shouldErrorReload =
    sample.hasError && stalledMs >= config.errorReloadAfterMs && state.tier < 3;
  const shouldHardReload = stalledMs >= config.hardReloadAfterMs && state.tier < 3;

  if (shouldErrorReload || shouldHardReload) {
    if (prunedReloads.length >= config.maxHardReloadsPerWindow) {
      return {
        state: {
          ...state,
          stalledSinceMs,
          tier: 3,
          hardReloadTimestamps: prunedReloads
        },
        action: { type: "budget_exhausted", reloadsInWindow: prunedReloads.length }
      };
    }

    return {
      state: {
        ...state,
        stalledSinceMs,
        tier: 3,
        recoveriesCount: state.recoveriesCount + 1,
        hardReloadTimestamps: [...prunedReloads, sample.nowMs]
      },
      action: { type: "hard_reload", resumeTime: sample.currentTime }
    };
  }

  if (stalledMs >= config.tier2AfterMs && state.tier < 2) {
    const softReloadVideo = sample.isBlobSource === false;
    const targetTime = softReloadVideo
      ? sample.currentTime
      : computeRecoverySeekTarget(
          sample.currentTime,
          sample.duration,
          sample.bufferedRanges,
          1.2,
          10.0
        );
    const baseline = Math.max(sample.currentTime, targetTime);
    return {
      state: {
        ...state,
        lastTime: targetTime,
        stalledSinceMs,
        tier: 2,
        recoveryBaselineTime: baseline,
        recoveriesCount: state.recoveriesCount + 1,
        hardReloadTimestamps: prunedReloads
      },
      action: { type: "rekick_play", targetTime, softReloadVideo, attempt: 2 }
    };
  }

  if (stalledMs >= config.nudgeAfterMs && state.tier < 1) {
    const targetTime = computeRecoverySeekTarget(
      sample.currentTime,
      sample.duration,
      sample.bufferedRanges,
      0.35,
      4.0
    );
    const baseline = Math.max(sample.currentTime, targetTime);
    return {
      state: {
        ...state,
        lastTime: targetTime,
        stalledSinceMs,
        tier: 1,
        recoveryBaselineTime: baseline,
        recoveriesCount: state.recoveriesCount + 1,
        hardReloadTimestamps: prunedReloads
      },
      action: { type: "micro_seek", targetTime, attempt: 1 }
    };
  }

  return {
    state: {
      ...state,
      stalledSinceMs,
      hardReloadTimestamps: prunedReloads
    },
    action: { type: "none" }
  };
}
