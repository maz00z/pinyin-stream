#let primary = rgb("#1a2433")
#let muted = rgb("#526071")
#let rule = rgb("#d9e1e8")
#let tint = rgb("#f6f8fa")
#let highlight = rgb("#2b59c3")
#let warn-bg = rgb("#fffbeb")
#let warn-fg = rgb("#b45309")

#let research-brief(
  title: "Research Brief",
  short-title: "Research Brief",
  domain: "Applied Speech & NLP Systems",
  status: "Verified · v3.3.0",
  date: "2026-12-29",
  abstract: "",
  kill-criterion: "",
  body,
) = {
  set document(title: title, author: "maz-studio")
  set page(
    paper: "a4",
    margin: (top: 17mm, bottom: 15mm, left: 15.5mm, right: 15.5mm),
    header: context {
      if counter(page).get().first() > 1 [
        #set text(size: 7.6pt, fill: muted)
        #grid(columns: (1fr, auto), [#short-title], [#domain · #date])
        #v(-4pt)
        #line(length: 100%, stroke: 0.5pt + rule)
      ]
    },
    footer: context [
      #line(length: 100%, stroke: 0.5pt + rule)
      #v(-4pt)
      #set text(size: 7.6pt, fill: muted)
      #grid(
        columns: (1fr, auto),
        [maz-studio Research Brief · PinyinStream v3.3.1 · Status: #status],
        [#counter(page).display("1 / 1", both: true)],
      )
    ],
  )

  set text(font: ("Segoe UI", "Calibri", "Arial"), size: 8.8pt, fill: primary)
  set par(leading: 0.54em, spacing: 0.65em, justify: true)

  show heading.where(level: 1): it => block(sticky: true, above: 8pt, below: 4pt)[
    #text(size: 10.8pt, weight: "bold", fill: primary)[#it.body]
    #v(-3pt)
    #line(length: 100%, stroke: 0.6pt + rule)
  ]

  show heading.where(level: 2): it => block(sticky: true, above: 6pt, below: 3pt)[
    #text(size: 9.2pt, weight: "bold", fill: highlight)[#it.body]
  ]

  grid(
    columns: (1fr, auto),
    align: (left, bottom),
    gutter: 10pt,
    [
      #text(size: 7.3pt, weight: "bold", fill: highlight, tracking: 1pt)[#upper(domain)]
      #v(1.5pt)
      #text(size: 14.2pt, weight: "bold", hyphenate: false)[#title]
    ],
    [
      #rect(fill: tint, stroke: 0.6pt + rule, radius: 3pt, inset: (x: 7pt, y: 3.5pt))[
        #text(size: 7.4pt, weight: "bold", fill: primary)[#upper(status)]
      ]
      #v(1.5pt)
      #align(right)[#text(size: 7.5pt, fill: muted)[#date]]
    ],
  )
  v(4pt)
  line(length: 100%, stroke: 1.2pt + primary)

  if abstract != "" [
    #v(5pt)
    #rect(width: 100%, fill: tint, stroke: 0.5pt + rule, radius: 3pt, inset: 7pt)[
      #text(size: 7.2pt, weight: "bold", fill: muted, tracking: 0.5pt)[EXECUTIVE ABSTRACT]
      #v(2pt)
      #abstract
    ]
  ]

  if kill-criterion != "" [
    #v(4pt)
    #rect(width: 100%, stroke: (left: 2.5pt + warn-fg), fill: warn-bg, inset: 6.5pt)[
      #text(size: 7.2pt, weight: "bold", fill: warn-fg, tracking: 0.5pt)[HYPOTHESIS & KILL CRITERION]
      #h(5pt)
      #kill-criterion
    ]
  ]

  v(3pt)
  body
}

