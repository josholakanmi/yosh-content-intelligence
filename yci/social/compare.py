"""Comparing posts (PRD R13, §6).

Rules:
* Only saved readings (observations) are compared, never numbers typed in by hand.
* Rates always use the post's own view count as the denominator, and only when both
  counts are post-level values and views are above 0. Rates from rounded counts are
  marked approximate.
* Observation times, mixed platforms and rounded values are disclosed.
* Rankings are of what was observed. Nothing here says why a post did better.
"""

from __future__ import annotations

from datetime import datetime

from ..media import MediaError, now_iso

METRICS = ("views", "likes", "comments", "shares", "saves")
RATES = (("like_rate", "likes"), ("comment_rate", "comments"), ("share_rate", "shares"))
MAX_POSTS = 20
CREATIVE_FIELDS = ("hook", "structure", "pacing", "format_and_style", "call_to_action")


def _dt(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def _rate(num: dict, den: dict, name: str) -> dict:
    if num.get("value") is None or den.get("value") is None:
        missing = "views" if den.get("value") is None else name.split("_")[0] + "s"
        return {"value": None, "reason": f"No {missing} count was observed."}
    if num.get("scope", "post") != "post" or den.get("scope", "post") != "post":
        return {"value": None, "reason": "Only post-level counts can make a rate."}
    if den["value"] <= 0:
        return {"value": None, "reason": "Views are 0, so there is no rate."}
    exact = bool(num.get("exact")) and bool(den.get("exact"))
    out = {"value": round(num["value"] / den["value"], 6), "exact": exact,
           "formula": f"{num['value']} / {den['value']}"}
    if not exact:
        out["note"] = "From rounded counts: approximate."
    return out


def _row(obs: dict, description: dict | None) -> dict:
    m = obs["metrics"]
    observed = obs.get("retrieved_at")
    row = {
        "observation_id": obs["observation_id"],
        "platform": obs["platform"], "post_type": obs.get("post_type"),
        "url": obs.get("url"), "creator": (obs.get("creator") or {}).get("handle")
        or (obs.get("creator") or {}).get("value"),
        "observed_at": observed,
        "metrics": {k: {x: m[k].get(x) for x in ("value", "raw_display", "exact", "scope",
                                                  "provenance", "unavailable_reason")
                        if m[k].get(x) is not None} for k in METRICS if k in m},
        "rates": {name: _rate(m.get(num, {}), m.get("views", {}), name)
                  for name, num in RATES},
    }
    published = _dt((obs.get("published_at") or {}).get("value"))
    seen = _dt(observed)
    if published and seen and seen > published:
        hours = (seen - published).total_seconds() / 3600
        row["age_at_observation_hours"] = round(hours, 1)
        views = m.get("views", {}).get("value")
        if views is not None and hours >= 24:
            row["views_per_day_since_publishing"] = {
                "value": round(views / (hours / 24), 1),
                "note": "An average over the post's whole life; views usually come unevenly."}
        elif views is not None:
            row["views_per_day_since_publishing"] = {
                "value": None, "reason": "Less than a day old: a per-day average would "
                                         "mislead."}
    else:
        row["age_at_observation_hours"] = None
    if description:
        ca = description.get("creative_analysis") or {}
        row["creative"] = {
            "description_file": description["_file"],
            "paired_by": "the user (the server cannot confirm the file is this post)",
            **{k: {x: (ca.get(k) or {}).get(x) for x in ("value", "status", "confidence")}
               for k in CREATIVE_FIELDS},
            "duration_seconds": (description.get("metadata") or {}).get("duration_seconds"),
            "scene_count": len(description.get("scenes") or []),
        }
    return row


def compare(observations: list[dict], descriptions: dict[str, dict]) -> dict:
    if not 2 <= len(observations) <= MAX_POSTS:
        raise MediaError("bad_request", f"Compare 2 to {MAX_POSTS} posts.")
    ids = [o["observation_id"] for o in observations]
    if len(set(ids)) != len(ids):
        raise MediaError("bad_request", "Each observation can be compared once.")
    for o in observations:
        if not o.get("is_post_page"):
            raise MediaError("not_a_post", f"{o['observation_id']} is not a single post (a "
                                           "profile or other page); only posts can be "
                                           "compared.")
    rows = [_row(o, descriptions.get(o["observation_id"])) for o in observations]

    disclosures = [
        "Every rate uses the post's own observed view count as its denominator.",
        "Views are counted as each platform reports them; they are not unique viewers.",
        "These are observed numbers only. They do not show why one post did better: "
        "timing, audience, distribution and many other factors are not visible here.",
    ]
    platforms = sorted({r["platform"] for r in rows})
    if len(platforms) > 1:
        disclosures.append(f"Posts come from different platforms ({', '.join(platforms)}), "
                           "which define and count views, likes and shares in their own "
                           "ways; compare across platforms with care.")
    times = [t for t in (_dt(r["observed_at"]) for r in rows) if t]
    spread = None
    if times:
        spread = round((max(times) - min(times)).total_seconds() / 3600, 1)
        if spread > 24:
            disclosures.append(f"Readings were taken up to {spread} hours apart; numbers "
                               "keep changing, so read each post's observed_at.")
    if any(not v.get("exact", True) for r in rows for v in r["metrics"].values()
           if v.get("value") is not None):
        disclosures.append("Some counts are rounded displays (like 1.2M), so differences "
                           "smaller than that rounding mean nothing.")
    ages = [r["age_at_observation_hours"] for r in rows]
    if None in ages:
        disclosures.append("Some posts have no exact publication time, so their age is "
                           "unknown and per-day figures are missing.")
    elif max(ages) > 3 * max(min(ages), 1):
        disclosures.append("The posts are of very different ages; older posts have had "
                           "longer to collect views. Per-day averages help only a little.")

    rankings = {}
    for metric in ("views", "likes", "comments", "shares"):
        have = [r for r in rows if r["metrics"].get(metric, {}).get("value") is not None
                and r["metrics"][metric].get("scope", "post") == "post"]
        if len(have) >= 2:
            rankings[metric] = [r["observation_id"] for r in sorted(
                have, key=lambda r: r["metrics"][metric]["value"], reverse=True)]
    for name, _ in RATES:
        have = [r for r in rows if r["rates"][name]["value"] is not None]
        if len(have) >= 2:
            rankings[name] = [r["observation_id"] for r in sorted(
                have, key=lambda r: r["rates"][name]["value"], reverse=True)]
    left_out = {k: [r["observation_id"] for r in rows if r["observation_id"] not in v]
                for k, v in rankings.items()}
    not_ranked = [k for k in ("views", "likes", "comments", "shares",
                              *(name for name, _ in RATES)) if k not in rankings]

    return {
        "kind": "comparison", "schema_version": "1.0", "created_at": now_iso(),
        "post_count": len(rows), "platforms": platforms,
        "observation_spread_hours": spread,
        "rows": rows, "rankings": rankings,
        "left_out_of_rankings": {k: v for k, v in left_out.items() if v},
        "not_ranked": {k: "Fewer than two posts have a post-level value." for k in not_ranked},
        "disclosures": disclosures,
    }
