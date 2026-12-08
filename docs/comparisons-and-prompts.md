# Comparisons and prompt packs (PRD R13, R14)

## Comparing posts

1. Share a post's tab with the Chrome extension and ask the assistant to inspect it. Each
   `inspect_selected_tab` reading is saved with an `observation_id` for 24 hours
   (`instance/tmp/observations.json`). `list_observations` shows them.
2. `compare_posts(observation_ids=[...])` compares 2–20 of them.

What a comparison contains:

| Part | Rule |
|---|---|
| `metrics` | As read: raw display, value, exact flag, scope and provenance, or the reason a value is missing. |
| `rates` | `like_rate`, `comment_rate`, `share_rate` = count ÷ **that post's own views**. Given only when both are post-level values and views are above 0. Each rate shows its formula; rates from rounded counts are marked approximate. |
| `age_at_observation_hours` | From the publication time to the reading. Null when the page gave no exact time (TikTok and Facebook often don't). |
| `views_per_day_since_publishing` | Only for posts at least a day old, with a note that views come unevenly. |
| `rankings` | Highest first, per metric and rate. Profile-level counts are never ranked. Posts without a value are listed in `left_out_of_rankings`; metrics with fewer than two values are in `not_ranked`. |
| `disclosures` | Always: the denominator, that views are not unique viewers, and that the numbers don't show why a post did better. When relevant: mixed platforms, readings more than 24 h apart, rounded counts, unknown or very different ages. |

**Pairing with descriptions.** `descriptions={observation_id: "file-name"}` puts the hook,
structure, pacing, format and call to action of an exported video description
(`exports/video/<file-name>.json`) beside that post's numbers. The server cannot confirm the
file is that post, so the row says the user paired it.

`save_as="name"` also writes the comparison to `exports/comparison/name.json`.

## Prompt packs

A prompt pack is a set of original prompts for a new piece, informed by analysed references
(imported videos or images). `get_description_schema("prompt_pack")` returns its schema;
`validate_description` and `export_description` handle it like a description, saving to
`exports/prompt_pack/`.

| Part | What it holds |
|---|---|
| `references` | Imported assets and which general qualities each informs (style, palette, lighting, composition, camera motion, pacing, structure, format), with evidence from that asset. |
| `observations_used` | What was seen in the references: observed or inferred, with evidence. |
| `creative_suggestions` | New ideas, kept apart from what was seen. |
| `characters` | Invented characters only (`invented: true`), with fixed traits for continuity across shots. |
| `style_guide` | Aspect ratio (9:16, 16:9, 1:1, 4:5), look, palette, lighting, camera language. |
| `shots` | Each with start and end frame prompts (and optionally a middle one), a video prompt for the motion between them, and the characters in it. |
| `originality` | What must not be copied from the references, and how the new piece differs. |
| `limitations` | What the references didn't show. |

The validator refuses a pack when:

- a reference is not an imported file, or cites another asset's evidence;
- any evidence ID was never issued or is not from a listed reference;
- a shot lacks a start or end frame, repeats a frame position, or uses an unknown character;
- a frame prompt, video prompt or suggestion copies 8 or more words in a row from a
  reference's transcript.

Speech copied from a reference is the one form of copying the server can check. Checking
for real people, logos or distinctive scenes is left to the assistant's instructions and to
the `must_not_copy` list.