#let styled-table(columns: auto, align: auto, header: (), ..rows) = {
  set text(size: 7.6pt)
  table(
    columns: columns,
    align: align,
    stroke: (x, y) => (
      top: if y == 0 { 0.85pt + primary } else if y == 1 { 0.55pt + primary } else { 0.3pt + rule },
      bottom: 0.3pt + rule,
      left: none,
      right: none,
    ),
    fill: (_, y) => if y == 0 { tint } else if calc.odd(y) { white } else { rgb("#fafbfc") },
    inset: (x: 4.5pt, y: 3.2pt),
    table.header(..header.map(h => text(weight: "bold")[#h])),
    ..rows,
  )
}

#show: research-brief.with(
  title: "Can Local ASR Keep Up? CJK Speech Recognition Under Music Interference, VAD Chopping, and Subtitle Deadlines",
  short-title: "PinyinStream v3.3.1 · 9-Model CJK ASR Under Music, VAD & Deadlines",
  domain: "Applied Speech & NLP Systems · PinyinStream v3.3.1",
  status: "Shipped · 22,680 Runs",
  date: "2026-12-29",
  abstract: [
    Across *22,680 paired CJK ASR evaluations across 9 distinct models* (`11,880` `v1` + `2,880` `v2` CPU + `7,920` `v2` GPU; *\$3.21* cumulative Modal compute, `0` failures) on copyright-clean public audio (Google FLEURS + OpenSLR-17 MUSAN instrumental & vocal tracks), a *consumer-CPU lookahead benchmark* (2018 AMD Ryzen 5 2600), and an *uncontaminated 2×2 CJK NLP factorial* ($N = 150$), we measure what breaks local video subtitling. *(1)* Pre-`v3.3.0` 4.0s Silero VAD caused *+9.48 pp* (`+5 dB`) to *+17.13 pp* (`0 dB`) CER loss; `v3.3.0`'s relaxed 12.0s/0.30 VAD recovers *−5.16 pp* (`+5 dB`) and *−7.50 pp* (`0 dB`, $p < 0.0001$). *(2)* On `v2` SOTA models, `Qwen3-ASR-1.7B` leads Mandarin heavy music (*−18.99 pp* vs `Whisper large-v3-turbo` at `−5 dB`) and Korean at all 6 SNRs, while `Parakeet-TDT-CTC-0.6B-JA` runs at *p50 RTF 0.0043* (~230× RT) and leads Japanese at `0/−5 dB`. *(3)* Causal streaming `Nemotron-3.5-Streaming` trails by *+5.85 to +17.30 pp*, justifying speculative lookahead. *(4)* FFmpeg `bandpass+dynaudnorm` is null pooled (*+0.03 pp*, $p=0.794$) and hurts Japanese; vocal music (`MUSAN vocals=Y`) adds *+7.74 pp* pooled at `0 dB` (*+12.74 pp* ZH).
  ],
  kill-criterion: [
    *Pre-registered rejection rules:* (a) Reject FFmpeg pre-filtering as default if pooled Δ CER ≥ 0 pp or any language degrades significantly ($p < 0.05$) — *TRIGGERED: `audio_filter="none"` retained*. (b) Reject 4.0s Silero VAD if deletion penalty exceeds +3 pp at +5 dB — *TRIGGERED (+9.48 pp): relaxed to 12.0s / threshold 0.30 in `v3.3.0`*. (c) Reject 120s lookahead if seek waste > 80% with zero deadline benefit over 60s — *TRIGGERED (88.0%): default lowered to 60s*.
  ],
)

= 1. Benchmark Design & Provenance

All audio experiments use exclusively CC-BY-4.0 public corpora with cryptographic SHA-256 digests archived in `docs/benchmarks/environment.json` (run ID `cjk_asr_v1`, base commit `476ba59`, `0` failed decodes across `11,880` records):

- *Speech:* Google FLEURS `test` split (Conneau et al., 2022), pinned HF commit `70bb2e84b976b7e960aa89f1c648e09c59f894dd` (`cmn_hans_cn`, `ja_jp`, `ko_kr`), `120` deduplicated utterances/language (`360` total; `16,360` ref chars; `seed=20261229`).
- *Background Music:* 8 instrumental-only (`vocals=N`) OpenSLR-17 MUSAN `music/fma` tracks (Snyder, Chen, & Povey, 2015) paired deterministically per utterance across all 6 SNRs (`Clean`, `+20`, `+10`, `+5`, `0`, `−5 dB`). Active-speech RMS power $P_s$ is measured strictly on 20 ms frames exceeding `−35 dB` vs peak RMS, linearly mixed as $x = s + alpha m$ and peak-capped at `0.99` (zero clipping).
- *Scoring & Statistics:* Unicode `NFKC`, OpenCC `t2s` Traditional→Simplified normalization on Mandarin (`raw_nfkc_corpus_cer` also retained—preventing a `+9.79 pp` script-only penalty on Clean `Whisper small`), lowercasing, and punctuation/symbol stripping. All CIs and two-sided $p$-values use 10,000-resample paired bootstrap (`seed=42`, paired on `utterance_id`). Total Modal cost: *\$0.7484* across 99 workers (`40.8 hours` of audio).

= 2. ASR Results: Model × Music SNR, Filter Negative Result & VAD Catastrophe

#block(breakable: false)[
  #align(center)[#image("assets/cer_vs_snr.png", width: 99%)]
  #v(-4pt)
  #text(size: 7.4pt, fill: muted)[*Figure 1.* Corpus CER (%) across active-speech signal-to-music ratios (`n = 120` paired utterances/lang, 360 total) with 10k paired bootstrap 95% CIs. CPU 4-thread `SenseVoiceSmall-int8` beats A10G `Whisper large-v3-turbo` on Mandarin across every SNR; the ranking flips on Japanese and Korean through `0 dB`.]
]

