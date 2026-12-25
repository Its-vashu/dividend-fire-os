"""
HONESTY GUARD — Rule #65 direction-claim firewall for user-facing text.

Built: 12 Jun 2026 | Part of EVENT RADAR + PROBABILITY BANDS system.

Every Hinglish/English string the event-radar, probability-bands and big-move
modules emit MUST pass through assert_no_direction_claims() before it is written
to a JSON artifact or the Telegram brief. "kal X% upar jayega" type output is
BANNED — these modules forecast known events and volatility
WIDTH only, never direction.

Pure stdlib, no network — safe to import anywhere (CI import-smoke friendly).
"""
from __future__ import annotations

import re

# Canonical phrase every per-stock event/volatility message must carry.
REQUIRED_DISCLAIMER = "Direction UNKNOWN"

# Case-insensitive patterns that constitute a direction prediction. Scoped to
# the radar/bands modules (other engines have their own validated language).
# Matches stems, not exact conjugations, and covers many verbs: a plain word
# list lets other phrasings through.
BANNED_PATTERNS = [
    # Hinglish direction verb STEMS ("kal badhega / badh jayega / girne wala /
    # girega / chadh jayega / uchalega / tezi aayegi / upar jayega ...").
    # Hardened twice (12 Jun 2026) — romanization variants,
    # interposed words, long-vowel spellings all stem-matched.
    r"up+[ae]?r\s+(hi\s+)?ja\w*",                # upar/upper/upr [hi] ja...
    r"(niche|neeche)\s+(aa|ja)\w*",              # niche/neeche aa-/ja-
    r"\bbadh(eg|\s*ja|ne\s+wal)\w*",
    r"\bgir(eg|n[ae]|\s*ja)\w*",
    r"\bchadh\w*",
    r"\buch+h?a?l\w*",
    r"\bbha+g(eg|\s*ja)\w*",                     # bhag/bhaag eg-/ja-
    r"\buth(eg|\s*ja)\w*",                       # uthega = will rise
    r"\b(tezi|teji|mandi|rally|girawat)\s+(aa|pak)\w*",  # tezi/teji aa-/pakki
    r"\b(jump|surge|rally|spike|tezi|mandi)\s+kar(eg|egi|ne)\w*",  # jump karega
    r"\bnikl?\s*jay?ega\b",
    # English direction predictions (modal + verb list widened)
    r"(will|should|gonna|going\s+to|likely\s+to|set\s+to|poised\s+to|bound\s+to"
    r"|on\s+track\s+to)\s+(go\s+up|go\s+down|rise|fall|rally|crash|gain|drop"
    r"|surge|soar|jump|spike|tank|plunge|slide|climb|skyrocket|rebound|bounce"
    r"|dump|pump|trade\s+higher|trade\s+lower|head\s+higher|head\s+lower"
    r"|move\s+up|move\s+down|close\s+higher|close\s+lower)",
    r"expect(ed|ing)?\s+to\s+(rise|fall|gain|drop|rally|crash|surge|soar|jump"
    r"|spike|tank|plunge|slide|climb|skyrocket|rebound|bounce)",
    r"target\s+hit\s+(hoga|hogi|karega|karegi)",
    # Certainty language (Rule #30 forbidden-phrase family)
    r"\bguaranteed?\b",
    r"\bpakk[ai]\b",                             # pakka/pakki
    r"\bsure\s*-?\s*shot\b",
    r"100\s*%\s*(chance|confirm|sure|pakka)",
    r"definitely\s+(up|down|rising|falling)",
    r"rocket",          # substring on purpose: catches skyrocket/rocket banega
    r"\bmooning?\b",
    # Any explicit direction label other than UNKNOWN
    r"direction\s*[:=]?\s*(up|down|upward|downward|bullish|bearish|positive|negative)",
    r"\bbullish\b",
    r"\bbearish\b",
]

_COMPILED = [re.compile(p, re.IGNORECASE) for p in BANNED_PATTERNS]


class DirectionClaimError(ValueError):
    """A radar/band message tried to predict direction (Rule #65 violation)."""


def find_direction_claims(text: str) -> list:
    """Return the list of banned patterns matched in *text* (empty = clean)."""
    if not text:
        return []
    return [pat.pattern for pat in _COMPILED if pat.search(text)]


def assert_no_direction_claims(text: str) -> str:
    """Raise DirectionClaimError if *text* contains a direction claim.

    Returns the text unchanged so call sites can wrap message construction:
        msg = assert_no_direction_claims(build_msg(...))
    """
    hits = find_direction_claims(text)
    if hits:
        raise DirectionClaimError(
            f"Direction claim banned by Rule #65 — matched {hits} in: {text[:160]!r}")
    return text


def has_direction_unknown(text: str) -> bool:
    """Per-stock event/volatility messages must state 'Direction UNKNOWN'."""
    return REQUIRED_DISCLAIMER.lower() in (text or "").lower()
