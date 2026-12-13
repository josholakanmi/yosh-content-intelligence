"""Saved readings and post comparisons (R13). All numbers here are invented."""

import json

import pytest

from yci.media import MediaError
from yci.social.compare import compare
from yci.social.observations import Observations

from test_descriptions import video_doc


def m(raw, value, exact=True, scope="post"):
    return {"raw_display": raw, "value": value, "exact": exact, "scope": scope,
            "provenance": "visible_page_text", "observed_at": "2026-12-08T12:00:00Z"}


def gone(reason="Not shown on this page."):
    return {"value": None, "provenance": "unavailable", "unavailable_reason": reason}


def reading(platform="tiktok", views=m("10,000", 10000), likes=m("500", 500),
            comments=m("20", 20), shares=m("5", 5), published="2026-12-01T12:00:00+00:00",
            retrieved="2026-12-08T12:00:00+00:00", post=True, **extra):
    return {"platform": platform, "url": f"https://www.{platform}.com/p/1",
            "is_post_page": post, "post_type": "video", "post_id": "1",
            "retrieved_at": retrieved,
            "metrics": {"views": views, "likes": likes, "comments": comments,
                        "shares": shares, "saves": gone()},
            "creator": {"value": "maker", "provenance": "visible_page_text"},
            "published_at": {"value": published, "provenance": "page_structured_data"}
            if published else {"value": None, "provenance": "unavailable"},
            **extra}


@pytest.fixture()
def store(tmp_path):
    return Observations(tmp_path)


def saved(store, *readings):
    return [store.get(store.save(r)) for r in readings]


def test_observations_save_get_list_and_persist(store, tmp_path):
    obs_id = store.save(reading())
    assert obs_id.startswith("obs_")
    assert store.get(obs_id)["observation_id"] == obs_id
    assert Observations(tmp_path).get(obs_id)["platform"] == "tiktok"  # kept on disk
    [entry] = store.list()
    assert entry["observation_id"] == obs_id and entry["page_type"] == "post"
    with pytest.raises(MediaError) as exc:
        store.get("obs_missing")
    assert exc.value.code == "unknown_observation"


def test_old_observations_expire(store):
    obs_id = store.save(reading())
    store._items[obs_id]["saved_at"] -= 25 * 3600
    with pytest.raises(MediaError):
        store.get(obs_id)


def test_rates_use_each_posts_own_views(store):
    a, b = saved(store, reading(), reading(views=m("2,000", 2000), likes=m("300", 300)))
    out = compare([a, b], {})
    ra, rb = out["rows"]
    assert ra["rates"]["like_rate"] == {"value": 0.05, "exact": True,
                                        "formula": "500 / 10000"}
    assert rb["rates"]["like_rate"]["value"] == 0.15
    assert out["rankings"]["views"] == [a["observation_id"], b["observation_id"]]
    assert out["rankings"]["like_rate"] == [b["observation_id"], a["observation_id"]]
    assert out["kind"] == "comparison" and out["platforms"] == ["tiktok"]
    assert ra["age_at_observation_hours"] == 168.0
    assert ra["views_per_day_since_publishing"]["value"] == 1428.6
    assert any("not unique viewers" in d for d in out["disclosures"])
    assert any("do not show why" in d for d in out["disclosures"])


def test_missing_rounded_zero_and_profile_counts(store):
    rows = compare(saved(store,
                         reading(views=gone()),
                         reading(views=m("1.2M", 1200000, exact=False)),
                         reading(views=m("0", 0)),
                         reading(likes=m("9K", 9000, scope="profile"))), {})
    r_missing, r_rounded, r_zero, r_profile = rows["rows"]
    assert r_missing["rates"]["like_rate"] == {"value": None,
                                               "reason": "No views count was observed."}
    assert r_rounded["rates"]["like_rate"]["exact"] is False
    assert "approximate" in r_rounded["rates"]["like_rate"]["note"]
    assert r_zero["rates"]["like_rate"]["value"] is None
    assert "post-level" in r_profile["rates"]["like_rate"]["reason"]
    assert any("rounded" in d for d in rows["disclosures"])
    assert r_missing["observation_id"] in rows["left_out_of_rankings"]["views"]
    assert "like_rate" in rows["not_ranked"]  # only one post has a usable rate
    assert r_profile["observation_id"] in rows["left_out_of_rankings"]["likes"]


def test_disclosures_for_platforms_times_and_ages(store):
    out = compare(saved(store,
                        reading(),
                        reading(platform="youtube", retrieved="2026-12-10T12:00:00+00:00"),
                        reading(published=None)), {})
    text = " ".join(out["disclosures"])
    assert "different platforms (tiktok, youtube)" in text
    assert "48.0 hours apart" in text
    assert "age is unknown" in text
    assert out["rows"][2]["age_at_observation_hours"] is None

    young = compare(saved(store, reading(published="2026-12-08T06:00:00+00:00"),
                          reading()), {})
    row = young["rows"][0]
    assert row["views_per_day_since_publishing"]["value"] is None
    assert any("very different ages" in d for d in young["disclosures"])


def test_refuses_profiles_duplicates_and_bad_counts(store):
    a, b = saved(store, reading(), reading(post=False))
    with pytest.raises(MediaError) as exc:
        compare([a, b], {})
    assert exc.value.code == "not_a_post"
    with pytest.raises(MediaError):
        compare([a, a], {})
    with pytest.raises(MediaError):
        compare([a], {})


def test_pairs_an_exported_description(service, store):
    rec = service.media.import_file(str(service.settings.media_roots[0] / "clip.mp4"))
    _, red = service.frame_evidence(rec["media_id"], 1.0)
    _, blue = service.frame_evidence(rec["media_id"], 4.5)
    doc = video_doc(rec, red["evidence_id"], blue["evidence_id"])
    doc["creative_analysis"]["hook"] = {"value": "Opens on a full red frame.",
                                        "status": "observed", "confidence": "high",
                                        "evidence_ids": [red["evidence_id"]]}
    assert service.export(doc, "red-blue")["exported"]
    desc = service.load_description("red-blue")
    a, b = saved(store, reading(), reading())
    out = compare([a, b], {a["observation_id"]: desc})
    creative = out["rows"][0]["creative"]
    assert creative["description_file"] == "red-blue.json"
    assert creative["hook"]["value"] == "Opens on a full red frame."
    assert creative["scene_count"] == 2 and "the user" in creative["paired_by"]
    assert "creative" not in out["rows"][1]

    saved_file = service.save_json("comparison", out, "../../week 1")
    assert saved_file["path"] == str(service.settings.output_root / "comparison/week-1.json")
    assert json.loads(open(saved_file["path"], encoding="utf-8").read())["kind"] == "comparison"


@pytest.mark.parametrize("name", ["missing", "../video/red-blue", "/etc/passwd"])
def test_description_names_stay_in_the_export_folder(service, name):
    with pytest.raises(MediaError):
        service.load_description(name)