#v(3pt)
#block(breakable: false)[
  #styled-table(
    columns: (1.0fr, 1.55fr, auto, auto, auto, auto, auto, auto, auto),
    align: (left, left, right, right, right, right, right, right, right),
    header: ("Lang", "Model (Hardware)", "Clean", "+20 dB", "+10 dB", "+5 dB", "0 dB", "−5 dB", "RTF (+5dB)"),
    [*ZH* (120)], [`SenseVoiceSmall-int8` (CPU 4T)], [*7.05%*], [*7.38%*], [*8.27%*], [*10.03%*], [*14.94%*], [*27.68%*], [`0.0606`],
    [*ZH* (120)], [`Whisper large-v3-turbo` (A10G)], [8.10%], [8.29%], [10.24%], [12.86%], [20.15%], [36.16%], [`0.0272`],
    [*ZH* (120)], [`Whisper small` (A10G)], [12.10%], [13.27%], [15.84%], [19.37%], [30.06%], [50.00%], [`0.0236`],
    [*JA* (120)], [`SenseVoiceSmall-int8` (CPU 4T)], [7.66%], [7.88%], [8.59%], [9.73%], [12.63%], [*21.47%*], [`0.0540`],
    [*JA* (120)], [`Whisper large-v3-turbo` (A10G)], [*5.05%*], [*5.14%*], [*5.40%*], [*6.25%*], [*8.97%*], [21.92%], [`0.0217`],
    [*KO* (120)], [`SenseVoiceSmall-int8` (CPU 4T)], [8.39%], [8.57%], [9.17%], [10.80%], [15.08%], [24.58%], [`0.0525`],
    [*KO* (120)], [`Whisper large-v3-turbo` (A10G)], [*4.98%*], [*5.08%*], [*5.51%*], [*6.55%*], [*10.32%*], [*22.71%*], [`0.0221`],
    [*Pooled*], [`SenseVoiceSmall-int8` (CPU 4T)], [7.76%], [8.00%], [8.72%], [10.19%], [14.10%], [*24.17%*], [`0.0557`],
    [*Pooled*], [`Whisper large-v3-turbo` (A10G)], [*5.81%*], [*5.93%*], [*6.68%*], [*8.06%*], [*12.32%*], [25.86%], [`0.0237`],
    [*Pooled*], [`Whisper small` (A10G)], [11.23%], [11.70%], [13.83%], [16.16%], [23.80%], [45.23%], [`0.0206`],
  )
  #v(-3pt)
  #text(size: 7.3pt, fill: muted)[*Table 1.* Experiment 1 Corpus CER (%) with `audio_filter="none"` and reference boundaries (`beam_size=1` for Whisper). Paired Mandarin deltas (`turbo − SenseVoice`): `+1.05 pp` Clean ($p=0.089$), `+1.98 pp*` (`+10 dB`), `+2.83 pp*` (`+5 dB`), `+5.22 pp*` (`0 dB`), `+8.48 pp*` (`−5 dB`). At `−5 dB`, `Whisper small` emitted `41/360` empty hypotheses vs `1/360` (`SenseVoice`) and `0/360` (`turbo`).]
]

