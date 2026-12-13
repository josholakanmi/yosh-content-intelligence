# Niche research and full-frame measurement

Restart the Yosh MCP process after installing the changes. Check that the client lists `research_niche`. No new Python packages or network service are required. FFmpeg and ffprobe must be on the server PATH.

## Automatic Astra review with a ChatGPT subscription

Restart the MCP after upgrading. Run `get_auto_review_status` and look for `codex_cli`, `chatgpt`, `gpt-6.3-astra` and `paid_api_fallback: false`. This checks the installed CLI and login without a model request. If needed, run `codex login` using ChatGPT in a terminal. Set `YCI_CODEX_CLI` to the full executable path if the launcher cannot find Codex. Set `YCI_AUTO_REVIEW=off` to measure locally without model requests.

The only automated model route is the official Codex CLI. Yosh checks the login before every request, removes API credentials from the child environment, ignores user configuration and forces ChatGPT login. It stops on failed authentication or quota errors. No direct API or MCP sampling fallback remains. Usage counts against your subscription. Check account settings for any separately enabled credits or usage charges.

Supply `mode` to `research_niche` with an imported file or `analyse_post_frames` with a previously saved post. Every mode measures every source frame locally.

| Mode | Frames sent to Astra |
|---|---|
| `smart` (default) | First, last, possible cuts and roughly every 500 ms in the first three seconds, then every 2.5 seconds |
| `deep` | First, last, possible cuts, detected audio onsets, larger visual changes and roughly every 125 ms initially, then every 500 ms |
| `exhaustive` | All decoded frames, including repeats |

Smart and Deep use change and time heuristics. Brief changes to small text can be missed. Use Exhaustive when every frame needs semantic review. Up to 24 JPEGs are attached per CLI request, followed by an overall synthesis. A 60-second, 30 fps Exhaustive run normally needs 75 batch requests and one synthesis. Invalid responses may trigger a retry. Long recordings can consume substantial subscription allowance.

Frames, timed local speech when available, audio levels and review context go to ChatGPT. The installed CLI supports image attachments. No raw sound is attached. Sound hook judgements are limited to measured levels and optional local Whisper speech recognition. The model cannot reliably identify music or specific effects from those measurements. No post URLs or original filenames are added to the prompt. Use only content authorised for this processing.

Only posts paired with imported media are eligible. The server does not scan your drive or download videos from links. Review starts after decoding. Poll `get_job` and check `result.automatic_review`, `review_error` and `sync_pending` even if the measurement job finished. To resume, call `analyse_post_frames` with the same media and mode. Completed batches are reused. Keep the MCP running while jobs finish.

Each post stores the current `analysis.automatic_review.verdict`, mode, selected frame count, batch indices, transcript status and evidence. Prior modes remain under `analysis.review_history`. The `frames` array is shared across modes, so `frames_described` is cumulative. Use the mode's batch indices for exact coverage. Saved manual descriptions take priority. All assessments are creative hypotheses.

## Start a session

> Set my research niche to Home office. Inspect each individual post I share in the Yosh extension. Save every reading, and tell me which posts still need local media.

1. Call `set_research_niche(niche="Home office")` once per server session. Each subsequent `inspect_selected_tab` call on a supported post saves a reading. A niche passed directly to the inspection overrides that selection for one call. Clear with `set_research_niche(niche=null)`. Sharing a tab alone does not run a tool.
2. Alternatively, call `research_niche` with a niche, query, and arrays of public URLs or recent Yosh observation IDs. This records supplied results, including an empty run. It does not crawl the web. Use a unique run_id per request and reuse it only for identical retries.
3. Use `list_research_niches`, `list_research_posts` and `get_library_status` to find the saved IDs and JSON path. A link alone has status `media_required`.
4. Import authorised local footage or a still with `import_media`. Supply its media_id with one link in `research_niche`, or attach it later with `analyse_post_frames(niche, post_id, media_id)`. The caller is responsible for matching the file to the correct post.
5. Poll `get_job` until automatic review finishes. Steps 6 and 7 are optional manual checks. Use `cancel_frame_analysis` to request cancellation. Repeat the analysis call with the same media to resume after interruption. The decoder replays from the beginning for exact timing and skips previously checkpointed writes. Jobs are process-local. Restart interrupted jobs manually.
6. Page through `get_frame_range` and `view_research_frames` in groups of 1–24. Use `listen_research_audio` for up to 15 seconds of WAV when the client supports audio. Use `transcribe_media` separately for speech.
7. Call `save_frame_review` with the current version, observed descriptions and findings. Use zero-based inclusive ranges. Pass an empty list for unused sections. Confirm reviewed coverage with `list_research_posts`.

Example review payload for one frame, with placeholder identifiers

```json
{
  "niche": "Home office",
  "post_id": "youtube:example",
  "version": "replace-with-the-returned-version",
  "descriptions": [{"index": 0, "visual": "A wide shot of a finished desk.", "ocr": ["£30 desk reset"]}],
  "findings": [{"kind": "text_hook", "first_frame": 0, "last_frame": 0, "finding": "The visible budget sets a concrete constraint.", "suggested_test": "Compare budget-first and time-first titles."}]
}
```

## Understanding results

The `frames` array belongs to each item. Every decoded frame records presentation time, time base, duration when available, mean RGB, approximate brightness, change from the previous frame and a possible scene boundary. The measurements use a 32 by 18 proxy. Audio RMS uses mono samples relative to the beginning of the decoded audio. Track offsets may affect alignment. A level rise or a hard cut is only a candidate cue.

`measured` means decoder coverage passed. Check `frames_described` independently. Automatic review requires Codex CLI signed into ChatGPT. Missing descriptions are null. The extension does not download media or perform continuous monitoring. A review is interpretation, not proof of performance.

## Files and recovery

The default folder is `%USERPROFILE%\Documents\Yosh Intelligence\Research`. Set the server environment variable `YCI_RESEARCH_ROOT` to choose a writable directory. Changing it selects a separate library. A JSON file such as `home-office.json` is generated for each niche. The shared hidden-name SQLite file stores all niches and frame checkpoints. Back up the whole directory with the server stopped.

The original temporary observation cache retains its normal lifetime. Explicit research saves are durable copies of selected public fields, including captions, creators and metrics. Save only material you can retain. No automatic expiry or per-post erasure is implemented for these copies. Deleting a JSON file alone does not remove SQLite records. Keep the folder private.

If `sync_pending` is true, close applications locking the file or move an externally edited copy aside. Call `get_library_status` to retry. The server also retries pending writes on startup. JSON updates occur on capture, analysis start, completion or handled failure, and review save. Intermediate measurement checkpoints are stored in SQLite every 240 frames. Automatic review checkpoints every batch, refreshing JSON every ten batches and at completion or handled failure.

## Verify

Run `.venv\Scripts\python.exe -m unittest discover -s tests -p test_research.py -v` from the repository root. Tests create temporary media, a simulated selected tab and disposable research folders.


The optional live test uses real subscription allowance. Run `.venv\Scripts\python.exe tests/live_subscription.py` to run all three modes with a disposable 12-frame synthetic fixture. The normal unit suite sends no model requests.
