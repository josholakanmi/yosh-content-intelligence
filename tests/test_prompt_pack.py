"""Prompt packs (R14): original prompts tied to analysed references. Invented content."""

import copy
import json

import pytest

from yci.schemas import json_schema
from yci.transcribe import transcript_dir

from test_descriptions import errors, obs


@pytest.fixture()
def refs(service, media_dir):
    clip = service.media.import_file(str(media_dir / "clip.mp4"))
    _, red = service.frame_evidence(clip["media_id"], 1.0)
    photo = service.media.import_file(str(media_dir / "photo.jpg"))
    _, green = service.image_evidence(photo["media_id"])
    return clip["media_id"], red["evidence_id"], photo["media_id"], green["evidence_id"]


def pack(refs):
    clip, red, photo, green = refs
    return {
        "schema_version": "1.0", "kind": "prompt_pack", "title": "Lantern walk",
        "brief": "A 10-second vertical teaser about a paper lantern maker.",
        "references": [
            {"asset_id": clip, "takes": ["pacing", "palette"], "evidence_ids": [red]},
            {"asset_id": photo, "takes": ["palette"], "evidence_ids": [green]},
        ],
        "observations_used": [obs("The reference opens on a single saturated colour.", red),
                              obs("Flat, even lighting with no shadows.", green,
                                  status="inferred", confidence="medium")],
        "creative_suggestions": ["Swap the flat colour for warm lantern light."],
        "characters": [{"character_id": "c1", "name": "Mira Fenn", "invented": True,
                        "fixed_traits": ["short grey bob", "mustard apron with paper scraps"],
                        "variable_traits": ["expression"]}],
        "style_guide": {"aspect_ratio": "9:16", "look": "Warm, soft, handmade",
                        "palette": ["amber", "deep teal"], "based_on_evidence_ids": [red]},
        "shots": [
            {"shot_id": "sh1", "duration_seconds": 4, "purpose": "hook",
             "frames": [{"position": "end", "text": "Lantern glows in her hands.",
                         "character_ids": ["c1"]},
                        {"position": "start", "text": "Dark workshop, one match strikes."}],
             "video_prompt": "Slow push-in as the match lights the lantern.",
             "character_ids": ["c1"], "based_on_evidence_ids": [red]},
            {"shot_id": "sh2", "duration_seconds": 6, "purpose": "reveal",
             "frames": [{"position": "start", "text": "Rows of unlit lanterns."},
                        {"position": "middle", "text": "Half of them glowing."},
                        {"position": "end", "text": "A whole wall of light."}],
             "video_prompt": "Lanterns light one by one from left to right."},
        ],
        "originality": {"must_not_copy": ["the reference's exact colour sequence"],
                        "how_it_differs": "Different subject, setting and story."},
        "limitations": ["Only one frame of the video reference was seen."],
    }


def test_schema_and_valid_pack_exports(service, refs):
    schema = service.schema("prompt_pack")
    assert schema["$id"].endswith("/prompt-pack-1.0.json")
    assert schema == json_schema("prompt_pack")
    result = service.validate(pack(refs))
    assert result["valid"], errors(result)
    out = service.export(pack(refs))
    assert out["exported"] and out["path"] == str(service.settings.output_root / "prompt_pack/Lantern-walk.json")
    saved = json.loads(open(out["path"], encoding="utf-8").read())
    assert [f["position"] for f in saved["shots"][0]["frames"]] == ["start", "end"]


def edit(path, value):
    def apply(doc):
        target = doc
        for key in path[:-1]:
            target = target[key]
        if value is DELETE:
            del target[path[-1]]
        else:
            target[path[-1]] = value
    return apply


DELETE = object()


@pytest.mark.parametrize("mutate,expect", [
    (edit(["characters", 0, "invented"], False), "characters.0.invented"),
    (edit(["shots", 0, "frames", 1, "position"], "end"), "each frame position appears once"),
    (edit(["shots", 1, "frames"], [{"position": "start", "text": "a"},
                                   {"position": "middle", "text": "b"}]),
     "needs a start and an end frame"),
    (edit(["shots", 0, "character_ids"], ["c9"]), "unknown characters"),
    (edit(["shots", 1, "shot_id"], "sh1"), "shot_id values must be unique"),
    (edit(["observations_used", 0], {"value": None, "status": "unknown"}),
     "only observed or inferred"),
    (edit(["originality", "must_not_copy"], []), "originality.must_not_copy"),
    (edit(["style_guide", "aspect_ratio"], "2:1"), "style_guide.aspect_ratio"),
    (edit(["references", 0, "takes"], ["characters"]), "references.0.takes"),
    (edit(["shots", 0, "duration_seconds"], 0), "shots.0.duration_seconds"),
    (edit(["identity"], "a real person"), "identity"),
])
def test_bad_packs(service, refs, mutate, expect):
    doc = copy.deepcopy(pack(refs))
    mutate(doc)
    result = service.validate(doc)
    assert not result["valid"] and expect in errors(result)


def test_evidence_must_come_from_listed_references(service, refs, media_dir):
    clip, red, photo, green = refs
    other = service.media.import_file(str(media_dir / "silent.mov"))
    _, ev = service.frame_evidence(other["media_id"], 1.0)

    doc = pack(refs)
    doc["shots"][0]["based_on_evidence_ids"] = [ev["evidence_id"]]
    assert "not from a listed reference" in errors(service.validate(doc))

    doc = pack(refs)
    doc["references"][0]["evidence_ids"] = [green]
    assert "belongs to another asset" in errors(service.validate(doc))

    doc = pack(refs)
    doc["observations_used"][0]["evidence_ids"] = ["ev_made_up"]
    assert "was never issued" in errors(service.validate(doc))

    doc = pack(refs)
    doc["references"][1]["asset_id"] = "m_missing"
    assert "references.1.asset_id" in errors(service.validate(doc))


def test_speech_from_a_reference_cannot_be_copied(service, settings, refs):
    clip = refs[0]
    folder = transcript_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{clip}.json").write_text(json.dumps({
        "model": settings.whisper_model.name, "status": "available",
        "segments": [{"segment_id": "t1", "start_seconds": 0, "end_seconds": 3,
                      "text": "Every lantern I fold carries a little piece of the river."}]}))
    assert service.validate(pack(refs))["valid"]  # short overlaps are fine

    doc = pack(refs)
    doc["shots"][1]["video_prompt"] = ("Narration: every lantern I fold carries a little "
                                       "piece of the river, as they light.")
    result = service.validate(doc)
    assert "shots.1.video_prompt" in errors(result) and "copies speech" in errors(result)