== Honest Negative Result: FFmpeg Filter Ablation (5,760 Paired Evaluations)

Our 4-way ablation on `SenseVoiceSmall-int8` tested `bandpass` (`80–7600 Hz`), `dynaudnorm` (`f=150:g=15:p=0.9`), and `speech` (`bandpass + dynaudnorm`) against raw PCM (`none`). Across pooled CJK (`n = 360`), `speech` yielded zero benefit (*+0.03 pp* `[-0.16, +0.23]` at `+5 dB`, $p = 0.794$; *+0.07 pp* at `0 dB`, $p = 0.576$). `bandpass` significantly degraded Clean speech (*+0.26 pp*, $p = 0.0034$), and `speech` significantly hurt Japanese across all noisy tiers (*+0.35 pp\** at `+10 dB` and `+5 dB`; *+0.47 pp\** at `0 dB`, $p = 0.0118$) by clipping high-frequency sibilants and pumping background music during dialogue gaps.

#block(breakable: false)[
  #align(center)[#image("assets/filter_ablation.png", width: 96%)]
  #v(-4pt)
  #text(size: 7.4pt, fill: muted)[*Figure 2.* Paired Δ Corpus CER (`filter − none`, negative = better) on `SenseVoiceSmall-int8` with 10k bootstrap 95% CIs. Zero condition achieves a statistically significant improvement; Japanese degrades significantly under `bandpass`, `dynaudnorm` (0 dB), and `speech`.]
]

== Production 4.0s Silero VAD Catastrophe (1,080 Runs)

Testing PinyinStream's pre-`v3.3.0` Silero VAD (`threshold=0.45`, `min_silence=0.22s`, `max_speech=4.0s`, drop `<0.18s`) revealed a far larger error source than model choice or filtering. Hard 4-second slicing stripped encoder context (2.10–2.63 segments/utterance) while music pushed frame probabilities below `0.45`, retaining only `60.3%–64.2%` of speech audio:

#block(breakable: false)[
  #styled-table(
    columns: (1.05fr, auto, auto, auto, 1.55fr, auto, auto, auto),
    align: (left, right, right, right, left, right, right, right),
    header: ("Scope", "SNR", "Ref CER", "4s VAD CER", "Paired Δ CER (95% CI)", "Del (Ref → VAD)", "Retained", "Empty"),
    [ZH (120)], [+5 dB], [10.03%], [18.06%], [*+8.03 pp\** `[+5.53, +10.84]`], [3.74% → 9.98%], [66.3%], [0],
    [ZH (120)], [0 dB], [14.94%], [30.01%], [*+15.08 pp\** `[+11.26, +19.21]`], [5.86% → 20.56%], [61.9%], [2],
    [JA (120)], [+5 dB], [9.73%], [19.01%], [*+9.27 pp\** `[+6.27, +12.70]`], [2.25% → 7.18%], [62.3%], [3],
    [JA (120)], [0 dB], [12.63%], [26.16%], [*+13.53 pp\** `[+9.63, +17.79]`], [2.83% → 11.60%], [64.4%], [6],
    [KO (120)], [+5 dB], [10.80%], [21.55%], [*+10.75 pp\** `[+7.95, +13.89]`], [5.19% → 15.47%], [64.0%], [3],
    [KO (120)], [0 dB], [15.08%], [37.58%], [*+22.51 pp\** `[+17.99, +27.30]`], [6.16% → 30.98%], [54.5%], [15],
    [*Pooled (360)*], [*Clean*], [*7.76%*], [*11.47%*], [*+3.70 pp\** `[+3.08, +4.37]`], [3.17% → 3.92%], [63.2%], [0],
    [*Pooled (360)*], [*+5 dB*], [*10.19%*], [*19.67%*], [*+9.48 pp\** `[+7.82, +11.33]`], [3.68% → 10.86%], [64.2%], [6],
    [*Pooled (360)*], [*0 dB*], [*14.10%*], [*31.23%*], [*+17.13 pp\** `[+14.69, +19.75]`], [4.80% → 20.82%], [60.3%], [23],
  )
  #v(-3pt)
  #text(size: 7.3pt, fill: muted)[*Table 2.* Experiment 3 paired VAD ablation on `SenseVoiceSmall-int8` (all $p < 0.0001$). In `v3.3.0`, production defaults were relaxed to `threshold=0.30`, `min_silence=0.35s`, and `max_speech=12.0s`, delegating subtitle brevity strictly to downstream token-timestamp segmentation.]
]

