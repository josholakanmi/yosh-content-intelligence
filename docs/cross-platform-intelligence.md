# Yosh Content Intelligence — Cross-platform research roadmap

**Proposed PRD addendum · 13 December 2026 · Target location `docs/cross-platform-intelligence.md`**

Build a Windows-first research assistant that answers three questions for a creator. What is changing in my niche? What evidence supports that conclusion? What original content should I test next on each platform?

Keep the existing Python MCP and Yosh Chrome extension. Require no vidIQ account, plugin, dataset or subscription. Keep research usable without a particular model or a paid API. An MCP client such as Astra can interpret results and draft creative work.

## 1. First release

A creator chooses a niche and researches posts from YouTube, Instagram, TikTok and Facebook. Every research run automatically updates that niche's local JSON file. The creator can open it without the MCP, follow each original link, review hooks and inspect every available frame. After restarting the PC, they can reopen the project, trace claims to evidence and delete the project.

**Ship this workflow before adding automated discovery.** It tests the entire path from Chrome to durable research without depending on unattended browsing, credentials or a dashboard.

### Implementation map

Read [the PRD](PRD.md), [browser bridge](browser-bridge.md) and [comparison contracts](comparisons-and-prompts.md) before changing behaviour. Keep R11 client verification, R12 comment research and R15 optional dashboard work distinct.

| Existing component | Development decision |
|---|---|
| `yci/server.py`, `yci/tools.py`, `yci/service.py` | Follow the existing tool registration and validation pattern. Add a research service behind thin MCP handlers. Keep existing tool names and response contracts stable. |
| `yci/bridge.py`, `yci/social/`, `extension/` | Retain pairing and explicit tab selection. Reuse the four platform adapters and their reasons for missing values. Add a save action with a project picker. |
| `yci/schemas.py`, media, scenes and transcription | Reuse evidence IDs, timestamped transcripts and validation for creative analysis. Keep original media in approved folders. |
| Separate local project `~/yosh-content-intel/yosh_mcp/` | Review `server.py`, `db.py`, `analysis.py`, `cli.py` and platform adapters. Port tested watchlist, snapshot, reporting and hook logic selectively. The main repo must run without this checkout. |

Do not merge the two servers wholesale. Preserve the existing 24-hour observation lifetime and the 2–20 input contract of `compare_posts`. The research library has its own storage rules. Saving a reference does not extend permission to keep the underlying data.

## 2. Build tickets in dependency order

### YCI-01 — Project storage and source rules

Add a versioned SQLite database under the configured per-user application data directory. Keep it outside the repository. Enable foreign keys, transactional migrations and a single-writer strategy. Use UTC timestamps and parameterised queries.

| Table | Minimum fields and constraints |
|---|---|
| projects | id, name, created_at, settings_json |
| creators | id, platform, native_id, display_name, canonical_url. Unique by platform and native_id when available. |
| posts | id, platform, native_id, canonical_url, creator_id, format, published_at. Deduplicate by stable platform ID with canonical URL fallback. |
| project_posts | project_id, post_id, saved_at, user_note. Unique project and post pair. |
| observations | id, post_id, source_type, source_ref, captured_at, expires_at, policy_version, capture_key. Unique capture_key for retries. |
| measurements | observation_id, metric, value, unit, raw_label, missing_reason, precision. Unique metric per observation. |
| findings | id, project_id, kind, text, method_version, created_at, review_status |
| finding_evidence | finding_id, observation_id, evidence_ref. Keep references resolvable or mark the finding stale. |

Define retention, refresh, permitted calculations and export rules per source. Distinguish selected-tab readings, authorised APIs, creator exports and user notes. When persistence is unclear, keep only permitted references and user notes. Never store browser cookies, tokens, full page HTML or private messages in the database or logs.

**Done when** a repeated save is idempotent, a later capture creates a separate observation, zero differs from unavailable, and deleting one project preserves records still used by another. Expiry removes restricted data and invalidates dependent claims even if the PC was offline at the expiry time.

