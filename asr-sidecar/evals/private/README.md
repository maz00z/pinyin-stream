# Private Local ASR Evaluation Clips

This directory holds local, git-ignored drama and anime audio clips plus a private `manifest.json` for reproducible CER/WER/RTF benchmarking via `pinyin-stream eval --asr-manifest evals/private/manifest.json`.

All media files (`*.wav`, `*.mp3`, `*.mp4`, `*.mkv`, `*.srt`, etc.) and `manifest.json` are excluded by `.gitignore` so copyrighted clips and transcripts remain strictly local while anonymized numeric scorecards (corpus CER, macro CER, error taxonomy, applicable WER, inference & pipeline RTF, and latency gate pass rate) can be committed to `docs/benchmarks/`.

## Manifest Schema (`manifest.json`)

```json
{
  "clips": [
    {
      "id": "zh_clean_01",
      "language": "zh",
      "audio_path": "clips/zh_clean_01.wav",
      "reference_text": "今天没时间喝手冲咖啡。",
      "condition_tag": "clean_dialogue"
    },
    {
      "id": "ja_ost_01",
      "language": "ja",
      "audio_path": "clips/ja_ost_01.wav",
      "reference_text": "今日は本当にありがとう。",
      "condition_tag": "ost_background"
    }
  ]
}
```

### Fields & Validation Guarantees

| Field | Type | Description |
| --- | --- | --- |
| `id` | `string` | Unique anonymized clip identifier written to scorecards (duplicate IDs raise `ValueError` immediately). |
| `language` | `"zh" \| "ja" \| "ko"` | Target ASR language code (`wer` is computed for spaced `ko` and marked `wer_applicable=false` / `null` for unspaced `zh`/`ja`). |
| `audio_path` | `string` | Path to local audio/video clip (absolute or relative to `manifest.json`). Never exported. |
| `reference_text` | `string` | Ground-truth transcript for CER/WER scoring. Never exported to scorecards. |
| `condition_tag` | `"clean_dialogue" \| "ost_background" \| "fast_overlap" \| "whisper" \| "slang_neologism"` | Acoustic or linguistic difficulty category. |

## 4-Way Audio Filter Ablation

`run_asr_eval()` supports four deterministic `ffmpeg` filter modes:

- `none`: raw 16 kHz mono decode
- `bandpass`: `highpass=f=80,lowpass=f=7600`
- `dynaudnorm`: `dynaudnorm=f=150:g=15:p=0.9`
- `speech`: `highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9`

## Running Private ASR Benchmarks

```bash
uv run --no-sync python -m asr_sidecar eval \
  --version-tag v3.3.0-ost-eval \
  --asr-manifest evals/private/manifest.json \
  --eval-filters none,bandpass,dynaudnorm,speech \
  --json-out ../docs/benchmarks/v3.3.0_asr_eval.json \
  --md-out ../docs/benchmarks/v3.3.0_asr_eval.md
```

Every clip is checked against the real-time latency gate (`pipeline p95 RTF < 0.25`) and strict decode integrity (`failed_decode_count == 0`). Empty or errored decodes are marked `decode_failed`, excluded from RTF aggregations, and fail the gate unconditionally.
