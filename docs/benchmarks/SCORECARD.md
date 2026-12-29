# CJK Linguistic Regression & Benchmark Scorecard

> **Scope & Honesty Notice:** The 65-case suite (`asr-sidecar/evals/golden_nlp_suite.json`) is a **CJK Linguistic Regression Suite** designed to catch tokenization, lemmatization, reading, and dictionary regressions. It is **not** an unbiased held-out SOTA benchmark. Full held-out FLEURS + synthetic music-SNR OST-ASR benchmarks and held-out 2×2 NLP factorial ablations are the primary deliverable of **`v3.3.0`**.

---

## Self-Audit & Retraction of `v3.1.0` Framing

During our `v3.2.1` scientific audit (Sol & Astra reviews), we identified two methodological defects in how `v3.1.0` results were previously reported:

1. **Fallback Overlay Contamination (`44/45` JA/KO overlap):**
   - In `v3.1.0`, `JapaneseDictionary._merge_entries()` and `KoreanDictionary.load_from_lines()` called `merged.update(fallback)` *after* loading `JMdict` / `KengDic`, allowing built-in `_FALLBACK_JA_ROWS` / `_FALLBACK_KO_ROWS` entries to overwrite real downloaded dictionary entries.
   - Across our 65-case suite, **`22/23`** Japanese targets and **`22/22`** Korean targets (**`44/45`** = `97.8%`) overlapped the fallback table (`9/20` for Mandarin).
   - **Fix in `v3.2.1`:** Real downloaded dictionaries (`CC-CEDICT`, `JMdict` V2 with `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>`, `KengDic`) now **always win** on merge (`setdefault` only fills missing keys), and `run_nlp_eval()` supports `disable_fallback=True` for uncontaminated ablations.
2. **Misleading `"40% faster"` Latency Claim (Retracted):**
   - Comparing `v3.0.0_baseline.json` vs. `v3.1.0_sota.json`: overall median (`p50`) latency actually **increased from `0.1216 ms` to `0.4558 ms` (`+275%`)**, and Korean `p50` rose from `0.1195 ms` to `0.4342 ms` (`+263%`), because full morphological analyzers (`fugashi` / `kiwipiepy`) do real work per sentence.
   - Overall `p99` dropped from `1.624 ms` to `0.973 ms` primarily because a single `2.312 ms` Korean regex-stemmer outlier disappeared — not because typical per-sentence execution got 40% faster.
   - **Action:** The `"40% faster"` and `"100% SOTA"` claims have been permanently removed from `README.md`, `ROADMAP_PATH_A_TO_C.md`, and `STORE_LISTING.md`.

---

## `v3.2.1` De-Contaminated 2×2 Factorial Ablation (65-Case Regression Suite)

Run on real downloaded dictionaries (`cedict_ts.u8`, `JMdict_e.gz` V2 index, `kengdic.tsv`) via `run_nlp_eval()` with `analyzer_mode ∈ {"legacy", "modern"}` and `disable_fallback ∈ {False, True}`:

### Pure Downloaded Dictionaries Only (`disable_fallback=True`, Zero Fallback Vocabulary)

| Language | Backend (`legacy` → `modern`) | Dict Entries | Fallback Overlap in Suite | Reading Match | Lemma Hit | Gloss Keyword Coverage | p50 (ms) | p99 (ms) |
| :--- | :--- | ---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`zh`** | `cedict-maxmatch` (unchanged) | 121,902 | 9/20 | 100.0% → 100.0% | 95.0% → 95.0% | 95.0% → 95.0% | 0.076 → 0.072 | 0.123 → 0.115 |
| **`ja`** | `pykakasi+jmdict-maxmatch` → `fugashi-unidic+jmdict` | 461,423 | 22/23 | 73.9% → 100.0% | 73.9% → 100.0% | 69.6% → 100.0% | 0.792 → 0.756 | 1.219 → 0.973 |
| **`ko`** | `regex-stemmer+kengdic` → `kiwipiepy+kengdic` | 106,231 | 22/22 | 100.0% → 100.0% | 63.6% → 100.0% | 63.6% → 100.0% | 0.136 → 0.410 | 2.443 → 0.571 |

