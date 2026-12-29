# Private Local ASR Evaluation Clips

This directory holds local, git-ignored drama and anime audio clips plus a private `manifest.json` for reproducible CER/WER/RTF benchmarking via `pinyin-stream eval --asr-manifest evals/private/manifest.json`.

All media files (`*.wav`, `*.mp3`, `*.mp4`, `*.mkv`, `*.srt`, etc.) and `manifest.json` are excluded by `.gitignore` so copyrighted clips and transcripts remain strictly local while anonymized numeric scorecards (CER, WER, RTF, error type distribution, and latency gate pass rate) can be committed to `docs/benchmarks/`.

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

### Fields

| Field | Type | Description |
| --- | --- | --- |
| `id` | `string` | Anonymized clip identifier written to scorecards (no show titles or filenames). |
| `language` | `"zh" \| "ja" \| "ko"` | Target ASR language code. |
| `audio_path` | `string` | Path to local audio/video clip (absolute or relative to `manifest.json`). Never exported. |
| `reference_text` | `string` | Ground-truth transcript for CER/WER scoring. Never exported to scorecards. |
| `condition_tag` | `"clean_dialogue" \| "ost_background" \| "fast_overlap" \| "whisper" \| "slang_neologism"` | Acoustic or linguistic difficulty category. |

## Running Private ASR Benchmarks

```bash
uv run --no-sync python -m asr_sidecar eval \
  --version-tag v3.0.0-baseline \
  --asr-manifest evals/private/manifest.json \
  --json-out ../docs/benchmarks/v3.0.0_asr_baseline.json \
  --md-out ../docs/benchmarks/v3.0.0_asr_baseline.md
```

Every clip is checked against the hard real-time latency gate (`RTF < 0.25`) across engines (`sensevoice`, `whisper-cuda`) and audio filters (`none`, `speech`).
