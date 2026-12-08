# Scenes and frame batches (PRD R05)

Both use FFmpeg only; there are no extra libraries or models.

## `detect_scenes(media_id, sensitivity=0.3)`

FFmpeg compares each frame with the one before it and gives a scene-change score from 0 to
1. A score above `sensitivity` counts as a cut.

The result lists scenes `s1`, `s2`, … with start and end times and each cut's score.

- **Possible cuts:** changes scoring between half the sensitivity and the sensitivity are
  listed in `possible_cuts`. They aren't counted as cuts, and aren't dropped either.
- **Flashes:** cuts less than 0.4 s apart (a flash, for example) are merged.

**Limits.** Hard cuts are found reliably. Gradual fades and dissolves can be missed, and
fast motion or flashes can add cuts that aren't edits. The score weighs brightness
heavily, so cuts between similar-brightness pictures score low. In testing, a blue to
purple cut scored 0.20 and appeared only under possible cuts.

Results are kept for 24 hours for each sensitivity. Long videos run as a job (`get_job`).

## `get_video_frames(media_id, …)`: up to 24 frames per request

Use exactly one of these:
- `per_scene=true`: one frame from the middle of each detected scene (page on with
  `start_scene`);
- `every_seconds=N`: a frame every N seconds from `start_seconds`; the result gives
  `next_start_seconds` when the limit is reached;
- `timestamps=[…]`: chosen times.

Each frame is a JPEG with a longest edge of 768 px (single `get_video_frame` frames use
1568 px), labelled with its time, scene and evidence ID. In a description, a scene can
cite only frames that fall inside its own time range.

Frames are samples: anything between them isn't seen. Descriptions must say so in
`limitations`.

## Benchmark: Apple M5, 16 GB, 8 December 2026

A 60 s, 1080×1920, 30 fps H.264 test video with 11 hard cuts, 5 s apart:

| Step | Time |
|---|---|
| Import (checks and ffprobe) | 0.03 s |
| `detect_scenes`, whole video | 0.61–0.64 s; 11 scenes found, the 12th listed as a possible cut |
| One frame per scene (11 frames) | 0.57 s |
| 24 frames, every 2.5 s | 1.15 s |

PRD target "first frame batch under 30 s on a 60 s fixture": **met**, about 2 s from import
to frames. A detailed 768 px frame is about 62 KB, so a full batch is about 1.5 MB.