> **Key empirical finding (`disable_fallback=True`):**
> - **Japanese & Korean hold `100.0%` (`23/23` JA, `22/22` KO) on pure downloaded `JMdict` (V2) and `KengDic` with ZERO fallback entries**, proving the morphological gains come from `fugashi` + `kiwipiepy` + JMdict restriction parsing rather than hardcoded fallback rows.
> - **Mandarin drops from `100.0%` to `95.0%` (`19/20`)** when fallback is disabled: `zh_01` (`手冲`, pour-over coffee) is genuinely absent from upstream `CC-CEDICT` and only matches when the 1-entry fallback supplement (`121,903` entries) is active.
> - **Korean `p50` latency is ~3× higher with `kiwipiepy` (`0.136 ms` → `0.410 ms`)**, while remaining sub-millisecond (`0.571 ms` p99).

### Paired Bootstrap 95% Confidence Intervals (`modern` − `legacy`, `disable_fallback=True`, 10,000 Resamples, `seed=42`)

| Scope | Metric | Point Delta | 95% Bootstrap CI |
| :--- | :--- | :---: | :---: |
| **Overall (`n=65`)** | Reading Match Rate | `+9.2 pp` | `[+3.1 pp, +16.9 pp]` |
| **Overall (`n=65`)** | Lemma Hit Rate | `+21.5 pp` | `[+12.3 pp, +32.3 pp]` |
| **Overall (`n=65`)** | Gloss Keyword Coverage | `+23.1 pp` | `[+13.8 pp, +33.8 pp]` |
| **`ja` (`n=23`)** | Reading Match Rate | `+26.1 pp` | `[+8.7 pp, +43.5 pp]` |
| **`ja` (`n=23`)** | Lemma Hit Rate | `+26.1 pp` | `[+8.7 pp, +43.5 pp]` |
| **`ja` (`n=23`)** | Gloss Keyword Coverage | `+30.4 pp` | `[+13.0 pp, +47.8 pp]` |
| **`ko` (`n=22`)** | Lemma Hit Rate | `+36.4 pp` | `[+18.2 pp, +59.1 pp]` |
| **`ko` (`n=22`)** | Gloss Keyword Coverage | `+36.4 pp` | `[+18.2 pp, +59.1 pp]` |
| **Overall (`n=65`)** | Mean Latency Delta | `+0.045 ms` | `[-0.059 ms, +0.117 ms]` |

---

## Upcoming `v3.3.0` Held-Out Benchmarks

The `v3.2.1` evaluation harness (`asr_sidecar/evals.py`) now implements the statistical and engineering primitives required for `v3.3.0` (see [`METHODOLOGY.md`](METHODOLOGY.md)):
- **Held-Out CJK OST-ASR Benchmark:** Public FLEURS speech mixed at controlled music SNRs (`clean`, `+10 dB`, `+5 dB`, `0 dB`) across `SenseVoiceSmall-int8` and `faster-whisper` with 4-way audio filter ablation (`none`, `bandpass`, `dynaudnorm`, `speech`), reporting corpus CER, macro CER, Sub/Del/Ins rates, spaced Korean WER, `inference_rtf`, and end-to-end `pipeline_rtf`.
- **Lookahead Deadline Hit-Rate:** Real-world buffering latency and playhead on-time delivery metrics across CPU and CUDA hosts.
- **Held-Out NLP Generalization Corpus:** Larger non-overlapping CJK sentence sample evaluated strictly under `disable_fallback=True`.

See [`NLP_REGRESSION.md`](NLP_REGRESSION.md) for the complete 4-cell factorial breakdown and failure diagnostics.