#pagebreak()

= 3. Accuracy–Latency Pareto Frontier & Consumer Lookahead Deadlines

#block(breakable: false)[
  #align(center)[#image("assets/pareto_cer_vs_rtf.png", width: 76%)]
  #v(-4pt)
  #text(size: 7.4pt, fill: muted)[*Figure 3.* Accuracy–latency Pareto frontier at `+5 dB` music interference (pooled CJK, `n = 360`). Fixing 4.0s Silero VAD recovers `9.48 pp` CER (`19.67% → 10.19%`) — over 4× the `2.13 pp` gap between CPU `SenseVoiceSmall-int8` and A10G `Whisper large-v3-turbo` (`8.06%`).]
]

#v(2pt)
Running the full sidecar lookahead pipeline (`ffmpeg` → `Silero VAD` → `SenseVoiceSmall-int8`, `initial=20s`, `steady=45s`, `overlap=1.5s`) on a 2018 AMD Ryzen 5 2600 across a `609.14 s` Mandarin FLEURS timeline (`87.9%` speech ratio) hit *100.0% of caption deadlines (`0` misses)* across all horizons at *402.59 MB* overall peak RSS (`0.068–0.090` pipeline RTF). Under mid-video seek stress (`5` uncached + `2` warm jumps, `15s` dwell), however, `120s` lookahead wasted *88.0%* (`770s / 875s`) of transcribed audio vs *80.0%* at `60s`, *62.5%* at `30s`, and *50.0%* at `15s`.

#block(breakable: false)[
  #align(center)[#image("assets/lookahead_deadlines.png", width: 92%)]
  #v(-4pt)
  #text(size: 7.4pt, fill: muted)[*Figure 4.* Consumer CPU lookahead horizon trade-off: continuous cold-start playback (`0–300s`, left) vs mid-video seek stress (right). `60s` achieves the lowest continuous pipeline RTF (`0.0677`, TTFC `1.13s`) and was adopted as the `v3.3.0` default alongside horizon-scaled sliver guards.]
]

#v(2pt)
#block(breakable: false)[
  #styled-table(
    columns: (0.9fr, auto, auto, auto, auto, auto, auto, auto, auto),
    align: (left, right, right, right, right, right, right, right, right),
    header: ("Horizon", "Chunks", "Overlap", "TTFC", "Deadline Hit", "Pipe RTF", "Peak RSS", "Cold Seek p50/p95", "Seek Waste"),
    [`15s`], [58], [1.285×], [0.64s], [*100.0%* (90/90)], [0.0896], [382.8 MB], [0.92s / 1.25s], [*50.0%*],
    [`30s`], [29], [1.140×], [1.33s], [*100.0%* (90/90)], [0.0749], [395.6 MB], [1.24s / 2.05s], [*62.5%*],
    [*`60s` (v3.3)*], [18], [1.085×], [1.13s], [*100.0%* (88/88)], [*0.0677*], [401.0 MB], [1.42s / 1.71s], [*80.0%*],
    [`120s` (old)], [16], [1.075×], [1.55s], [*100.0%* (86/86)], [0.0729], [401.9 MB], [1.33s / 1.80s], [*88.0%*],
  )
  #v(-3pt)
  #text(size: 7.3pt, fill: muted)[*Table 3.* Lookahead horizon summary on AMD Ryzen 5 2600 (overall peak RSS `402.59 MB`; warm-cache seek latency `0.0040–0.0132 ms`).]
]

