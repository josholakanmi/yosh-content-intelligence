"""Turning displayed counts ("1.2M", "1,204", "12K views") into numbers (PRD R03, §6).

Only English-style displays are understood. Anything else returns None, so the caller
reports the raw text as unparsed rather than guessing.
"""

from __future__ import annotations

import re

SUFFIX = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000,
          "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}

_NUM = re.compile(
    r"^\s*(?P<num>\d{1,3}(?:[,   ]\d{3})+|\d+(?:\.\d+)?)\s*"
    r"(?P<suf>k|m|b|thousand|million|billion)?\b", re.I)


def parse_count(text: str | None) -> tuple[int, bool] | None:
    """(value, exact) for a displayed count, or None if it is not one.

    "1,204" -> (1204, True); "1.2M" -> (1200000, False); "12K" -> (12000, False).
    "No views" / "No comments" -> (0, True), because that is what the page says.
    """
    if text is None:
        return None
    t = text.strip()
    if re.match(r"^no\s+(views|likes|comments|shares|plays)\b", t, re.I):
        return 0, True
    m = _NUM.match(t)
    if not m:
        return None
    if re.match(r"[.,]\d", t[m.end("num"):]):
        return None  # "1,2K" or "1.234.567": separators this parser does not read
    raw, suf = m.group("num"), (m.group("suf") or "").lower()
    if suf:
        if re.search(r"[,   ]", raw):
            return None  # "1,2K" style: decimal comma, not understood
        return int(round(float(raw) * SUFFIX[suf])), False
    digits = re.sub(r"[,   ]", "", raw)
    if "." in digits:
        return None  # "1.204" could be a European thousands separator
    return int(digits), True


def count_before(keyword_pattern: str, text: str) -> str | None:
    """The count text written just before a keyword, e.g. '1.2M' in '1.2M views'."""
    m = re.search(
        r"(?<![\w.,])(\d{1,3}(?:[,  ]\d{3})+|\d+(?:\.\d+)?\s?(?:[KMB]\b)?|no)"
        r"\s*(?:" + keyword_pattern + r")\b", text, re.I)
    return m.group(1).strip() if m else None
