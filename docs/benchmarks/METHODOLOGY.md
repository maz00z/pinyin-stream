# Evaluation & Statistical Methodology

This document defines the measurement protocol enforced by `asr_sidecar/evals.py` (`v3.2.1+`). Every committed benchmark scorecard in `docs/benchmarks/` must satisfy these invariants.

---

## 1. ASR Evaluation Invariants

### Manifest & Decode Integrity
- **Unique Clip IDs:** `AsrManifest` rejects duplicate `clip.id` values with `ValueError` before decoding begins, preventing silent PCM cache collisions.
- **No Silent `RTF = 0.0` Passes:** If `ffmpeg` decoding raises an error or yields `0` PCM samples, the clip is recorded with `status="decode_failed"`, `cer=None`, `wer=None`, `inference_rtf=None`, `pipeline_rtf=None`, and `passes_latency_gate=False`.
- **Gate Failure on Any Decode Error:** Failed decodes are excluded from RTF mean/p95 aggregations and force both the language summary row (`passed=False`, `passes_latency_gate=False`) and the overall report (`report.passed=False`) to fail unconditionally.

### Error Metrics & Taxonomy
- **Text Normalization:** Both reference and hypothesis undergo Unicode `NFKC` normalization, lowercasing, and stripping of punctuation/symbol/control categories (`P`, `S`, `C`).
- **Corpus CER vs. Macro CER:**
  - `corpus_cer = sum(edit_distance) / sum(ref_char_count)` across valid clips (length-weighted, standard ASR aggregate).
  - `macro_cer = mean(per_clip_cer)` across valid clips (utterance-weighted, sensitive to short-clip errors).
- **Error Taxonomy:** Substitutions, deletions, and insertions are tracked separately from Levenshtein backtraces and reported as corpus-weighted rates (`substitution_rate`, `deletion_rate`, `insertion_rate`).
- **WER Applicability:** Whitespace-tokenized WER is computed **only** for spaced languages (`ko`, `en` — `wer_applicable=True`). For unspaced CJK (`zh`, `ja`, `yue`), `wer_applicable=False` and `wer=None` rather than reporting misleading 1-token sentence error rates.

### Latency Accounting & Real-Time Gate
- **`inference_rtf`:** Model `transcribe()` wall time divided by decoded audio duration.
- **`pipeline_rtf`:** End-to-end wall time (`decode_filter_ms + vad_ms + inference_ms`) divided by decoded audio duration.
- **Real-Time Gate:** `failed_decode_count == 0` AND `valid_clip_count > 0` AND `p95_pipeline_rtf < 0.25`.

### 4-Way Audio Filter Ablation
`run_asr_eval()` supports deterministic `ffmpeg` filter sweeps to isolate whether band-pass filtering or dynamic normalization helps or hurts OST-heavy speech:
1. `none`: no `-af` filter
2. `bandpass`: `highpass=f=80,lowpass=f=7600`
3. `dynaudnorm`: `dynaudnorm=f=150:g=15:p=0.9`
4. `speech`: `highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9`

---

## 2. CJK NLP Evaluation Invariants

### Dictionary Non-Contamination & 2×2 Factorial Design
- **Real Dictionaries Always Win:** `CedictDictionary`, `JapaneseDictionary`, and `KoreanDictionary` merge downloaded dictionary entries first and only populate missing keys from built-in fallbacks via `setdefault`.
- **2×2 Factorial Modes:** `run_nlp_eval()` crosses `analyzer_mode ∈ {"legacy", "modern"}` with `disable_fallback ∈ {False, True}` and records `fallback_overlap_count` per language so fallback dependence is explicitly visible.
- **Metric Definitions:**
  - `reading_match_rate`: fraction of cases with an exact clean token span whose normalized reading matches `expected_readings`.
  - `lemma_hit_rate`: fraction of cases where a contained segment resolves to an expected base lemma.
  - `gloss_keyword_coverage`: fraction of lemma-matched cases whose dictionary glosses contain at least one expected English keyword.

---

## 3. Statistical Uncertainty & Reproducibility

- **Paired Bootstrap 95% CIs (`paired_bootstrap_ci`):** All before-vs-after deltas on paired cases/clips are accompanied by deterministic 10,000-resample paired bootstrap confidence intervals (`np.random.default_rng(seed=42)`, two-sided `alpha=0.05`).
- **Environment & Artifact Provenance (`collect_environment_provenance`):** Every report embeds the git commit SHA, Python version, OS platform, logical CPU count, installed NLP/ASR library versions, and SHA-256 digests of the exact dictionary and ONNX model files present under `models_root`.