#pagebreak()

= 4. Uncontaminated 2×2 CJK NLP Factorial Ablation & Pinyin Parity Audit

Using a new `N = 150` held-out suite (`50` ZH, `50` JA, `50` KO) with *programmatically asserted 0% fallback overlap* (against `51` ZH, `180` JA, `160` KO fallback entries), we crossed `analyzer_mode` (`legacy` vs `modern`) against `dictionary_source` (`fallback_only` vs full `CC-CEDICT` 121,902 / `JMdict` V2 461,423 / `KengDic` 106,231).

#block(breakable: false)[
  #align(center)[#image("assets/nlp_factorial.png", width: 93%)]
  #v(-4pt)
  #text(size: 7.4pt, fill: muted)[*Figure 5.* Uncontaminated 2×2 factorial gloss keyword coverage (`0%` fallback overlap, left) and 10k paired bootstrap causal decomposition (right). Modern morphological analyzers (`fugashi`, `kiwipiepy`) add `+44.0 pp` (JA) and `+36.0 pp` (KO) gloss coverage above real dictionaries (`+26.7 pp` overall), rescuing `44` cases.]
]

#v(3pt)
#block(breakable: false)[
  #styled-table(
    columns: (1.45fr, 0.75fr, auto, auto, auto, auto, auto),
    align: (left, left, right, right, right, right, right),
    header: ("Factorial Cell", "Lang", "Reading", "Lemma", "Gloss Cov.", "Exact All-3", "p50 / p99 (ms)"),
    [Legacy + Fallback], [Overall], [56.7%], [12.7%], [0.0%], [0.0%], [`0.214 / 2.844`],
    [Legacy + Real Dict], [ZH / JA / KO], [92 / 54 / 100%], [88 / 48 / 58%], [88 / 48 / 58%], [88 / 46 / 58%], [`0.183 / 1.536`],
    [Modern + Fallback], [Overall], [66.0%], [64.0%], [0.0%], [0.0%], [`0.590 / 1.608`],
    [*Modern + Real Dict*], [*ZH (50)*], [*92.0%*], [*88.0%*], [*88.0%*], [*88.0%*], [`0.127 / 0.291`],
    [*Modern + Real Dict*], [*JA (50)*], [*98.0%*], [*92.0%*], [*92.0%*], [*92.0%*], [`0.717 / 1.569`],
    [*Modern + Real Dict*], [*KO (50)*], [*100.0%*], [*96.0%*], [*94.0%*], [*94.0%*], [`0.620 / 1.160`],
    [*Modern + Real Dict*], [*Overall (150)*], [*96.7%*], [*92.0%*], [*91.3%*], [*91.3%*], [*`0.521 / 1.400`*],
  )
  #v(-3pt)
  #text(size: 7.3pt, fill: muted)[*Table 4.* 2×2 NLP factorial accuracy and calibrated latency (3,000 timed lookups). *Mandarin client/server audit (`n=50`):* browser `pinyin-pro` v3.29.5 vs server `CC-CEDICT` achieved *86.0%* exact (`43/50`) and *90.0%* toneless (`45/50`) agreement, with `96.0%` vs `92.0%` ground-truth reading accuracy (`+4.0 pp [-6.0, +14.0]`).]
]

= 5. `v2` Expansion: 9-Model SOTA Sweep, VAD Recovery & Vocal Music (+10,800 Runs)

To test 2025–2026 open-weight speech models and close both `v3.3.0` validation gaps, we executed *2,880 Modal CPU runs (\$0.1139)* and *7,920 Modal GPU runs (\$2.3461)* — bringing the archive to *22,680 total runs across 9 distinct models (\$3.21 cumulative, 0 failures)*.

