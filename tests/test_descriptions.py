import copy
import json

import pytest

from yci.schemas import json_schema


def obs(value, *ev, status="observed", confidence="high"):
    return {"value": value, "status": status, "confidence": confidence,
            "evidence_ids": list(ev)}


UNKNOWN = {"value": None, "status": "unknown"}


def image_doc(rec, ev):
    return {
        "schema_version": "1.0", "kind": "image", "asset_id": rec["media_id"],
        "source": {"type": "local_file", "media_id": rec["media_id"],
                   "filename": rec["filename"], "sha256": rec["sha256"]},
        "dimensions": {"width": 640, "height": 480},
        "summary": obs("A flat, uniform green field.", ev),
        "palette": [obs("Saturated green", ev)],
        "estimated_style": [obs("Plain colour test card", ev, status="inferred",
                                confidence="medium")],
        "visible_text": [],
        "estimated_lens": [UNKNOWN],
        "limitations": ["Single still image; no context about where it came from."],
    }


def video_doc(rec, ev_red, ev_blue):
    return {
        "schema_version": "1.0", "kind": "video", "asset_id": rec["media_id"],
        "source": {"type": "local_file", "media_id": rec["media_id"]},
        "metadata": {"duration_seconds": 6.0, "width": 320, "height": 240, "fps": 25,
                     "has_audio": True},
        "engagement": None,
        "scenes": [
            {"scene_id": "s1", "start_seconds": 0, "end_seconds": 3,
             "evidence_ids": [ev_red], "description": obs("Solid red frame.", ev_red),
             "colours": [obs("red", ev_red)]},
            {"scene_id": "s2", "start_seconds": 3, "end_seconds": 6,
             "evidence_ids": [ev_blue], "description": obs("Solid blue frame.", ev_blue),
             "transitions": [obs("Hard cut from red", ev_red, ev_blue, status="inferred",
                                 confidence="medium")]},
        ],
        "transcript": {"status": "not_run", "music": UNKNOWN, "sound_effects": UNKNOWN},
        "creative_analysis": {k: UNKNOWN for k in
                              ("hook", "structure", "pacing", "format_and_style",
                               "call_to_action")},
        "limitations": ["Two frames sampled; changes between them may be missed."],
    }


@pytest.fixture()
def image(service, media_dir):
    rec = service.media.import_file(str(media_dir / "photo.jpg"))
    _, meta = service.image_evidence(rec["media_id"])
    return rec, meta["evidence_id"]


@pytest.fixture()
def video(service, media_dir):
    rec = service.media.import_file(str(media_dir / "clip.mp4"))
    _, red = service.frame_evidence(rec["media_id"], 1.0)
    _, blue = service.frame_evidence(rec["media_id"], 4.5)
    return rec, red["evidence_id"], blue["evidence_id"]


def errors(result):
    return " | ".join(f"{e['path']}: {e['message']}" for e in result["errors"])


def test_schemas_are_json_schema(service):
    for kind in ("video", "image"):
        schema = service.schema(kind)
        json.dumps(schema)
        import jsonschema
        jsonschema.Draft202012Validator.check_schema(schema)


def test_valid_image_validates_and_exports(service, image):
    rec, ev = image
    result = service.validate(image_doc(rec, ev))
    assert result["valid"], errors(result)
    out = service.export(image_doc(rec, ev), name="green card")
    assert out["exported"] and out["path"] == str(service.settings.output_root / "image/green-card.json")
    again = service.export(image_doc(rec, ev), name="green card")
    assert again["path"].endswith("green-card-2.json")  # never overwrites
    saved = json.loads(open(out["path"], encoding="utf-8").read())
    assert saved["summary"]["evidence_ids"] == [ev]
    # The export also passes the published JSON Schema.
    import jsonschema
    jsonschema.validate(saved, json_schema("image"))


def test_valid_video_validates_and_exports(service, video):
    rec, red, blue = video
    result = service.validate(video_doc(rec, red, blue))
    assert result["valid"], errors(result)
    assert service.export(video_doc(rec, red, blue))["exported"]


def test_export_names_cannot_escape(service, image):
    rec, ev = image
    out = service.export(image_doc(rec, ev), name="../../etc/passwd")
    assert out["exported"]
    assert out["path"].startswith(str(service.settings.output_root))


@pytest.mark.parametrize("mutate,expect", [
    (lambda d: d["summary"].update(evidence_ids=[]), "must cite at least one evidence"),
    (lambda d: d["summary"].update(evidence_ids=["ev_made_up"]), "was never issued"),
    (lambda d: d["summary"].update(confidence="0.93"), "confidence"),
    (lambda d: d["palette"].append({"value": "x", "status": "unknown"}), "unknown observation"),
    (lambda d: d.update(identity="Famous Person"), "identity"),
    (lambda d: d["summary"].update(sexuality="x"), "sexuality"),
    (lambda d: d.update(dimensions={"width": 10, "height": 10}), "640x480"),
    (lambda d: d["source"].update(sha256="0" * 64), "does not match"),
    (lambda d: d.update(asset_id="img_nope"), "No imported media"),
    (lambda d: d.update(limitations=[]), "limitations"),
    (lambda d: d.update(schema_version="2.0"), "schema_version"),
])
def test_bad_image_descriptions(service, image, mutate, expect):
    rec, ev = image
    doc = image_doc(rec, ev)
    mutate(doc)
    result = service.validate(doc)
    assert not result["valid"]
    assert expect in errors(result), errors(result)
    assert service.export(doc)["exported"] is False