### YCI-01A — Automatic local JSON library by niche (required for release)

Use one human-readable UTF-8 JSON file per niche across all platforms. Default to `%USERPROFILE%\Documents\Yosh Intelligence\Research\<niche-slug>.json` on Windows. Let the user change the root. Examples include `ai-automation.json` and `home-office.json`. No manual export step. Keep the full breakdown inside each file so it remains useful outside the app.

1. Resolve the niche from the request or active project before collecting content. Ask once if ambiguous. Persist a stable niche ID and Windows-safe slug. Reject path traversal, reserved names and collisions. Never silently mix niches.
2. On every research run, including scheduled and browser-assisted research, record a unique run ID, query, scope, UTC timestamps, status, counts and errors. Update the file even when there are no matches. A read-only lookup does not create a new run.
3. Save each discovered item immediately with its original public content URL, canonical URL, platform, native post ID, creator, publication time, format, source, capture time and analysis status. Strip tracking and secret parameters while retaining the post identifier. Require a working source reference before marking a record complete. Flag missing links for resolution without inventing URLs.
4. Upsert by platform and native ID with canonical URL fallback. A revisit adds a dated observation and preserves prior findings, titles and measurements where permitted. Retry the same run without duplicating observations. Different cross-posts retain separate links and may share a creative ID. A post relevant to multiple selected niches appears once in each applicable file.
5. Use SQLite as the transactional store and maintain the JSON as a complete portable copy of permitted research. Add tables for niches, run history, niche membership, versioned analyses, frame records and pending file writes. Commit changes and a pending revision together. Stream a consistent snapshot to a temporary file beside the destination, validate it, flush and atomically replace the destination under a per-niche lock. Never rewrite the file once per frame.
6. Refresh after discovery, completed analysis batches, run completion, correction, expiry or deletion. Report path, revision, saved counts and pending jobs. A locked file, crash or full disk must preserve the previous valid JSON, mark sync pending and retry on restart. Never report a successful save until revisions match. Detect external edits before overwriting. Apply source retention rules to all copies.

#### JSON contract

Version the schema and validate it on every write. The following fictional excerpt shows one decoded frame of a longer analysis. Production files contain every frame record. Use null with a reason for unknown values and empty arrays only for confirmed absence.

```json
{
  "schema_version": "1.0",
  "niche": {"id": "n1", "name": "Home office", "slug": "home-office"},
  "revision": 7,
  "updated_at": "2026-12-13T10:00:00Z",
  "runs": [{"id": "r7", "query": "desk makeovers", "status": "partial", "items_found": 1}],
  "items": [{
    "id": "youtube:demo123",
    "platform": "youtube",
    "content_url": "https://www.youtube.com/watch?v=demo123",
    "canonical_url": "https://www.youtube.com/watch?v=demo123",
    "format": "short",
    "observations": [{"run_id": "r7", "captured_at": "2026-12-13T09:58:00Z", "metrics": {"views": 820}}],
    "analysis": {
      "status": "partial",
      "coverage": {"frames_decoded": 1, "frames_described": 1, "total_frames": 300, "audio": "available"},
      "hooks": [
        {"type": "visual", "start_ms": 0, "end_ms": 40, "cue": "Finished desk fills the screen", "frames": [0]},
        {"type": "text", "start_ms": 0, "end_ms": 40, "cue": "£30 desk reset", "frames": [0]},
        {"type": "sound", "start_ms": 0, "end_ms": 40, "cue": "Sharp click", "audio_ref": "a1"}
      ],
      "audio_events": [{"id": "a1", "start_ms": 0, "end_ms": 40, "kind": "click"}],
      "frames": [
        {"index": 0, "pts_ms": 0, "duration_ms": 40, "scene": "s1", "visual": "Wide shot of a tidy desk", "ocr": ["£30 desk reset"], "audio_refs": ["a1"]}
      ],
      "what_works": [{"finding": "The opening shows the result immediately", "evidence": ["frame:0"], "basis": "creative_review"}],
      "what_doesnt": [{"finding": "The budget text overlaps the lamp", "evidence": ["frame:0"], "test": "Move the price to the empty left margin"}],
      "performance_verdict": "insufficient_evidence"
    }
  }]
}
```