#block(breakable: false)[
  #align(center)[#image("assets/v2_sota_model_comparison.png", width: 98%)]
  #v(-4pt)
  #text(size: 7.3pt, fill: muted)[*Figure 6.* Corpus CER (%) across active-speech music SNRs (`Clean` to `−5 dB`) comparing `v1` baselines against five `v2` GPU models (`Qwen3-ASR-1.7B`, `Qwen3-ASR-0.6B`, `FireRedASR-AED-L`, `Parakeet-TDT-CTC-0.6B-JA`, and causal streaming `Nemotron-3.5-Streaming-0.6B`).]
]

#v(2pt)
#block(breakable: false)[
  #styled-table(
    columns: (0.7fr, 1.85fr, auto, auto, auto, auto, auto, auto, auto),
    align: (left, left, right, right, right, right, right, right, right),
    header: ("Lang", "Model (Runtime)", "Clean", "+20 dB", "+10 dB", "+5 dB", "0 dB", "−5 dB", "p50 RTF"),
    [*ZH*], [`Qwen3-ASR-1.7B` (A10G `bf16`)], [*6.55%*], [7.34%], [7.43%], [8.19%], [*10.31%*], [*17.17%*], [`0.0638`],
    [*ZH*], [`Qwen3-ASR-0.6B` (A10G `bf16`)], [6.96%], [*7.15%*], [*7.34%*], [*7.98%*], [11.03%], [20.15%], [`0.0619`],
    [*ZH*], [`FireRedASR-AED-L` (A10G `bf16`)], [8.93%], [8.55%], [9.08%], [10.27%], [13.91%], [21.37%], [`0.0525`],
    [*ZH*], [`Paraformer-zh int8` (CPU 4T)], [9.96%], [10.31%], [12.27%], [15.65%], [25.56%], [46.78%], [`0.0293`],
    [*ZH*], [`Nemotron-3.5-Stream-0.6B` (L40S)], [20.49%], [19.89%], [21.68%], [25.18%], [32.04%], [46.26%], [`0.0425`],
    [*JA*], [`Qwen3-ASR-1.7B` (L40S `bf16`)], [*4.83%*], [*4.92%*], [*5.52%*], [*5.92%*], [7.60%], [16.35%], [`0.0455`],
    [*JA*], [`Parakeet-TDT-CTC-0.6B-JA` (L40S)], [5.44%], [5.73%], [5.60%], [6.08%], [*7.28%*], [*13.32%*], [*`0.0043`*],
    [*JA*], [`Nemotron-3.5-Stream-0.6B` (L40S)], [14.34%], [14.51%], [15.71%], [17.65%], [24.32%], [39.22%], [`0.0328`],
    [*KO*], [`Qwen3-ASR-1.7B` (L40S `bf16`)], [*4.89%*], [*4.96%*], [*5.15%*], [*5.66%*], [*8.04%*], [*14.98%*], [`0.0499`],
    [*KO*], [`Qwen3-ASR-0.6B` (A10G `bf16`)], [6.16%], [5.96%], [6.32%], [7.31%], [10.56%], [20.33%], [`0.0827`],
    [*KO*], [`Nemotron-3.5-Stream-0.6B` (L40S)], [10.83%], [11.19%], [12.22%], [13.95%], [19.58%], [35.50%], [`0.0332`],
  )
  #v(-3pt)
  #text(size: 7.2pt, fill: muted)[*Table 5.* `v2` Corpus CER (%) and mean per-SNR `p50` inference RTF (reference bounds). `Qwen3-ASR-1.7B` cuts ZH `−5 dB` by *−18.99 pp* vs `Whisper large-v3-turbo` ($p<0.0001$). Causal streaming `Nemotron-3.5-Streaming` trails `turbo` by *+5.85 to +17.30 pp* even after stripping locale tags—empirically justifying speculative VOD lookahead. `Paraformer-zh int8` is 1.18–1.56× faster than `SenseVoiceSmall-int8` on CPU but loses across every SNR (*+2.91 to +19.10 pp*, $p<0.0001$).]
]

