---
license: cc-by-4.0
language:
  - zh
  - ja
  - ko
task_categories:
  - automatic-speech-recognition
pretty_name: PinyinStream CJK Speech Recognition Under Music Interference Benchmark (cjk_asr_v1)
tags:
  - automatic-speech-recognition
  - cjk
  - mandarin
  - japanese
  - korean
  - noise-robustness
  - music-interference
  - vad
  - benchmark
  - fleurs
  - musan
size_categories:
  - 10K<n<100K
---

# PinyinStream CJK Speech Recognition Under Music Interference Benchmark (`cjk_asr_v1`)

A **copyright-clean, fully reproducible** CJK ASR evaluation dataset and result archive measuring Mandarin (`zh`), Japanese (`ja`), and Korean (`ko`) speech recognition under calibrated instrumental music interference (`Clean`, `+20 dB`, `+10 dB`, `+5 dB`, `0 dB`, `-5 dB`), 4-way FFmpeg audio pre-filtering, and `4.0s` Silero VAD segmentation.

- **Repository:** [`maz00z/pinyin-stream`](https://github.com/maz00z/pinyin-stream)
- **Full Technical Report:** [`docs/RESEARCH_REPORT.md`](https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md)
- **Records:** **`22,680` paired ASR inference runs across 9 distinct models (`0` failures)** — `11,880` (`cjk_asr_v1`) + `2,880` (`v2` CPU: `V2-A` VAD retest, `V2-B` `Paraformer-zh int8`, `V2-C` `MUSAN vocals=Y`) + `7,920` (`v2` GPU: `Qwen3-ASR-0.6B/1.7B`, `FireRedASR-AED-L`, `nvidia/parakeet-tdt_ctc-0.6b-ja`, `nvidia/nemotron-3.5-asr-streaming-0.6b`)
- **Total Cloud Compute Cost:** **`$3.21`** (`$0.7484` `v1` + `$0.1139` `v2` CPU + `$2.3461` `v2` GPU on Modal)
- **License:** **CC-BY-4.0** (inherits CC-BY-4.0 from Google FLEURS and OpenSLR-17 MUSAN; zero copyrighted film/drama media)

---

## 1. Source Data Provenance

| Component | Upstream Dataset | License | Pinned Revision / Digest |
|---|---|---|---|
| **Speech (`zh`, `ja`, `ko`)** | Google FLEURS (`test` split: `cmn_hans_cn`, `ja_jp`, `ko_kr`) | CC-BY-4.0 | Hugging Face commit `70bb2e84b976b7e960aa89f1c648e09c59f894dd` (`120` deduplicated utterances/lang, `seed=20261229`) |
| **Background Music (`8` tracks)** | OpenSLR-17 MUSAN (`music/fma`, strictly `vocals=N`) | CC-BY-4.0 | `openslr.trmal.net/resources/17/musan.tar.gz` (`music-fma-0011`, `0003`, `0120`, `0033`, `0038`, `0010`, `0005`, `0124`) |
| **Models (SHA-256)** | `SenseVoiceSmall-int8`, `silero_vad.onnx`, `faster-whisper` (`small`, `large-v3-turbo`) | Apache-2.0 / MIT | `model.int8.onnx`: `c71f0ce00bec...`; `silero_vad.onnx`: `9e2449e10874...` |

Exact Parquet SHA-256 digests (`cmn_hans_cn`: `87c0aebbe183...`, `ja_jp`: `e954b67e934b...`, `ko_kr`: `1a8319fc61c7...`) and all 8 MUSAN track SHA-256 hashes are archived in `docs/benchmarks/environment.json`.

---

## 2. Calibrated Active-Speech SNR Mixing Equations

To prevent leading or trailing silence from inflating SNR, speech power $P_s$ is computed exclusively over `20 ms` frames (`10 ms` hop, `16 kHz`) whose frame RMS exceeds `-35 dB` relative to the utterance's peak frame RMS:

$$P_s = \frac{1}{|A|} \sum_{t \in A} s[t]^2, \qquad P_m = \frac{1}{N} \sum_{t=0}^{N-1} m[t]^2$$

For target signal-to-music ratio $r \in \{+20, +10, +5, 0, -5\}\text{ dB}$, the paired instrumental excerpt $m$ (exact same deterministic track and sample offset per utterance across all SNRs, models, filters, and VAD runs) is scaled and summed as:

$$\alpha = \sqrt{\frac{P_s}{P_m \cdot 10^{r/10}}}, \qquad x_{\text{raw}} = s + \alpha m, \qquad x = \begin{cases} \frac{0.99}{\max|x_{\text{raw}}|} x_{\text{raw}} & \text{if } \max|x_{\text{raw}}| > 0.99 \\ x_{\text{raw}} & \text{otherwise} \end{cases}$$

---

## 3. Headline Empirical Results

| Condition (Pooled CJK, `n=360`) | Clean | +20 dB | +10 dB | +5 dB | 0 dB | -5 dB |
|---|---:|---:|---:|---:|---:|---:|
| `SenseVoiceSmall-int8` (CPU 4T, ref bounds) | 7.76% | 8.00% | 8.72% | 10.19% | 14.10% | **24.17%** |
| `Whisper large-v3-turbo` (A10G, `int8_fp16`, `beam=1`) | **5.81%** | **5.93%** | **6.68%** | **8.06%** | **12.32%** | 25.86% |
| `Whisper small` (A10G, `int8_fp16`, `beam=1`) | 11.23% | 11.70% | 13.83% | 16.16% | 23.80% | 45.23% |
| `SenseVoiceSmall-int8` + **Prod 4.0s Silero VAD** | 11.47% (`+3.70 pp*`) | — | — | 19.67% (`+9.48 pp*`) | 31.23% (`+17.13 pp*`) | — |

- **Mandarin (`zh`) reversal:** CPU `SenseVoiceSmall-int8` beats A10G `Whisper large-v3-turbo` across all SNRs (`7.05%` vs `8.10%` Clean; `10.03%` vs `12.86%` at `+5 dB`; `14.94%` vs `20.15%` at `0 dB`; `27.68%` vs `36.16%` at `-5 dB`).
- **Negative filter result:** FFmpeg `bandpass+dynaudnorm` (`speech`) yields null pooled gain (`+0.03 pp` at `+5 dB`, `p=0.794`) and significantly hurts Japanese (`+0.35` to `+0.47 pp`, `p < 0.05`).
- **`v2` 9-model SOTA & closure (`+10,800` runs, `$2.46`):**
  - `Qwen3-ASR-1.7B`: `#1` ZH heavy music (`17.17%` at `-5 dB`, **`-18.99 pp`** vs `Whisper large-v3-turbo`) & `#1` KO across all 6 SNRs (`4.89% → 14.98%`).
  - `nvidia/parakeet-tdt_ctc-0.6b-ja`: **`p50 RTF 0.0043`** (`~230×` real time) & `#1` JA at `0/-5 dB` (`7.28%` / `13.32%`).
  - `nvidia/nemotron-3.5-asr-streaming-0.6b` (causal streaming): `+5.85` to `+17.30 pp` worse than `Whisper large-v3-turbo` across all langs/SNRs.
  - `V2-A` relaxed `v3.3.0` Silero VAD (`12.0s` / `0.30`): **`-1.51 pp`** Clean, **`-5.16 pp`** `+5 dB`, **`-7.50 pp`** `0 dB` (`p < 0.0001`).
  - `V2-C` vocal music (`MUSAN vocals=Y`): **`+7.74 pp`** pooled at `0 dB` (`+12.74 pp` ZH at `0 dB`, `+0.52 pp` insertion bump).
  - Archive files: `v2_gpu_models.jsonl.gz`, `v2_vad_retest.jsonl.gz`, `v2_paraformer_zh.jsonl.gz`, `v2_vocal_music.jsonl.gz`, `v2_gpu_summary.json`, `v2_local_summary.json`, `v2_gpu_environment.json`.

---

## 4. Schema of `asr_results.jsonl.gz`

Each of the `11,880` JSONL records contains `24` typed fields:

| Field | Type | Description |
|---|---|---|
| `experiment` | `string` | `exp1_model_snr`, `exp2_filter_ablation`, or `exp3_vad_ablation` |
| `utterance_id` | `string` | Pairing key, e.g. `fleurs_ja_01662` |
| `fleurs_id` | `int` | Upstream FLEURS utterance ID |
| `language` | `string` | `zh`, `ja`, or `ko` |
| `model` | `string` | `sensevoice_small_int8`, `faster_whisper_small`, or `faster_whisper_large_v3_turbo` |
| `snr_db` / `snr_label` | `int \| null` / `string` | Target SNR (`null` / `"clean"`, `20`, `10`, `5`, `0`, `-5`) |
| `audio_filter` | `string` | `none`, `bandpass`, `dynaudnorm`, or `speech` |
| `vad_mode` | `string` | `reference` or `production_4s_vad` |
| `music_track_id` | `string \| null` | MUSAN FMA track ID (e.g. `music-fma-0011`) or `null` for Clean |
| `achieved_snr_db` | `float \| null` | Whole-utterance achieved SNR |
| `achieved_active_frame_snr_db` | `float \| null` | Active-speech-frame achieved SNR |
| `peak_norm_gain` | `float` | Linear peak-normalization scale factor (`<= 0.99`) |
| `audio_sec` | `float` | Utterance duration in seconds |
| `reference_text` / `hypothesis_text` | `string` | Ground-truth transcript and raw model output |
| `status` / `error_message` | `string` | `"ok"` (all `11,880` rows succeeded) or error string |
| `decode_filter_ms`, `vad_ms`, `transcribe_ms`, `pipeline_ms` | `float` | Per-stage wall-clock latency in milliseconds |
| `vad_segment_count`, `vad_retained_audio_sec` | `int`, `float` | Silero VAD chunk count and retained speech duration |

---

## 5. One-Command Reproduction

```bash
git clone https://github.com/maz00z/pinyin-stream.git && cd pinyin-stream/benchmarks
PYTHONUNBUFFERED=1 modal run modal_asr_benchmark.py --mode full --run-id cjk_asr_v1
modal volume get pinyinstream-asr-bench runs/cjk_asr_v1/asr_results.jsonl ../docs/benchmarks/results/asr_results.jsonl --force
gzip -9 -f ../docs/benchmarks/results/asr_results.jsonl
cd ..
uv run --with numpy --with matplotlib --with opencc-python-reimplemented \
  python benchmarks/analyze_asr_results.py \
    --results docs/benchmarks/results/asr_results.jsonl.gz \
    --environment docs/benchmarks/environment.json \
    --summary-out docs/benchmarks/results/asr_summary.json \
    --assets-dir docs/benchmarks/assets
```

---

## 6. Limitations

Uses studio read speech (FLEURS) linearly mixed with instrumental-only music (MUSAN `vocals=N`), `n=120` utterances per language, greedy `beam_size=1` for Whisper, and CPU vs. A10G hardware footprints. See [`docs/benchmarks/LIMITATIONS.md`](https://github.com/maz00z/pinyin-stream/blob/main/docs/benchmarks/LIMITATIONS.md) for the full threat-to-validity audit.

---

## 7. Citation

```bibtex
@misc{pinyinstream_cjk_asr_2026,
  title        = {Can Local ASR Keep Up? Measuring CJK Speech Recognition Under Music Interference, VAD Chopping, and Subtitle Deadlines},
  author       = {PinyinStream Contributors},
  year         = {2026},
  howpublished = {\url{https://github.com/maz00z/pinyin-stream}},
  note         = {Dataset and benchmark run cjk\_asr\_v1 (CC-BY-4.0), built on Google FLEURS and OpenSLR-17 MUSAN}
}
```

### Upstream Dataset & Model Citations
- Conneau et al. (2022). *FLEURS: Few-shot Learning Evaluation of Universal Representations of Speech*. IEEE SLT 2022, arXiv:2205.12446.
- Snyder, Chen, & Povey (2015). *MUSAN: A Music, Speech, and Noise Corpus*. arXiv:1510.08484.
- An et al. (2024). *FunAudioLLM: Voice Understanding and Generation Foundation Models for Natural Interaction Between Humans and LLMs*. arXiv:2407.04051.
- Radford et al. (2023). *Robust Speech Recognition via Large-Scale Weak Supervision*. ICML 2023, arXiv:2212.04356.
- McCann (2020). *fugashi, a Tool for Tokenizing Japanese in Python*. NLP-OSS @ EMNLP 2020, arXiv:2010.06858.