def test_evidence_from_another_asset_refused(service, image, video):
    rec, ev = image
    _, red, _ = video
    doc = image_doc(rec, ev)
    doc["summary"]["evidence_ids"] = [red]
    assert "belongs to another asset" in errors(service.validate(doc))


@pytest.mark.parametrize("mutate,expect", [
    (lambda d, r, b: d["scenes"][0].update(evidence_ids=[b]), "outside this scene"),
    (lambda d, r, b: d["scenes"][1].update(end_seconds=9), "ends after the video"),
    (lambda d, r, b: d["scenes"][1].update(start_seconds=6, end_seconds=5), "after start"),
    (lambda d, r, b: d["scenes"][1].update(scene_id="s1"), "unique"),
    (lambda d, r, b: d["scenes"][0].update(audio_refs=["seg9"]), "unknown transcript"),
    (lambda d, r, b: d["metadata"].update(has_audio=False), "has_audio"),
    (lambda d, r, b: d["metadata"].update(duration_seconds=60), "6.0"),
    (lambda d, r, b: d["transcript"].update(segments=[
        {"segment_id": "a", "start_seconds": 0, "end_seconds": 1, "text": "hi"}]),
     "has no segments"),
])
def test_bad_video_descriptions(service, video, mutate, expect):
    rec, red, blue = video
    doc = video_doc(rec, red, blue)
    mutate(doc, red, blue)
    result = service.validate(doc)
    assert not result["valid"] and expect in errors(result), errors(result)


def test_silent_video_must_say_no_audio(service, media_dir):
    rec = service.media.import_file(str(media_dir / "silent.mov"))
    _, f = service.frame_evidence(rec["media_id"], 1.0)
    doc = video_doc(rec, f["evidence_id"], f["evidence_id"])
    doc["metadata"].update(duration_seconds=4.0, width=240, height=426, has_audio=False)
    doc["scenes"] = doc["scenes"][:1]
    doc["transcript"]["status"] = "available"
    assert "no_audio_track" in errors(service.validate(doc))
    doc["transcript"]["status"] = "no_audio_track"
    assert service.validate(doc)["valid"]


# --- Engagement rules (PRD section 6) ----------------------------------------------------

def metric(raw, value, exact=True, scope="post"):
    return {"raw_display": raw, "value": value, "exact": exact, "scope": scope,
            "provenance": "visible_page_text", "observed_at": "2026-12-08T10:00:00+00:00"}


MISSING = {"value": None, "provenance": "unavailable",
           "unavailable_reason": "Not shown on the page."}


def with_engagement(service, video, engagement):
    rec, red, blue = video
    doc = video_doc(rec, red, blue)
    doc["source"] = {"type": "social_post", "media_id": rec["media_id"], "platform": "tiktok",
                     "url": "https://www.tiktok.com/@x/video/1"}
    doc["engagement"] = engagement
    return service.validate(doc)


def test_engagement_valid_with_missing_shares_and_ratio(service, video):
    e = {"views": metric("1.2M", 1_200_000, exact=False), "likes": metric("60K", 60_000, False),
         "comments": metric("1,204", 1204), "shares": copy.deepcopy(MISSING),
         "ratios": [{"name": "like_rate", "numerator": "likes", "denominator": "views",
                     "value": 0.05}]}
    result = with_engagement(service, video, e)
    assert result["valid"], errors(result)


@pytest.mark.parametrize("change,expect", [
    (lambda e: e.update(shares={"provenance": "unavailable"}), "unavailable_reason"),
    (lambda e: e["views"].update(value=0, raw_display="0"), "views > 0"),
    (lambda e: e.update(views=metric("2M", 2_000_000, False, scope="profile")), "post counts"),
    (lambda e: e["ratios"][0].update(value=0.5), "must equal"),
    (lambda e: e["likes"].update(value=-1), "greater than or equal"),
    (lambda e: e.update(views=copy.deepcopy(MISSING)), "views with values"),
])
def test_engagement_rules(service, video, change, expect):
    e = {"views": metric("1.2M", 1_200_000, exact=False), "likes": metric("60K", 60_000, False),
         "comments": metric("1,204", 1204), "shares": copy.deepcopy(MISSING),
         "ratios": [{"name": "like_rate", "numerator": "likes", "denominator": "views",
                     "value": 0.05}]}
    change(e)
    result = with_engagement(service, video, e)
    assert not result["valid"] and expect in errors(result), errors(result)