#v(1pt)
#block(breakable: false)[
  #align(center)[#image("assets/v2_vad_recovery.png", width: 73%)]
  #v(-4pt)
  #text(size: 7.0pt, fill: muted)[*Figure 7.* Closed-loop `v3.3.0` Silero VAD recovery (`12.0s/0.30` vs `4.0s/0.45`, `1,080` rows). Pooled Δ: *−1.51 pp* Clean, *−5.16 pp* `+5 dB`, *−7.50 pp* `0 dB` (all $p<0.0001$; empty dropouts `23 → 1`).]
]

#v(1pt)
#block(breakable: false)[
  #align(center)[#image("assets/v2_vocal_vs_instrumental.png", width: 75%)]
  #v(-4pt)
  #text(size: 7.0pt, fill: muted)[*Figure 8.* Vocal music (`MUSAN vocals=Y`) vs instrumental (`vocals=N`, `1,080` rows). Pooled Δ: *+0.76 pp* (`+10 dB`), *+1.86 pp* (`+5 dB`), *+7.74 pp* (`0 dB`; *+12.74 pp* ZH, *+0.52 pp* insertion bump).]
]

#v(3pt)
= 6. Closed-Loop `v3.3.1` Fixes, Limitations & Disclosure

- *Shipped & Verified (`lookahead.py`):* `VAD_THRESHOLD` `0.45 → 0.30`, `VAD_MIN_SILENCE_DURATION_SEC` `0.22 → 0.35`, `VAD_MAX_SPEECH_DURATION_SEC` `4.0 → 12.0` (verified in `V2-A`); `LOOKAHEAD_HORIZON_SEC` `120.0 → 60.0` with horizon-scaled sliver guards; `audio_filter="none"` confirmed default; language-aware routing notes (`SenseVoiceSmall-int8` zero-GPU ZH default; `Qwen3-ASR-1.7B` / `Parakeet-TDT-CTC-0.6B-JA` for GPU heavy music).
- *Remaining Limitations:* FLEURS is clean studio read speech (not spontaneous overlapping drama dialogue); linear constant-SNR mixing omits dynamic studio ducking and CJK-language OST vocals (MUSAN `vocals=Y` is predominantly English); `Nemotron-3.5-Streaming` is causal without future right context; Whisper ran greedy `beam_size=1`; NLP held-out sample is `n=50`/language with no external human learner study yet.
- *AI-Assisted Disclosure:* AI coding and writing assistants were used for implementation scaffolding, test generation, and prose editing. All experimental design, data splits, statistical analyses, citations, and final claims were independently verified by the author.

= 7. Verified Primary-Source References

#set text(size: 7.6pt)
#set par(leading: 0.46em, spacing: 0.38em)

1. Conneau, A., Ma, M., Khanuja, S., Zhang, Y., Axelrod, V., Dalmia, S., Riesa, J., Rivera, C., & Bapna, A. (2022). *FLEURS: Few-shot Learning Evaluation of Universal Representations of Speech*. IEEE SLT 2022, arXiv:2205.12446.
2. Snyder, D., Chen, G., & Povey, D. (2015). *MUSAN: A Music, Speech, and Noise Corpus*. arXiv:1510.08484 (OpenSLR SLR17, CC-BY-4.0).
3. An, K., et al. (2024). *FunAudioLLM: Voice Understanding and Generation Foundation Models for Natural Interaction Between Humans and LLMs*. arXiv:2407.04051.
4. Radford, A., Kim, J. W., Xu, T., Brockman, G., McLeavey, C., & Sutskever, I. (2023). *Robust Speech Recognition via Large-Scale Weak Supervision*. ICML 2023, arXiv:2212.04356.
5. McCann, P. O. (2020). *fugashi, a Tool for Tokenizing Japanese in Python*. NLP-OSS Workshop, EMNLP 2020, pp. 44–51, arXiv:2010.06858.
