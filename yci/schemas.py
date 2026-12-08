"""Description contracts (PRD sections 5 and 6), version 1.0.

The assistant drafts these JSON documents from evidence the server gives it; the server
validates and exports them. Rules the models enforce:

* Every semantic observation says whether it was observed, inferred or is unknown.
  Observed and inferred observations must cite evidence IDs; unknown ones carry no value.
* Confidence is qualitative (low / medium / high), not a calibrated probability.
* Unknown fields are refused, so there is no place for identities, sensitive traits,
  viewer psychology or causes of virality.
* An engagement number that was not seen is null, never zero, and says why.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "1.0"

Status = Literal["observed", "inferred", "unknown"]
Confidence = Literal["low", "medium", "high"]
Platform = Literal["youtube", "instagram", "tiktok", "facebook", "other"]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Id = Annotated[str, Field(min_length=1, max_length=200)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Observation(Strict):
    """One statement about the media, and how it is known."""

    value: Text | None = Field(None, description="The statement. Null only when status is unknown.")
    status: Status = Field(description="observed: directly visible or audible in the cited "
                           "evidence. inferred: a reasoned reading of the evidence. unknown: "
                           "cannot be told from the evidence.")
    confidence: Confidence | None = Field(None, description="Qualitative, not a probability. "
                                          "Required for observed and inferred.")
    evidence_ids: list[Id] = Field(default_factory=list, description="Evidence IDs returned by "
                                   "the server (e.g. from get_image or get_video_frame).")
    note: Text | None = None

    @model_validator(mode="after")
    def _consistent(self):
        if self.status == "unknown":
            if self.value is not None:
                raise ValueError("an unknown observation has no value; put context in note")
        else:
            if self.value is None:
                raise ValueError(f"a {self.status} observation needs a value")
            if not self.evidence_ids:
                raise ValueError(f"a {self.status} observation must cite at least one evidence ID")
            if self.confidence is None:
                raise ValueError(f"a {self.status} observation needs a confidence")
        return self


Observations = list[Observation]


class Source(Strict):
    type: Literal["local_file", "social_post"]
    media_id: Id | None = Field(None, description="The imported media's ID, if there is one.")
    filename: Text | None = None
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    platform: Platform | None = None
    url: Annotated[str, Field(max_length=2048, pattern=r"^https://")] | None = None
    retrieved_at: str | None = Field(None, description="ISO 8601 time the post was read.")


# --- Engagement (PRD section 6) ---------------------------------------------------------

Provenance = Literal["visible_page_text", "page_structured_data", "user_supplied", "unavailable"]


class Metric(Strict):
    raw_display: Annotated[str, Field(max_length=100)] | None = Field(
        None, description='Exactly as displayed, e.g. "1.2M" or "1,204".')
    value: Annotated[int, Field(ge=0)] | None = Field(
        None, description="Normalised number. Null when not seen: never 0 for missing.")
    exact: bool | None = Field(None, description='False for shortened displays like "1.2M".')
    scope: Literal["post", "profile"] = "post"
    provenance: Provenance
    observed_at: str | None = None
    unavailable_reason: Text | None = None

    @model_validator(mode="after")
    def _consistent(self):
        if self.value is None:
            if not self.unavailable_reason:
                raise ValueError("a metric without a value needs unavailable_reason")
        else:
            if self.provenance == "unavailable":
                raise ValueError("a metric with a value cannot have provenance 'unavailable'")
            if self.raw_display is None or self.exact is None or self.observed_at is None:
                raise ValueError("a metric with a value needs raw_display, exact and observed_at")
        return self


class Ratio(Strict):
    name: Literal["like_rate", "comment_rate", "share_rate"]
    numerator: Literal["likes", "comments", "shares"]
    denominator: Literal["views"]
    value: Annotated[float, Field(ge=0)]
    note: Text | None = None


class Engagement(Strict):
    views: Metric
    likes: Metric
    comments: Metric
    shares: Metric
    saves: Metric | None = None
    ratios: list[Ratio] = Field(default_factory=list, description="Only when numerator and "
                                "views are both post-scope values for the same post.")
    notes: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ratios(self):
        for r in self.ratios:
            num, den = getattr(self, r.numerator), self.views
            if num.value is None or den.value is None or den.value <= 0:
                raise ValueError(f"{r.name} needs {r.numerator} and views with values, views > 0")
            if num.scope != "post" or den.scope != "post":
                raise ValueError(f"{r.name} must use post counts, not profile counts")
            if abs(r.value - num.value / den.value) > 1e-6 * max(1.0, r.value):
                raise ValueError(f"{r.name} must equal {r.numerator} / views")
        return self


# --- Shared parts -----------------------------------------------------------------------

class GenerationPrompt(Strict):
    """An original prompt inspired by the evidence, not a copy of the source."""

    prompt_id: Id
    purpose: Literal["image", "video", "start_frame", "middle_frame", "end_frame",
                     "character_sheet"]
    text: Text
    based_on_evidence_ids: list[Id] = Field(min_length=1)
    creative_suggestions: list[Text] = Field(default_factory=list, description="Ideas that go "
                                             "beyond the evidence, kept apart from it.")
    continuity_notes: Text | None = None


# --- Video ------------------------------------------------------------------------------

class VideoMetadata(Strict):
    duration_seconds: Annotated[float, Field(gt=0)]
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]
    fps: Annotated[float, Field(gt=0)] | None = None
    has_audio: bool


class Scene(Strict):
    scene_id: Id
    start_seconds: Annotated[float, Field(ge=0)]
    end_seconds: Annotated[float, Field(gt=0)]
    evidence_ids: list[Id] = Field(min_length=1)
    description: Observation
    subjects: Observations = Field(default_factory=list, description="What or who is shown, "
                                   "described by appearance and role. Never identify people or "
                                   "infer sensitive traits.")
    actions: Observations = Field(default_factory=list)
    composition: Observations = Field(default_factory=list)
    lighting: Observations = Field(default_factory=list)
    colours: Observations = Field(default_factory=list)
    camera_and_motion: Observations = Field(default_factory=list)
    on_screen_text: Observations = Field(default_factory=list)
    transitions: Observations = Field(default_factory=list)
    audio_refs: list[Id] = Field(default_factory=list, description="Transcript segment IDs.")

    @model_validator(mode="after")
    def _times(self):
        if self.end_seconds <= self.start_seconds:
            raise ValueError("end_seconds must be after start_seconds")
        return self


class TranscriptSegment(Strict):
    segment_id: Id
    start_seconds: Annotated[float, Field(ge=0)]
    end_seconds: Annotated[float, Field(ge=0)]
    text: Text


class Transcript(Strict):
    status: Literal["available", "no_speech_detected", "no_audio_track", "not_run",
                    "unavailable"]
    language: Annotated[str, Field(max_length=20)] | None = None
    engine: Annotated[str, Field(max_length=200)] | None = None
    segments: list[TranscriptSegment] = Field(default_factory=list)
    music: Observation = Field(description="A transcript does not establish music: unknown "
                               "unless heard in evidence.")
    sound_effects: Observation

    @model_validator(mode="after")
    def _segments(self):
        if self.status != "available" and self.segments:
            raise ValueError(f"a transcript with status {self.status} has no segments")
        return self


class CreativeAnalysis(Strict):
    hook: Observation
    structure: Observation
    pacing: Observation
    format_and_style: Observation
    call_to_action: Observation
    patterns: Observations = Field(default_factory=list, description="Creative patterns seen. "
                                   "Not causes of performance or claims about viewers' minds.")


class VideoDescription(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["video"]
    asset_id: Id
    source: Source
    metadata: VideoMetadata
    engagement: Engagement | None = None
    scenes: list[Scene] = Field(min_length=1)
    transcript: Transcript
    creative_analysis: CreativeAnalysis
    limitations: list[Text] = Field(min_length=1, description="Include what sampling may have "
                                    "missed: frames between samples are not seen.")
    prompts: list[GenerationPrompt] = Field(default_factory=list)

    @model_validator(mode="after")
    def _scenes(self):
        ids = [s.scene_id for s in self.scenes]
        if len(ids) != len(set(ids)):
            raise ValueError("scene_id values must be unique")
        end = self.metadata.duration_seconds + 0.5
        for s in self.scenes:
            if s.end_seconds > end:
                raise ValueError(f"scene {s.scene_id} ends after the video does")
        seg_ids = {seg.segment_id for seg in self.transcript.segments}
        for s in self.scenes:
            missing = set(s.audio_refs) - seg_ids
            if missing:
                raise ValueError(f"scene {s.scene_id} refers to unknown transcript segments "
                                 f"{sorted(missing)}")
        return self


# --- Image ------------------------------------------------------------------------------

class Dimensions(Strict):
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]


class ImageDescription(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["image"]
    asset_id: Id
    source: Source
    dimensions: Dimensions
    summary: Observation
    subjects: Observations = Field(default_factory=list, description="Described by appearance "
                                   "and role. Never identify people or infer sensitive traits.")
    composition: Observations = Field(default_factory=list)
    environment: Observations = Field(default_factory=list)
    lighting: Observations = Field(default_factory=list)
    palette: Observations = Field(default_factory=list)
    textures: Observations = Field(default_factory=list)
    visible_text: Observations = Field(default_factory=list)
    estimated_style: Observations = Field(default_factory=list)
    estimated_lens: Observations = Field(default_factory=list, description="An estimate from "
                                         "the picture, normally inferred, not read from EXIF.")
    limitations: list[Text] = Field(min_length=1)
    prompts: list[GenerationPrompt] = Field(default_factory=list)


# --- Prompt pack (PRD R14) -----------------------------------------------------------------
#
# Original prompts for a new piece, informed by analysed references. What was seen in the
# references (observations_used, with evidence) is kept apart from new ideas
# (creative_suggestions). Characters are invented; nothing is copied from the references.

class Reference(Strict):
    asset_id: Id = Field(description="An imported media_id that was analysed.")
    takes: list[Literal["style", "palette", "lighting", "composition", "camera_motion",
                        "pacing", "structure", "format"]] = Field(
        min_length=1, description="Which general qualities this reference informs. Not its "
        "characters, people, words, logos or distinctive scenes.")
    note: Text | None = None
    evidence_ids: list[Id] = Field(min_length=1, description="Evidence IDs from this asset.")


class Character(Strict):
    character_id: Id
    name: Annotated[str, Field(min_length=1, max_length=100)] = Field(
        description="An invented name.")
    invented: Literal[True] = Field(description="Must be true: an original character, not a "
                                    "real person or a character from the references.")
    fixed_traits: list[Text] = Field(min_length=1, description="Appearance and wardrobe that "
                                     "must stay the same in every shot, for continuity.")
    variable_traits: list[Text] = Field(default_factory=list, description="What may change "
                                        "between shots (expression, pose).")


class FramePrompt(Strict):
    position: Literal["start", "middle", "end"]
    text: Text
    character_ids: list[Id] = Field(default_factory=list)


class Shot(Strict):
    shot_id: Id
    duration_seconds: Annotated[float, Field(gt=0, le=60)]
    purpose: Text = Field(description="What the shot does in the piece, e.g. 'hook'.")
    frames: list[FramePrompt] = Field(min_length=2, max_length=3, description="Start and end "
                                      "frames (required), and optionally a middle one.")
    video_prompt: Text = Field(description="Motion from the start frame to the end frame.")
    character_ids: list[Id] = Field(default_factory=list)
    camera: Text | None = None
    transition_out: Text | None = None
    based_on_evidence_ids: list[Id] = Field(default_factory=list, description="Evidence the "
                                            "shot's approach draws on, if any.")

    @model_validator(mode="after")
    def _frames(self):
        positions = [f.position for f in self.frames]
        if len(positions) != len(set(positions)):
            raise ValueError(f"shot {self.shot_id}: each frame position appears once")
        if "start" not in positions or "end" not in positions:
            raise ValueError(f"shot {self.shot_id}: needs a start and an end frame")
        order = {"start": 0, "middle": 1, "end": 2}
        self.frames.sort(key=lambda f: order[f.position])
        return self


class StyleGuide(Strict):
    aspect_ratio: Literal["9:16", "16:9", "1:1", "4:5"]
    look: Text
    palette: list[Text] = Field(default_factory=list)
    lighting: Text | None = None
    camera_language: Text | None = None
    based_on_evidence_ids: list[Id] = Field(default_factory=list)


class Originality(Strict):
    must_not_copy: list[Text] = Field(min_length=1, description="Specific things from the "
                                      "references to leave out: people, characters, logos, "
                                      "words, distinctive scenes.")
    how_it_differs: Text


class PromptPack(Strict):
    schema_version: Literal["1.0"]
    kind: Literal["prompt_pack"]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    brief: Text = Field(description="What the new piece is, in the user's terms.")
    references: list[Reference] = Field(min_length=1, max_length=20)
    observations_used: Observations = Field(min_length=1, description="What was seen in the "
                                            "references, with evidence: observed or "
                                            "inferred only.")
    creative_suggestions: list[Text] = Field(default_factory=list, description="New ideas not "
                                             "taken from the evidence, kept apart from it.")
    characters: list[Character] = Field(default_factory=list, max_length=10)
    style_guide: StyleGuide
    shots: list[Shot] = Field(min_length=1, max_length=40)
    originality: Originality
    limitations: list[Text] = Field(min_length=1)

    @model_validator(mode="after")
    def _links(self):
        for o in self.observations_used:
            if o.status == "unknown":
                raise ValueError("observations_used holds only observed or inferred facts")
        for label, ids in (("reference asset_id", [r.asset_id for r in self.references]),
                           ("character_id", [c.character_id for c in self.characters]),
                           ("shot_id", [s.shot_id for s in self.shots])):
            if len(ids) != len(set(ids)):
                raise ValueError(f"{label} values must be unique")
        known = {c.character_id for c in self.characters}
        for s in self.shots:
            used = set(s.character_ids).union(*(f.character_ids for f in s.frames))
            if used - known:
                raise ValueError(f"shot {s.shot_id} uses unknown characters {sorted(used - known)}")
        if sum(s.duration_seconds for s in self.shots) > 600:
            raise ValueError("the shots add up to more than 600 seconds")
        return self


MODELS = {"video": VideoDescription, "image": ImageDescription, "prompt_pack": PromptPack}


def json_schema(kind: str) -> dict:
    schema = MODELS[kind].model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    name = "prompt-pack" if kind == "prompt_pack" else f"{kind}-description"
    schema["$id"] = f"https://yosh.local/schemas/{name}-{SCHEMA_VERSION}.json"
    return schema