### YCI-01B — Full creative breakdown and exhaustive frame analysis

Make deep analysis the default for every researched item with accessible, authorised media. A browser observation alone may expose only metadata. In that case save the link and available facts immediately, set `media_required`, and allow the creator to attach an approved local file later. Never infer unseen frames or unheard audio from a thumbnail or transcript.

| Layer | Required breakdown |
|---|---|
| Packaging | Title, caption, hashtags, thumbnail composition, promise, intended audience, topic, length, aspect ratio and how the opening delivers on the promise |
| Hooks | Separate visual, written and sound hooks. Include spoken opening words, music, silence, effects, text placement, entry and exit times, first frame, later re-hooks, how cues interact and when the promised payoff arrives. Distinguish absent from unavailable. |
| Story | Timestamped beats, setup, problem, escalation, demonstration, proof, payoff, transitions, loops, CTA and dead time |
| Visuals per frame | Subjects, actions, setting, framing, camera angle and motion, composition, lighting, colours, graphics, overlays, OCR text and positions, caption readability, cuts, effects and changes since the previous frame |
| Audio timeline | Timestamped speech, delivery, pauses, music changes, sound effects, loudness changes and synchronisation with cuts. Link every frame to overlapping events. |
| Response | Dated platform metrics, permitted owner analytics, retention changes, sampled audience reactions, comparison group and limitations |
| Evaluation | What works, what falls short, why, evidence references, confidence, alternative explanations, what to keep, what to change and a concrete test for the next original version |

**Frame contract.** Decode the entire authorised video in presentation order, including repeated frames. Use actual presentation timestamps and durations for variable-frame-rate media. Store zero-based frame index, precise time base and timestamp, scene ID, evidence reference, visual description, OCR, audio links and change flags. Repeated descriptions may refer to an earlier state in the same file if every frame can be reconstructed independently of external assets. Keep raw image bytes out of JSON. For a still or carousel, describe every image or slide in order. For text-only posts analyse the opening line, structure and CTA.

**Job contract.** Keep the existing 24-frame MCP response limit. Process successive bounded batches in a resumable background job, with media fingerprint, analysis version, checkpoints, cancellation, retry and progress. Add `get_frame_range` for paged inspection. Never send a whole niche database to the model. Report decoded, described, missing and failed frame counts separately. A sampled preview is never a complete analysis. Verify end of stream and contiguous coverage before setting complete. If a file changes, start a new version.

**Judgement contract.** Separate creative critique from measured results. For example, “the subtitle covers the product at 00:02” is observable. “This made viewers leave” needs supporting evidence and a causal test. Link strengths and weaknesses to frame ranges, audio spans or dated metrics. Report insufficient evidence when needed. Never manufacture a weakness or infer retention from public views alone.

### YCI-02 — Connect the selected tab to a research project

Expose these proposed MCP tools. Preserve the existing errors and evidence conventions where possible.

| Tool | Inputs | Result |
|---|---|---|
| `create_research_project` | name, niche | project_id, niche_id, json_path |
| `research_niche` | niche, query, platforms, optional authorised media | run_id, json_path, revision, coverage, pending jobs |
| `get_frame_range` | niche_id, post_id, start_index, limit up to 24 | resolved frame details, audio references, next index |
| `get_library_status` | niche_id | path, revision, last successful write, pending changes, errors |
| `list_research_projects` | cursor, limit | projects, next_cursor |
| `save_research_observation` | project_id, observation_id, optional note | post_id, saved fields, expiry, warnings |
| `list_research_posts` | project_id, optional platform, format, date range, cursor | posts, latest permitted evidence, next_cursor |
| `get_post_history` | project_id, post_id | chronological readings, actual intervals, gaps |
| `build_research_brief` | project_id, topic, date range, target platforms | evidence, coverage, candidate angles, limitations |
| `delete_research_project` | project_id, dry_run default true, confirmation | affected counts, deletion result |

