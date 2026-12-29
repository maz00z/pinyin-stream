export const TARGET_PCM_SAMPLE_RATE = 16_000;
export const TARGET_PCM_FRAME_SAMPLES = 4_000;

interface CapturableVideoElement extends HTMLVideoElement {
  captureStream?: () => MediaStream;
  mozCaptureStream?: () => MediaStream;
}

interface WindowWithWebkitAudio extends Window {
  webkitAudioContext?: typeof AudioContext;
}

export type TabAudioStartResult =
  | { readonly ok: true }
  | { readonly ok: false; readonly reason: string };

export interface TabAudioStreamerCallbacks {
  readonly onPcmFrame: (pcmBase64: string) => void;
  readonly onAutoStop?: (reason: string) => void;
}

function floatSampleToInt16(sample: number): number {
  if (!Number.isFinite(sample)) {
    return 0;
  }
  const clamped = Math.max(-1, Math.min(1, sample));
  return clamped < 0 ? Math.round(clamped * 0x8000) : Math.round(clamped * 0x7fff);
}

export function downsampleFloat32ToInt16Pcm(
  input: Float32Array,
  inputSampleRate: number,
  targetSampleRate = TARGET_PCM_SAMPLE_RATE
): Int16Array {
  if (
    input.length === 0 ||
    !Number.isFinite(inputSampleRate) ||
    inputSampleRate <= 0 ||
    !Number.isFinite(targetSampleRate) ||
    targetSampleRate <= 0
  ) {
    return new Int16Array(0);
  }

  if (inputSampleRate === targetSampleRate) {
    const direct = new Int16Array(input.length);
    for (let i = 0; i < input.length; i += 1) {
      direct[i] = floatSampleToInt16(input[i] ?? 0);
    }
    return direct;
  }

  const ratio = inputSampleRate / targetSampleRate;
  const outLen = Math.floor(input.length / ratio);
  if (outLen <= 0) {
    return new Int16Array(0);
  }

  const output = new Int16Array(outLen);

  if (inputSampleRate > targetSampleRate) {
    for (let i = 0; i < outLen; i += 1) {
      const start = Math.floor(i * ratio);
      const end = Math.min(input.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
      let sum = 0;
      let count = 0;
      for (let j = start; j < end; j += 1) {
        const val = input[j];
        if (val !== undefined && Number.isFinite(val)) {
          sum += val;
          count += 1;
        }
      }
      output[i] = count > 0 ? floatSampleToInt16(sum / count) : 0;
    }
    return output;
  }

  for (let i = 0; i < outLen; i += 1) {
    const pos = i * ratio;
    const idx0 = Math.floor(pos);
    const idx1 = Math.min(input.length - 1, idx0 + 1);
    const frac = pos - idx0;
    const v0 = input[idx0] ?? 0;
    const v1 = input[idx1] ?? v0;
    output[i] = floatSampleToInt16(v0 * (1 - frac) + v1 * frac);
  }
  return output;
}

export function encodeInt16PcmToBase64(pcm: Int16Array): string {
  const bytes = new Uint8Array(pcm.length * 2);
  for (let i = 0; i < pcm.length; i += 1) {
    const sample = pcm[i] ?? 0;
    bytes[i * 2] = sample & 0xff;
    bytes[i * 2 + 1] = (sample >> 8) & 0xff;
  }
  let binary = "";
  const chunkSize = 8_192;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    const end = Math.min(bytes.length, offset + chunkSize);
    let part = "";
    for (let j = offset; j < end; j += 1) {
      part += String.fromCharCode(bytes[j] ?? 0);
    }
    binary += part;
  }
  return btoa(binary);
}

function mixAudioBufferToMono(buffer: AudioBuffer): Float32Array {
  const length = buffer.length;
  if (buffer.numberOfChannels <= 1) {
    return buffer.getChannelData(0);
  }
  const left = buffer.getChannelData(0);
  const right = buffer.getChannelData(1);
  const mono = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    mono[i] = ((left[i] ?? 0) + (right[i] ?? 0)) * 0.5;
  }
  return mono;
}

export class TabAudioStreamer {
  private active = false;
  private boundVideo: HTMLVideoElement | null = null;
  private audioCtx: AudioContext | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private processorNode: ScriptProcessorNode | null = null;
  private silentGainNode: GainNode | null = null;
  private pendingSamples: number[] = [];

