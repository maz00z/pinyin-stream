# CJK NLP Benchmark Delta (`v3.0.0-baseline` -> `v3.1.0-sota`)

- **Baseline:** `v3.0.0-baseline` (2026-12-29T10:58:40+00:00)
- **Candidate:** `v3.1.0-sota` (2026-12-29T11:08:15+00:00)
- **Total Cases:** `65`

| Language | Backend (Before -> After) | Reading Acc | Lemma Recall | Def Hit Rate | p99 (ms) |
| --- | --- | --- | --- | --- | --- |
| `zh` | `cedict-maxmatch` -> `cedict-maxmatch` | 95.0% -> 100.0% (+5.0 pp) | 95.0% -> 100.0% (+5.0 pp) | 90.0% -> 100.0% (+10.0 pp) | 0.104 ms -> 0.179 ms (+0.075 ms) |
| `ja` | `pykakasi+jmdict-maxmatch` -> `fugashi-unidic+jmdict` | 78.3% -> 100.0% (+21.7 pp) | 78.3% -> 100.0% (+21.7 pp) | 73.9% -> 100.0% (+26.1 pp) | 1.206 ms -> 0.977 ms (-0.230 ms) |
| `ko` | `regex-stemmer+kengdic` -> `kiwipiepy+kengdic` | 90.9% -> 100.0% (+9.1 pp) | 63.6% -> 100.0% (+36.4 pp) | 63.6% -> 100.0% (+36.4 pp) | 1.860 ms -> 0.646 ms (-1.214 ms) |
| **Overall** | — | **87.7% -> 100.0% (+12.3 pp)** | **78.5% -> 100.0% (+21.5 pp)** | **75.4% -> 100.0% (+24.6 pp)** | **1.624 ms -> 0.973 ms (-0.651 ms)** |

## Diagnostic Failure Samples

All benchmark cases passed.