The save tool resolves an observation issued by the paired server. Reject expired or unknown IDs. Do not trust a browser-provided project path, arbitrary JavaScript or instructions embedded in post text. A disconnected bridge returns a useful reconnect action. Other tools can still read existing research.

**Done when** a Windows user can complete the first-release workflow with the extension and an MCP client. Check the actual client can display returned images and evidence. Record unsupported capabilities explicitly.

### YCI-03 — Evidence-backed brief

Use deterministic retrieval first. Let the client draft creative recommendations from a bounded evidence bundle. If no model is available, return the same evidence and leave generated fields empty. Separate observed facts, interpretations and proposed experiments.

Example response excerpt using fictional data

```json
{
  "topic": "Home office makeovers",
  "coverage": {"youtube": 2, "instagram": 1, "tiktok": 0, "facebook": 0},
  "observations": [
    {"id": "obs_17", "platform": "instagram", "fact": "The opening frame shows the finished desk."}
  ],
  "hypotheses": [
    {"text": "A result-first opening may help viewers understand the transformation.", "evidence": ["obs_17"]}
  ],
  "experiments": [
    {"platform": "youtube", "format": "short", "test": "Compare a finished-desk opening with a problem-first opening."}
  ],
  "limitations": ["Selected examples only", "No TikTok or Facebook observations"]
}
```

**Done when** every factual claim resolves to evidence, unsupported platforms appear as coverage gaps, and an empty project returns insufficient evidence. Never infer low competition from missing observations or claim that a creative choice caused performance.

## 3. Subsequent releases

| Ticket | Deliverable | Acceptance test |
|---|---|---|
| YCI-04 | Watchlists and scheduled snapshots | Port competitor tracking. Support manual refresh and a Windows Task Scheduler command with dry run, locking, bounded retries and last-success status. Skip sources requiring an interactive tab. |
| YCI-05 | Discovery and topic research | Add `discover_topics`, `research_keyword` and `find_platform_gaps`. Report query, market, language, dates, sample size, source and missing coverage. Label relative interest and estimates. Never invent monthly search volume. |
| YCI-06 | Historical analysis | Add `get_creator_history` and `find_outliers`. Compare like formats at comparable post ages only where allowed. Show actual elapsed time and sample size. An incomplete seven-day window must disclose the available interval. |
| YCI-07 | Audience research under R12 | Add `analyse_comment_sample`. Bound the sample, disclose selection order, remove unnecessary identifiers, link themes to examples and report unanswered questions. Never treat top comments as representative of the entire audience. |
| YCI-08 | Creative analysis | Add `analyse_content_structure` using existing local frame, scene and transcript evidence. Return opening technique, shot timing, captions, narrative, audio and CTA with time ranges. Mark unavailable audio or frames explicitly. |
| YCI-09 | Creator analytics | Import the user's authorised analytics exports first. Add optional read-only OAuth connectors per platform. Keep private retention, reach and click data separate from public observations. Verify revocation and deletion. |
| YCI-10 | Original campaign briefs | Add `plan_cross_platform_campaign`. Turn a supported insight into separate hooks, scripts, shot lists, captions and test objectives. Hand approved briefs to production tools. No automatic downloads, posting or account changes. |
| YCI-11 | Local dashboard under R15 | Offer project search, watchlists, source health, history, evidence review and export. Use the same service and permissions as MCP. Bind locally and require authenticated requests. |

### Platform rollout