  public isActive(): boolean {
    return this.active;
  }

  public getBoundVideo(): HTMLVideoElement | null {
    return this.boundVideo;
  }

  public start(
    video: HTMLVideoElement,
    callbacks: TabAudioStreamerCallbacks
  ): TabAudioStartResult {
    if (this.active && this.boundVideo === video) {
      return { ok: true };
    }
    this.stop();

    if (video.mediaKeys !== null && video.mediaKeys !== undefined) {
      return { ok: false, reason: "DRM-protected video cannot be captured via tab audio" };
    }

    const capturable = video as CapturableVideoElement;
    const rawCapture = capturable.captureStream ?? capturable.mozCaptureStream;
    if (typeof rawCapture !== "function") {
      return { ok: false, reason: "captureStream API is unavailable in this browser" };
    }

    let capturedStream: MediaStream;
    try {
      capturedStream = rawCapture.call(capturable);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "captureStream blocked";
      return { ok: false, reason: `Tab audio blocked (cross-origin or DRM): ${msg}` };
    }

    const audioTracks = capturedStream.getAudioTracks();
    if (audioTracks.length === 0) {
      return { ok: false, reason: "Video stream has no capturable audio track" };
    }

    const AudioCtxCtor =
      typeof AudioContext !== "undefined"
        ? AudioContext
        : (window as WindowWithWebkitAudio).webkitAudioContext;
    if (typeof AudioCtxCtor !== "function") {
      return { ok: false, reason: "Web AudioContext is unavailable" };
    }

    try {
      const audioStream = new MediaStream(audioTracks);
      const ctx = new AudioCtxCtor();
      const source = ctx.createMediaStreamSource(audioStream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      const silentGain = ctx.createGain();
      silentGain.gain.value = 0;

      this.active = true;
      this.boundVideo = video;
      this.audioCtx = ctx;
      this.sourceNode = source;
      this.processorNode = processor;
      this.silentGainNode = silentGain;
      this.pendingSamples = [];

      processor.onaudioprocess = (event: AudioProcessingEvent): void => {
        if (!this.active || this.boundVideo !== video) {
          return;
        }
        if (video.mediaKeys !== null && video.mediaKeys !== undefined) {
          this.stop();
          callbacks.onAutoStop?.("DRM became active on video");
          return;
        }
        if (video.paused || video.ended) {
          return;
        }
        const mono = mixAudioBufferToMono(event.inputBuffer);
        const pcmChunk = downsampleFloat32ToInt16Pcm(
          mono,
          ctx.sampleRate,
          TARGET_PCM_SAMPLE_RATE
        );
        if (pcmChunk.length === 0) {
          return;
        }
        for (let i = 0; i < pcmChunk.length; i += 1) {
          this.pendingSamples.push(pcmChunk[i] ?? 0);
        }
        while (this.pendingSamples.length >= TARGET_PCM_FRAME_SAMPLES) {
          const frameSlice = this.pendingSamples.splice(0, TARGET_PCM_FRAME_SAMPLES);
          const frame = Int16Array.from(frameSlice);
          callbacks.onPcmFrame(encodeInt16PcmToBase64(frame));
        }
      };

      source.connect(processor);
      processor.connect(silentGain);
      silentGain.connect(ctx.destination);

      if (ctx.state === "suspended") {
        void ctx.resume().catch(() => undefined);
      }

      return { ok: true };
    } catch (err) {
      this.stop();
      const msg = err instanceof Error ? err.message : "AudioContext pipeline error";
      return { ok: false, reason: `Tab audio capture failed: ${msg}` };
    }
  }

  public stop(): void {
    this.active = false;
    this.boundVideo = null;
    this.pendingSamples = [];

    if (this.processorNode) {
      this.processorNode.onaudioprocess = null;
      try {
        this.processorNode.disconnect();
      } catch {
        this.processorNode = null;
      }
      this.processorNode = null;
    }

    if (this.sourceNode) {
      try {
        this.sourceNode.disconnect();
      } catch {
        this.sourceNode = null;
      }
      this.sourceNode = null;
    }

    if (this.silentGainNode) {
      try {
        this.silentGainNode.disconnect();
      } catch {
        this.silentGainNode = null;
      }
      this.silentGainNode = null;
    }

    if (this.audioCtx) {
      const ctx = this.audioCtx;
      this.audioCtx = null;
      void ctx.close().catch(() => undefined);
    }
  }
}
