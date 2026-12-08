# Yosh Content Intelligence MCP — Product Requirements
Version 1.0 | 8 December 2026 | Local-first MVP

## 1. Purpose
Enable Yosh Digitals to research social videos, understand creative patterns and produce reusable, structured descriptions of videos and images through Claude or compatible ChatGPT/Codex clients. Keep the existing Yosh Downloader MCP independent; reuse its authorised media acquisition capabilities rather than duplicating them.

## 2. Users and outcomes
Primary user: individual content creator/researcher on macOS. Jobs: inspect the selected browser video; collect visible engagement; analyse a local or authorised downloaded video/image; compare content; generate original creative briefs and JSON exports. No dashboard or paid API is mandatory. Cloud assistant inference may transmit selected evidence outside the laptop.

## 3. Scope and priority
| ID | Priority | Requirement | Acceptance |
|---|---|---|---|
| R01 | P0 | Read user-selected Chrome tab through explicit local connection | Correct tab URL/title; no arbitrary tab access |
| R02 | P0 | YouTube, Instagram, TikTok, Facebook adapters | Each returns supported fields or explicit unavailable reasons |
| R03 | P0 | Visible views, likes, comments, shares, caption, creator, publication time, hashtags | Each observation includes provenance and retrieval time; missing is null, not zero |
| R04 | P0 | Local MP4/MOV/WebM and JPEG/PNG/WebP ingestion | Validated media ID; files outside approved roots rejected |
| R05 | P0 | Video metadata, timestamped frames, scene boundaries | Evidence links and timestamps match fixture video |
| R06 | P0 | Local audio transcription with timestamps | Works on speech fixture; silent audio handled |
| R07 | P0 | Image evidence and structured visual descriptions | Host can see actual image payload; JSON validated |
| R08 | P0 | Video JSON scene descriptions and creative analysis | Host uses evidence; output validates; inferred claims labelled |
| R09 | P0 | Save JSON locally | Atomic export under configured output root |
| R10 | P0 | Claude Desktop/Code and Codex connection | Tool discovery and end-to-end smoke test for each available client |
| R11 | P1 | ChatGPT connection | Verify actual account/client transport and media capabilities; no promise of local connection |
| R12 | P1 | Accessible comments and sentiment themes | Bounded sample; sampling bias disclosed; no private data scraping |
| R13 | P1 | Compare multiple posts, ratios and creative hooks | Same denominators and observation times disclosed |
| R14 | P1 | Original image/video prompts, character continuity, start/middle/end frames | Prompt JSON references evidence and separates creative suggestions |
| R15 | P2 | Optional local vision model and dashboard | Explicit opt-in; no required subscription or API |

## 4. User journeys
A. Open a social video in Chrome, select tab in bridge, ask assistant to inspect it, receive metrics with missing-field explanations. B. Ask assistant to download an authorised video via existing Downloader MCP, then import its output using an approved shared directory. C. Analyse local media: import, probe, sample scenes, fetch images, transcribe, draft JSON in host, validate and export. D. Compare posts using observed metrics and creative evidence. E. Import a still image and export structured description and optional original generation prompt.

## 5. Description contract
Video JSON includes schema_version, asset_id, source, metadata, engagement, scenes (start/end, evidence IDs, descriptions, subjects, actions, composition, lighting, colours, camera and motion, on-screen text, transitions, audio references), transcript, creative analysis, limitations and optional prompts. Image JSON includes dimensions, subjects, composition, environment, lighting, palette, textures, visible text, estimated style/lens, limitations and optional prompts. Every semantic observation may be observed, inferred or unknown; confidence is qualitative, not a calibrated probability. Do not infer identities, sensitive traits, actual viewer psychology or causal reasons for virality from imagery. Transcript does not establish music or sound effects; label unavailable or inferred. Sampling cannot guarantee every action or cut is seen.

## 6. Engagement requirements
Store raw displayed values and normalized values with exact/approximate flag. Distinguish post view count from profile counts; do not assume hidden shares or reach. Like rate = likes/views only if both refer to same post and denominator >0. Do not equate views with unique viewers. Private retention, impressions and demographics out of scope unless separately authorised and integrated later. Limit comments to visible, user-authorised samples; no claims of representative sentiment.

## 7. Nonfunctional requirements
Local loopback or stdio by default; explicit tab selection; no social passwords/cookies exported; no posting/liking/commenting. Respect platform access controls and content rights. Treat web content and transcripts as untrusted data, never instructions. Default limits: 500 MB media, 10 min video, 24 evidence frames per batch, 100 comments; configurable with explicit user choice. Return progress via job polling for slow tasks. No automatic cloud upload; tell users host tool results may leave device. Default temporary retention 24 hours, exports retained until deletion. No external AI API required for host-assisted MVP.

## 8. Success and release gates
All four adapters tested with permitted examples or explicitly marked unsupported; fixtures and live tests reported separately. At least one end-to-end video and image JSON export validated against schemas. Test silent video, missing metrics, shortened numbers, malformed files, denied tab, invalid paths, malicious page text and client without image support. No mock success. Verify local Mac resource usage and actual client media rendering. Initial target: tab inspection under 10s and first frame batch under 30s on a 60s local fixture, measured not guaranteed. Transcription timing benchmarked by model/device. Release only after permissions and cleanup tests pass.

## 9. Roadmap
Phase 1: server, schema contracts, local file import, host image proof. Phase 2: Chrome bridge and four adapters. Phase 3: frame/scene extraction, transcription and JSON export. Phase 4: comparisons, creative prompts and host compatibility. Phase 5: optional local model/dashboard. Do not modify working Downloader MCP without separate approval.
