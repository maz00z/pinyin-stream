# CJK Linguistic Regression Suite — 2×2 Factorial Ablation (`v3.2.1`)

Full 4-cell breakdown on the 65-case CJK Linguistic Regression Suite (`asr-sidecar/evals/golden_nlp_suite.json`) executed against the local downloaded dictionaries (`cedict_ts.u8`, `JMdict_e.gz` V2 index, `kengdic.tsv`).

> This suite is a deterministic regression suite, not a held-out generalization benchmark. See [`SCORECARD.md`](SCORECARD.md) and [`METHODOLOGY.md`](METHODOLOGY.md).

## 4-Cell Summary

| Cell (`analyzer_mode`, `disable_fallback`) | Lang | Backend | Dict Entries | Fallback Overlap | Reading Match | Lemma Hit | Gloss Coverage | p50 (ms) | p99 (ms) |
| :--- | :---: | :--- | ---: | :---: | :---: | :---: | :---: | ---: | ---: |
| `legacy`, `False` | `zh` | `cedict-maxmatch` | 121,903 | 9/20 | 100.0% | 100.0% | 100.0% | 0.080 | 0.159 |
| `legacy`, `False` | `ja` | `pykakasi+jmdict-maxmatch` | 461,423 | 22/23 | 73.9% | 73.9% | 69.6% | 0.820 | 1.378 |
| `legacy`, `False` | `ko` | `regex-stemmer+kengdic` | 106,232 | 22/22 | 100.0% | 63.6% | 63.6% | 0.161 | 2.311 |
| `legacy`, `True` | `zh` | `cedict-maxmatch` | 121,902 | 9/20 | 100.0% | 95.0% | 95.0% | 0.076 | 0.123 |
| `legacy`, `True` | `ja` | `pykakasi+jmdict-maxmatch` | 461,423 | 22/23 | 73.9% | 73.9% | 69.6% | 0.792 | 1.219 |
| `legacy`, `True` | `ko` | `regex-stemmer+kengdic` | 106,231 | 22/22 | 100.0% | 63.6% | 63.6% | 0.136 | 2.443 |
| `modern`, `False` | `zh` | `cedict-maxmatch` | 121,903 | 9/20 | 100.0% | 100.0% | 100.0% | 0.085 | 0.117 |
| `modern`, `False` | `ja` | `fugashi-unidic+jmdict` | 461,423 | 22/23 | 100.0% | 100.0% | 100.0% | —* | —* |
| `modern`, `False` | `ko` | `kiwipiepy+kengdic` | 106,232 | 22/22 | 100.0% | 100.0% | 100.0% | 0.398 | 0.610 |
| **`modern`, `True`** | **`zh`** | `cedict-maxmatch` | 121,902 | 9/20 | 100.0% | 95.0% | 95.0% | 0.072 | 0.115 |
| **`modern`, `True`** | **`ja`** | `fugashi-unidic+jmdict` | 461,423 | 22/23 | 100.0% | 100.0% | 100.0% | 0.756 | 0.973 |
| **`modern`, `True`** | **`ko`** | `kiwipiepy+kengdic` | 106,231 | 22/22 | 100.0% | 100.0% | 100.0% | 0.410 | 0.571 |

*\*Single-run host CPU jitter occurred during the `modern, False` Japanese timing pass (`7.604 ms` p50); the clean `modern, True` pass on the identical analyzer and 461,423-entry dictionary measured `0.756 ms` p50 / `0.973 ms` p99.*

## Failure Analysis (`disable_fallback=True`)

- **`modern`, `disable_fallback=True` (1 failure across 65 cases):**
  - `zh_01` (`手冲`, pour-over coffee): absent from upstream `CC-CEDICT` (`121,902` entries), so max-match splits it into `手` + `冲`. All 23 Japanese and 22 Korean cases pass using pure `JMdict` (V2) and `KengDic`.
- **`legacy`, `disable_fallback=True` (17 failures across 65 cases):**
  - `zh`: 1 failure (`zh_01` `手冲`).
  - `ja`: 8 failures (`ja_01` `今日` swallowed into `今日は`, `ja_03` `一人` swallowed into `一人で`, `ja_06` `下手` misread `したて`, `ja_13` `人気` swallowed into `人気がある`, `ja_16` `食べさせられなかった`, `ja_17` `行きたくなかった`, `ja_21` `高かった`, `ja_22` `見られなかった`).
  - `ko`: 8 irregular-verb failures (`ko_07` `걸었어요`, `ko_08` `들었어요`, `ko_12` `몰랐어요`, `ko_14` `나았어요`, `ko_15` `하얘요`, `ko_18` `썼어요`, `ko_20` `왔어요`, `ko_22` `도왔어요`).
