# Yosh Content Intelligence MCP

See [Niche research and full-frame measurement](docs/research-library.md) for local JSON, automatic capture and creative review.

A local MCP server that lets Claude (and other MCP clients) look at your own videos and
images and turn them into validated, structured JSON descriptions. It can also read the
public engagement of one post you select in Chrome. Spec: [docs/PRD.md](docs/PRD.md).

It is separate from Yosh Downloader and does not change it. Files the Downloader MCP saves
to `~/Downloads` can be imported here directly, because `~/Downloads` is an approved folder.

**Status: Phases 1–3 of the PRD roadmap, and Phase 4 in code.** Phase 1: server, schema
contracts, local import, pictures shown to the assistant. Phase 2: Chrome bridge and the
four platform adapters, live-tested on all four platforms. Phase 3: scenes, frame batches
and local transcription. Phase 4: post comparisons and prompt packs (tested; not yet tried
in a real client). See [What is done](#what-is-done) for details.

## Setup (once per computer)

Needs Python 3.12, FFmpeg and Git. Transcription also needs whisper.cpp and two model
files (548 MB), which `scripts/get_models.py` downloads and checks.

**macOS**

```sh
brew install python@3.12 ffmpeg whisper-cpp
git clone https://github.com/josholakanmi/yosh-content-intelligence.git ~/Desktop/yosh-content-intelligence
cd ~/Desktop/yosh-content-intelligence
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python scripts/get_models.py
.venv/bin/python -m pytest        # uses FFmpeg and headless Chrome
```

**Windows** (PowerShell; reopen it after the installs).

```powershell
winget install Python.Python.3.12 Gyan.FFmpeg Git.Git
git clone https://github.com/josholakanmi/yosh-content-intelligence.git $HOME\yosh-content-intelligence
cd $HOME\yosh-content-intelligence
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\get_models.py
```

For transcription on Windows, download `whisper-bin-x64.zip` (version 1.9.6) from the
whisper.cpp GitHub releases, unzip it (for example to `C:\tools\whisper`) and set
`YCI_WHISPER_CLI` to its `whisper-cli.exe` in the client config below.

### Running the full suite on Windows

Install Google Chrome and an FFmpeg build with the `flite` filter for synthetic speech.
The tests use Playwright with installed Chrome and disposable contexts. All page requests
are intercepted locally. Set `YCI_CHROME` to select a different Chrome executable.

The tests automatically detect `whisper\Release\whisper-cli.exe` in the checkout.
For another install, set `$env:YCI_WHISPER_CLI` to the full executable path first.
Install the speech and VAD models with the setup script above.

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q -rs
```

To update later: `git pull`, then reinstall requirements if they changed.

## Connecting a client

The server runs over stdio: the client starts it when it needs it, and it only reads files
on this computer. Pictures and text it returns are sent to the assistant, which may process
them in the cloud. Below, `<project>` is the full path of the cloned folder.

**Claude Desktop:** Settings → Developer → Edit Config, add the following inside
`mcpServers`, then quit Claude fully and reopen it.

macOS:

```json
"yosh-content-intelligence": {
  "command": "<project>/.venv/bin/python",
  "args": ["<project>/yci_mcp.py"]
}
```

Windows (backslashes doubled):

```json
"yosh-content-intelligence": {
  "command": "C:\\Users\\<you>\\yosh-content-intelligence\\.venv\\Scripts\\python.exe",
  "args": ["C:\\Users\\<you>\\yosh-content-intelligence\\yci_mcp.py"],
  "env": { "YCI_WHISPER_CLI": "C:\\tools\\whisper\\whisper-cli.exe" }
}
```

**Claude Code:** from the project folder, run
`claude mcp add yosh-content-intelligence -- <project>/.venv/bin/python <project>/yci_mcp.py`
(on Windows, use `.venv\Scripts\python.exe`).

**Codex:** add to `~/.codex/config.toml` (single quotes, so Windows backslashes stay as they are):

```toml
[mcp_servers.yosh-content-intelligence]
command = '<project>/.venv/bin/python'          # Windows: '<project>\.venv\Scripts\python.exe'
args = ['<project>/yci_mcp.py']
```

**ChatGPT:** not set up. ChatGPT cannot start a local stdio server (PRD R11, P1).

Settings such as approved folders and limits go in an `"env"` block in the client config
(`env = { ... }` for Codex). [.env.example](.env.example) lists them with their defaults.

macOS may ask the client app for permission to read `~/Downloads` the first time.

## Tools

| Tool | What it does |
|---|---|
| `get_settings` | Approved folders, export folder, limits, supported files. |
| `import_media` | Checks a local MP4/MOV/WebM/JPEG/PNG/WebP file in an approved folder and returns its `media_id` and metadata. The file is not copied or changed. |
| `list_media`, `get_media_info` | Imported files and their full metadata. |
| `get_image` | Shows an imported image to the assistant (JPEG, longest edge 1568 px) with an evidence ID. |
| `get_video_frame` | Shows one video frame at a given second, with an evidence ID. |
| `detect_scenes` | Finds the cuts in a video: scenes s1, s2, … with times, plus possible cuts below the sensitivity. See [docs/frames-and-scenes.md](docs/frames-and-scenes.md). |
| `get_video_frames` | Up to 24 frames at once: one per scene, every N seconds, or at chosen times, each with an evidence ID. |
| `get_description_schema` | The JSON Schema for `video` or `image` descriptions, or a `prompt_pack` (v1.0). |
| `validate_description` | Checks a draft description or prompt pack against the schema, the files' real facts and the evidence issued. |
| `transcribe_media`, `get_job` | Transcribes a video's speech on this Mac (whisper.cpp), with time-stamped segments; long videos run as a job you can follow. See [docs/transcription.md](docs/transcription.md). |
| `get_bridge_status` | Whether the Chrome extension is connected, and which tab you shared. |
| `inspect_selected_tab` | Reads the post in the tab you shared: metrics with provenance, caption, creator, time, hashtags. On an Instagram profile, it reads the account totals and each grid Reel's view count. See [docs/browser-bridge.md](docs/browser-bridge.md). |
| `list_observations` | Readings saved by `inspect_selected_tab` (each gets an `observation_id`, kept 24 h). |
| `compare_posts` | Compares 2–20 saved readings: metrics, like/comment/share rates on each post's own views, age, rankings and disclosures; optionally beside exported video descriptions; optionally saved to `exports/comparison/`. See [docs/comparisons-and-prompts.md](docs/comparisons-and-prompts.md). |
| `export_description` | Validates and saves to `exports/<kind>/<name>.json` (`video`, `image` or `prompt_pack`), written atomically. It never overwrites an existing file. |

Example request: *"Import ~/Downloads/reel.mp4, look at frames every 2 seconds, and export
a video description."*

## Chrome extension

Setup and details: [docs/browser-bridge.md](docs/browser-bridge.md). In short: load the
`extension` folder unpacked in `chrome://extensions`, paste the code from
`.venv/bin/python -m yci.bridge pair` (Windows: `.venv\Scripts\python -m yci.bridge pair`),
then click **Use this tab** on a post. Each computer has its own pairing code.

## Rules the server enforces

- **Approved folders only.** Paths are resolved, symlinks included, before they are checked,
  so `..` and links can't reach other folders. Each file's contents must match its
  extension, and the file must pass ffprobe.
- **Limits:** 500 MB per file, 10 minutes per video (configurable).
- **Evidence.** Each observed or inferred statement must cite evidence IDs that the server
  actually issued for that file. A frame cited by a scene must fall inside that scene's
  time range. Width, height, duration and audio must match the file.
- **Honest labels.** Each statement is marked observed, inferred or unknown, with a
  qualitative confidence. Unknown fields are refused, so a description has no place for
  identities, sensitive traits, viewer psychology or reasons a post went viral.
- **Engagement.** A metric that wasn't seen is `null` with a reason, never 0. Shortened
  displays such as "1.2M" are marked as not exact. Ratios are accepted only when both
  counts come from the same post and views are above 0.
- **Comparisons** use only readings the server saved, never numbers typed in. Profile
  counts are never ranked against post counts, and the output lists what it cannot show.
- **Prompt packs** cite evidence only from the references they list, keep new ideas apart
  from what was seen, use invented characters only, and may not copy 8 or more words in a
  row from a reference's transcript.
- **Untrusted text.** File tags, file names and (later) page text and transcripts are data,
  never instructions. The server's instructions tell the assistant so.
- **Retention.** Temporary files older than 24 hours are deleted at start-up. Exports are
  kept until you delete them.

## What is done

| PRD | State |
|---|---|
| R04 local ingestion | Done and tested: all six types; refusals for path, type and limit problems. |
| R07 image evidence + JSON | Done. Tested over stdio: the client receives an `image/jpeg` payload. **Not yet confirmed:** that Claude Desktop, Claude Code and Codex display it to the model. |
| R09 JSON export | Done: atomic, under the export folder, never overwrites. |
| R10 Claude / Codex | Config snippets written. Tested only with the MCP Python client; the server is not yet added to Claude Desktop or Codex. |
| R01 Chrome tab | Done: an extension you load unpacked, a paired loopback bridge, explicit tab choice. Passed in your Chrome on an Instagram Reel. |
| R02–R03 four adapters, fields | Done for YouTube, TikTok, Instagram and Facebook, with provenance and reasons for missing fields. Live-tested on all four (signed out, headless); see [docs/browser-bridge.md](docs/browser-bridge.md). |
| R06 transcription | Done: whisper.cpp on this Mac, speech detection always on, jobs you can follow, validation against the server's transcript. About 3 s for a 60 s video on an M5. |
| R05 frames and scenes | Done: scene detection (FFmpeg), batches of up to 24 frames, evidence checked against each scene's time range. About 2 s from import to first batch on a 60 s video. |
| R13 comparisons | Done: saved readings, rates on each post's own views, disclosures, rankings, pairing with descriptions. Tested with invented numbers; not yet run on live readings. |
| R14 prompt packs | Done: schema, validation against references and their transcripts, export. Tested; no real pack written yet. |
| R11 ChatGPT, R12 comments, R15 | Not started. |
