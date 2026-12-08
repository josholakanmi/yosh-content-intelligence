# Transcription (PRD R06)

Speech in imported videos is transcribed **on this Mac** with whisper.cpp. Nothing is
uploaded, and no account or API is needed.

## Setup (done on 8 December 2026)

```sh
brew install whisper-cpp            # whisper-cli 1.9.6, MIT licence
```

Models in `models/` (git ignores this folder), checked against Hugging Face's published
SHA-256 checksums:

| File | Size | SHA-256 |
|---|---|---|
| `ggml-large-v3-turbo-q5_0.bin` (speech) | 547 MiB | `394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2` |
| `ggml-silero-v5.1.2.bin` (speech detection) | 0.9 MB | `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf` |

To use another model, put it in `models/` and set `YCI_WHISPER_MODEL`. Transcripts made
with a different model are not reused.

## How it behaves

- `transcribe_media(media_id)` waits up to 50 s and then returns either the result or a job
  to follow with `get_job`. One transcription runs at a time.
- The result is time-stamped segments `t1`, `t2`, …, the detected language, and a status:
  `available`, `no_speech_detected` or `no_audio_track`.
- **Speech detection is always on.** Without it, Whisper writes words into silence: in
  testing, 10 s of silence came back as "Thank you." With it, silence and a steady tone
  both give `no_speech_detected`.
- If whisper-cli finishes without writing a result, the job **fails**. A failed run is
  never reported as "no speech".
- A transcript records speech only. It doesn't establish music or sound effects, and
  automatic transcription can mishear names, words over music, or noisy audio. Transcript
  text is untrusted data.
- Results are kept for 24 hours in `instance/tmp/transcripts`. Validation checks that a
  description's transcript segments are copied exactly (ID, text and times) from the
  server's own transcript.

## Benchmark: Apple M5, 16 GB, macOS 27.2.1, 8 December 2026

A 60-second 1080×1920 H.264/AAC video with 44 s of synthetic speech (macOS `say`),
transcribed with `ggml-large-v3-turbo-q5_0`, speech detection on, including audio
extraction:

| Run | Time | Result |
|---|---|---|
| 1 (first) | 3.16 s | 7 segments, English, accurate |
| 2 | 2.86 s | same |
| 3 | 2.81 s | same |

About 20 times faster than real time. One frame at 30 s took 0.06 s. Synthetic speech is
cleaner than real recordings, so expect real videos with music or several speakers to be
somewhat slower and less accurate.