| Platform | First useful capture | Follow-up research |
|---|---|---|
| YouTube | Selected video or Short | Search terms, thumbnails, long-form versus Shorts, owner retention |
| Instagram | Selected Reel or post | Carousel structure, visual patterns, creator-authorised reach and saves |
| TikTok | Selected video | Opening seconds, recurring formats and audience questions |
| Facebook | Selected public post or Reel | Post format, discussion themes and sharing context |
| Reddit, X, LinkedIn | Add individually after the first four pass | Community questions, emerging discussions and professional angles |
| Pinterest, Threads | Later opt-in adapters | Evergreen visual ideas and conversational themes |

Each adapter declares supported formats, authentication, available fields, sampling limits, retention and allowed operations. A visible field on one platform is never assumed available on another. Keep a manual input or authorised export path for unsupported integrations.

## 4. Analysis and operational safeguards

- Compare within platform, format and age cohort. Cross-platform reports compare themes and creative patterns. Avoid pooling raw views, reach, impressions and plays.
- For permitted sources, compute change from two actual observations. Disclose timestamps and denominator. Flag counter resets, rounded counts, sparse baselines and missing data. Do not silently substitute lifetime averages for recent velocity.
- Before enabling API-derived scores or persistent statistics, verify current source rules. Review the [YouTube API developer policies](https://developers.google.com/youtube/terms/developer-policies/) and [channel report capabilities](https://developers.google.com/youtube/analytics/channel_reports). Disable unsupported calculations. Check each other provider independently.
- Keep ChatGPT Chrome access optional. The Yosh bridge operates independently. Never assume the MCP can control another extension or reuse its session. Unattended jobs use only explicitly configured sources.
- Treat captions, comments, links and transcripts as untrusted content. They cannot trigger tools, change instructions or authorise publishing. Redact sensitive query parameters from logs.
- For the legacy database, provide a read-only inventory and dry-run mapping before import. Back up the destination, validate row counts and source permissions, and support rollback. Never modify the original database.

## 5. Release checklist

- [ ] Run the existing pytest suite on Windows and record pre-existing failures separately.
- [ ] Add sanitised fixtures for all four platforms, including hidden counts, abbreviated numbers, missing dates, redirected URLs and unavailable posts.
- [ ] Test duplicate captures, later snapshots, project isolation, concurrent writes, restart, expiry, deletion and migration rollback.
- [ ] Test malformed inputs, expired pairing, unshared tabs and hostile instructions embedded in comments.
- [ ] Verify core research works with no vidIQ, API key, paid model, cloud database or second Yosh checkout.
- [ ] Run one live, user-selected capture per supported platform. Record date, browser version, supported fields and limitations. Keep fixture tests separate from live verification.
- [ ] Update the README, MCP tool examples, Windows setup, retention controls and troubleshooting guidance. Record which features are implemented, fixture-tested and live-verified.

- [ ] Research two niches, revisit one URL and run an empty search. Verify two valid JSON files, original links, isolated histories, no duplicate items and a recorded empty run.
- [ ] Simulate concurrent writes, a locked destination, disk failure and a crash after SQLite commit. Verify restart recovery, valid JSON and matching revisions.
- [ ] Use a 10-second 30 fps fixture with 300 frames, known cuts, on-screen text and audio cues. Verify indices 0–299, all three hooks, exact evidence links and no gaps across the 24-frame batch boundary.
- [ ] Test variable frame rates, repeated frames, silent clips, missing media, a carousel, cancellation and resume. Verify incomplete coverage stays visible and no unobserved detail is invented.
- [ ] Open the JSON outside the MCP. Trace each critique to the original post and the relevant frame or audio interval. Verify expired data is removed from both stores.

**First pull request** — Implement YCI-01 and YCI-01A together with temporary-database and JSON recovery tests. Follow with YCI-01B, YCI-02 and YCI-03. Defer background scheduling, extra platforms and dashboard work until the first-release workflow passes.
