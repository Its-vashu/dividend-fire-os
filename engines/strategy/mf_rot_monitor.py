"""
MF ROT / DIVERGENCE MONITOR - is one of my funds behaving unusually, vs its own history
and vs the funds that faced the same market?

WHAT THIS IS (Rule #65, read this before reading a number below)
---------------------------------------------------------------
MONITORING / ROT-DETECTION ONLY. Every factor here describes the PAST. It produces no
recommendation: no buy, no sell, no switch, no "better fund available", and no claim that
any fund will do well or badly next. A high attention score means "this fund is behaving
unusually versus its own history and its peers" - it is a prompt to LOOK, not a reason to
sell.

Rank LEVEL is emitted with weight 0 and labelled descriptive only, because this engine has
no evidence that a past percentile predicts a future one. What is actually scored is DECAY,
DIVERGENCE and DRAWDOWN - and no evidence is offered for those either; they are anomaly
statistics that say "look at this", nothing more.

NO EXTERNAL STATISTIC IS QUOTED IN THIS MODULE (Rule #1, Rule #65); none is held with a
citable source in the repo.

This repo has already measured the same lesson on its own data: outputs/reports/
factor_ablation.json (26-Jun-2026) shows multi-factor selection LOST on raw forward return
(16.43% vs 19.44% random) while improving drawdown and income - factor machinery here is a
risk/income allocator, not a return predictor. No accuracy or hit-rate figure is quoted for
this engine, because it has none and will not be backtested for one; any future accuracy
claim needs an out-of-sample artifact path (Rule #65).

WHAT IS SCORED (weights sum to 1.0, active-equity path)
-------------------------------------------------------
  0.35  rank_decay_12m         slope of the fund's within-category percentile over 1y
  0.25  self_history_divergence peer-relative return vs the fund's OWN 5y distribution
  0.20  relative_drawdown_3y   3y max drawdown ranked against the same-category peers
  0.20  identity_or_survival   category/name/plan/option/house change, or gone from AMFI
self_history_divergence has a survivorship bias: free data lists surviving schemes only. Every
row says so and gives the direction of the bias; it cannot be corrected here.
Index funds do NOT use that blend: they are scored on tracking gap vs the peer median of
Direct/Growth funds tracking the same index, which is a PROXY (real index TRI series are
not free), plus the same identity check.

DATA LINEAGE (Rule #66)
-----------------------
AMFI NAVAll is the OFFICIAL anchor for today's NAV, category and plan/option. mfapi.in is
a MIRROR of AMFI used for daily history. They are NOT independent sources - agreement
between them proves availability, not correctness. The only independent authority on what
the owner actually holds is the broker app.

Rule #10, stated precisely rather than reassuringly. This engine makes READ-ONLY GETs to
two places: AMFI's own NAVAll file (official), and https://api.mfapi.in - a third-party
community mirror that is NOT on Rule #10's allowed-source list. A cold run issues roughly
one GET per scheme in the peer groups, including the funds the owner holds.
So SCHEME CODES LEAVE THE MACHINE. No holdings, no units, no amounts, no name and nothing
from assets.json ever does, and nothing is uploaded or written outward. Disk caching is what
keeps that traffic to a weekly trickle. If this is ever wired into the GitHub cron, those
same GETs would issue from a cloud runner instead of this laptop - a real change of posture
that must be decided deliberately, not inherited by adding a workflow line.

Run:
  python engines/strategy/mf_rot_monitor.py        # weekly cadence; ~1 min per uncached peer set
"""
from __future__ import annotations

import os
import sys
import time
import hashlib
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json, read_json
from shared.canonical import meta_block
from shared.http_fetch import get_text, get_json
from shared import assets_store as a
from engines.data import amfi_nav

ARTIFACT = "mf_rot_monitor.json"
CACHE_DIR = os.path.join(_ROOT, "outputs", "cache", "mf_nav_history")
MFAPI_URL = "https://api.mfapi.in/mf/{code}"

# --- windows, in NAV sessions (~252 = 1 calendar year of business days) -----------------
WIN = 252                     # the trailing-return window every factor is built on
LOOKBACKS = (0, 63, 126, 189, 252)   # as-of points for the rank-decay slope (today .. 1y ago)
MIN_SESSIONS = 756            # 3y of history - below this a fund/peer is not ranked at all
DD_WIN = 756                  # drawdown window (3y)
SELF_HIST = 1260              # self-divergence lookback (5y of daily peer-relative points)
MIN_SELF_POINTS = 252         # need at least 1y of peer-relative points to place "today"

# --- thresholds -------------------------------------------------------------------------
MIN_PEERS = 10                # below this a percentile is noise with a decimal point on it
BAND_PP = 15.0                # symmetric: <= -15 pp/yr DETERIORATING, >= +15 IMPROVING
DECAY_FULL_PP = 40.0          # decay of 40 pp/yr = full 100 on the decay component
SELF_TAIL_PCT = 25.0          # self-divergence only fires in the bottom quartile of own history
NAV_TOL = 0.005               # AMFI-vs-mfapi anchor NAV must agree within 0.5% (Rule #66)
MAX_STALE_DAYS = 15           # an as-of NAV older than this is treated as missing, not carried
FEED_LAG_DAYS = 7             # how far behind the newest feed date a row may print and still
                              # count as live. NOT zero: the feed mixes dates - debt/liquid
                              # schemes price same-day while equity NAVs land a day later
                              # (on 27-Aug-2026 the newest date was 27-Aug but every equity
                              # row read 26-Aug). Dead rows linger for YEARS (code 108467
                              # still carries a 24-Apr-2020 NAV), which is what this drops.
INDEX_GAP_ATTENTION_BPS = -50.0
FEED_DATE_MIN_ROWS = 10       # a feed date must be shared by at least this many rows before
                              # it can win. One row is a typo, not the feed's date - see
                              # newest_feed_date() for the measured 150->1 peer collapse.
LOOK_AT_THESE_CUTOFF = 25     # attention >= this lands a fund on the shortlist. A JUDGEMENT
                              # CALL fitted to nothing - see CALIBRATION_NOTE.
MAX_PEERS = 60                # politeness cap on mfapi calls per category (equity sets are ~20-31)
CACHE_TTL_DAYS = 5            # weekly cadence -> a 5-day-old cached history is still fresh
THROTTLE_S = 0.15             # be a good citizen on a free community mirror
HTTP_TIMEOUT = 20

WEIGHTS = {"rank_decay": 0.35, "self_divergence": 0.25,
           "relative_drawdown": 0.20, "identity": 0.20}

# Funds excluded from monitoring BY DESIGN, with the reason shown on every render so a
# blank row is never mistaken for a clean bill of health.
EXCLUDE_LIQUID_REASON = ("liquid category - peer dispersion is negligible; "
                         "a percentile here would be noise")

SURVIVORSHIP_NOTE = (
    "SURVIVORSHIP BIAS, DISCLOSED (27-Aug-2026): every peer median in "
    "this engine - including the historical ones inside self_divergence (weight 0.25) - is "
    "computed over funds that STILL EXIST in today's AMFI feed. Funds merged or liquidated "
    "during the window are simply absent, so the historical peer median is biased upward "
    "and a fund's own past excess return is understated against it, which pushes today's "
    "self-percentile higher than the truth. It cannot be corrected on free data: AMFI "
    "publishes live schemes only and the dead cohort leaves no free record. It is disclosed "
    "rather than modelled (Rule #30), and it is a reason to read self_divergence as a "
    "prompt to look, never as a measurement of skill."
)

KNOWN_LIMITATIONS = [
    "History starts at the CURRENT scheme code. A fund that was merged or taken over "
    "carries a new code, so its pre-merger record is invisible here. Long-window numbers "
    "for such a fund describe the post-merger scheme only.",
    SURVIVORSHIP_NOTE,
    "TER, scheme-level AUM, portfolio holdings, true overlap between funds, style drift "
    "and fund-manager tenure are NOT obtainable on free data. In particular there is no "
    "way to see 'this small-cap fund has grown too big to run its strategy' - a real "
    "small-cap risk this monitor is blind to.",
    "The index-fund benchmark is a peer-median proxy, not the index TRI.",
    "AMFI and mfapi are not independent sources; mfapi mirrors AMFI.",
    "Peer sets are capped at MAX_PEERS per category and sampled by a stable hash of the "
    "scheme code. The cap is disclosed per fund in peer_pool; the sample is age-neutral "
    "and repeatable, but it is still a sample, not the whole category.",
    "Two AMFI family headers can wrap one SEBI category (e.g. 'Debt Scheme - Gilt Fund' vs "
    "'Income/Debt Oriented Schemes - Gilt Fund'). Those are NOT merged - the engine has no "
    "free regulatory source to assert they are the same category - they are reported under "
    "category_splits_detected for a human to judge.",
]


def _default_peer_pool(n: int) -> dict:
    """peer_pool block for callers that did not build one (direct analyse_fund use)."""
    return {"eligible_in_category": n, "sampled": False, "sample_size": n,
            "cap": MAX_PEERS, "note": "peer pool not reported by the caller; no cap applied"}


FRAMING = (
    "MONITORING / ROT-DETECTION ONLY. Every factor here describes the past. This repo has "
    "already measured (outputs/reports/factor_ablation.json, 2026-06-26) that multi-factor "
    "selection lost on raw forward return (16.43% vs 19.44% random) while improving "
    "drawdown and income - it is a risk/income allocator, not a return predictor."
)
PERSISTENCE_NOTE = (
    "Why rank LEVEL is emitted at weight 0: this engine offers no evidence that a past "
    "percentile predicts a future one, so it does not score one. Persistence scorecards "
    "are published on this question, but no copy of one is held on this machine and no "
    "figure from one is quoted here - treat any such number you meet elsewhere as "
    "UNVERIFIED until the source document is saved and cited (Rule #1, Rule #65). What IS "
    "measured locally is in outputs/reports/factor_ablation.json."
)
CALIBRATION_NOTE = (
    "The weights (0.35/0.25/0.20/0.20), every threshold (BAND_PP 15, DECAY_FULL_PP 40, "
    "SELF_TAIL_PCT 25, INDEX_GAP_ATTENTION_BPS -50) and the shortlist cutoff of 25 are "
    "JUDGEMENT CALLS. They are not fitted to any outcome and no artifact backs them, so "
    "the attention score is a SORT KEY for deciding what to read first - not a calibrated "
    "probability, severity or score of anything (Rule #65)."
)
ATTENTION_NOTE = (
    "A high attention score means this fund is behaving unusually versus its own history "
    "and its peers. It is a prompt to look, not a reason to sell."
)
INDEX_PROXY_NOTE = (
    "Benchmark = peer-median of Direct/Growth funds tracking the same index - a PROXY, "
    "because real index TRI series are not free. It is not the index."
)
LINEAGE_NOTE = (
    "AMFI NAVAll is the OFFICIAL anchor for today's NAV, category and plan/option; "
    "mfapi.in is a MIRROR of AMFI used for history. They are NOT independent sources - "
    "agreement proves availability, not correctness. The only independent authority on "
    "these holdings is your broker app (Rule #66)."
)


# ============================================================== PURE: text / categories
def normalise_category(raw: str) -> str:
    """AMFI's section header -> a stable peer-set key.

    The feed emits the SAME SEBI category under several spellings - 'Equity Scheme - Mid
    Cap Fund' and 'Equity Schemes - Mid Cap Fund' are separate headers in one file. Without
    this, two funds in the same category would be ranked against two different, smaller
    peer sets.
    """
    s = (raw or "").strip()
    if "(" in s and s.endswith(")"):
        s = s[s.index("(") + 1:-1]
    s = " ".join(s.split())
    s = s.replace("Schemes -", "Scheme -").replace("Schemes-", "Scheme -")
    s = s.replace("ELSS- Tax Saver Fund", "ELSS")
    s = s.replace("Sectoral Fund", "Sectoral/ Thematic").replace("Thematic Fund",
                                                                 "Sectoral/ Thematic")
    s = s.replace("Equity Savings Fund", "Equity Savings")
    return s


_CAT_FAMILY_DROP = {"SCHEME", "SCHEMES", "OPEN", "ENDED", "CLOSE", "CLOSED", "INTERVAL"}
_CAT_TAIL_DROP = {"FUND", "FUNDS", "SCHEME", "SCHEMES", "OR", "AND", "TO", "THE"}


def _cat_tokens(text: str, drop: set) -> tuple:
    """Significant words of a category fragment, order-insensitive."""
    t = (text or "").upper().replace("&", " AND ")
    t = "".join(c if (c.isalnum() or c.isspace()) else " " for c in t)
    return tuple(sorted({w for w in t.split() if w and w not in drop}))


def category_key(raw: str) -> str:
    """The PEER-GROUPING key for a category. `normalise_category` is the display label.

    FIX (27-Aug-2026): the display normaliser only merged the spellings
    the first few funds happened to use, so three SEBI categories were still split across
    two peer keys each in the live feed - every fund in them was ranked against a fraction
    of its real peer group:
        Hybrid - Multi Asset Allocation            90 rows | Multi Asset Allocation Fund  56
        Hybrid - Dynamic Asset Allocation or
                 Balanced Advantage               108 rows | Balanced Advantage Fund/
                                                             Dynamic Asset Allocation      46
        Solution Oriented Scheme - Retirement      88 rows | Solution Oriented Schemes **   18

    The key is family + the SET of significant tail words, so word order, the '**' footnote
    marker, plural 'Schemes', a trailing 'Fund' and 'or' vs '/' can no longer fork a peer
    set. It stays deliberately conservative: it merges SPELLINGS of the same words and does
    NOT assert that two differently-worded AMFI families (e.g. 'Debt Scheme - Gilt Fund' vs
    'Income/Debt Oriented Schemes - Gilt Fund') are the same SEBI category - that would be a
    claim from memory (Rule #1). Those are surfaced by `detect_category_splits` instead.
    """
    s = normalise_category(raw).replace("*", " ")
    s = " ".join(s.split())
    if " - " in s:
        family, tail = s.split(" - ", 1)
    else:
        family, tail = "", s
    return (scheme_structure(raw) + "|"
            + " ".join(_cat_tokens(family, _CAT_FAMILY_DROP)) + "|"
            + " ".join(_cat_tokens(tail, _CAT_TAIL_DROP)))


def scheme_structure(raw: str) -> str:
    """OPEN | CLOSE | INTERVAL | OTHER - the wrapper AMFI puts before the '(' .

    Close-ended and open-ended schemes must not share a peer key. `normalise_category`
    strips the wrapper and _CAT_FAMILY_DROP discards OPEN/ENDED/CLOSE/INTERVAL, so without
    this 'Close Ended Schemes(Income)' and 'Open Ended Schemes(Income)' would collapse onto
    ONE peer key.

    A close-ended fixed-maturity plan is not an open-ended fund's peer: it cannot be bought
    or redeemed on demand, and its NAV path is driven by a fixed maturity. Ranking one
    against the other is a category error, so the structure is part of the key.
    """
    head = (raw or "").split("(")[0].upper()
    if "INTERVAL" in head:
        return "INTERVAL"
    if "CLOSE" in head:
        return "CLOSE"
    if "OPEN" in head:
        return "OPEN"
    return "OTHER"


def detect_category_splits(rich: dict) -> list:
    """Categories that STILL land in different peer keys despite identical tail words.

    A diagnostic, never an automatic merge. Two AMFI family headers can wrap the same SEBI
    category ('Debt Scheme - Gilt Fund' and 'Income/Debt Oriented Schemes - Gilt Fund'),
    but deciding they are the same category is a regulatory claim this engine has no free
    source for. So it reports them and lets a human decide, instead of either silently
    merging (a fabricated peer set) or silently ignoring (split peer sets all over again).
    """
    by_tail = {}
    for r in rich.values():
        raw = (r or {}).get("category")
        if not raw:
            continue
        key = category_key(raw)
        struct, _family, tail = key.split("|", 2)
        if not tail:
            continue
        # grouped by (structure, tail) so an open-ended split is never reported as though
        # it were the same question as a close-ended one
        by_tail.setdefault((struct, tail), {}).setdefault(key, set()).add(raw)
    out = []
    for (struct, tail), keys in sorted(by_tail.items()):
        if len(keys) < 2:
            continue
        out.append({"shared_tail_words": tail,
                    "scheme_structure": struct,
                    "distinct_peer_keys": sorted(keys),
                    "raw_headers": sorted({c for v in keys.values() for c in v}),
                    "note": ("same category words under different AMFI family headers - "
                             "peer sets stay separate until a human confirms they are one "
                             "SEBI category")})
    return out


class FeedDateDiagnostics(int):
    """The unparseable-row COUNT, with the rest of the date checks attached.

    It subclasses int so the existing `feed_dates_unparseable` artifact field keeps its
    meaning and its JSON type, while `diag["future_dated"]` etc. are available to callers
    and to the tests that pin the future-date check.
    """
    def __new__(cls, detail: dict):
        self = super().__new__(cls, int(detail.get("unparseable") or 0))
        self._detail = dict(detail)
        return self

    def __getitem__(self, key):
        return self._detail[key]

    def get(self, key, default=None):
        return self._detail.get(key, default)

    def as_dict(self) -> dict:
        return dict(self._detail)


def newest_feed_date(rich: dict, today=None, min_rows: int = None) -> tuple:
    """(the feed's own NAV date, FeedDateDiagnostics) - never a bare max().

    Two guards:

    (a) The dates are externally supplied strings, so a malformed value must not raise and
        take the engine down. Unparseable values are skipped and COUNTED.

    (b) A single FUTURE-dated typo row must not become the feed date, or every real row
        looks stale and every owned fund is reported as "merged/closed/recategorised". So
        dates after `today` are dropped and counted, and the winner must be a date that at
        least `min_rows` rows agree on. The feed genuinely MIXES dates (debt and liquid
        schemes price same-day, equity lands a day later), so the rule is not "one date" -
        it is "the newest date a real block of rows shares".

    Returns ("", diag) when nothing survives, which the caller treats as an unusable feed
    and refuses to write on. It never guesses a date.
    """
    min_rows = FEED_DATE_MIN_ROWS if min_rows is None else min_rows
    if today is None:
        today_dt = datetime.now()
    elif isinstance(today, str):
        today_dt = datetime.strptime(today[:10], "%Y-%m-%d")
    else:
        today_dt = today
    counts, unparseable, future = {}, 0, 0
    for r in rich.values():
        raw = (r or {}).get("date")
        if raw is None or str(raw).strip() == "":
            continue                      # a missing date is a missing row, not corruption
        txt = str(raw).strip()
        try:
            dt = datetime.strptime(txt, "%d-%b-%Y")
        except (ValueError, TypeError):
            unparseable += 1
            continue
        if dt.date() > today_dt.date():
            future += 1                   # a NAV cannot be published for a future session
            continue
        counts[txt] = counts.get(txt, 0) + 1
    supported = {d: n for d, n in counts.items() if n >= min_rows}
    pool = supported or counts           # nothing clears the bar -> fall back to the mode
    chosen = ""
    if pool:
        if supported:
            chosen = max(pool, key=lambda d: datetime.strptime(d, "%d-%b-%Y"))
        else:                            # every date is thinly carried: take the commonest
            chosen = max(pool, key=lambda d: (pool[d],
                                              datetime.strptime(d, "%d-%b-%Y")))
    diag = FeedDateDiagnostics({
        "unparseable": unparseable,
        "future_dated": future,
        "distinct_valid_dates": len(counts),
        "rows_on_feed_date": counts.get(chosen, 0),
        "min_rows_required": min_rows,
        "thinly_supported": bool(pool and not supported),
        "note": ("feed_date is the newest date carried by at least %d rows; dates after "
                 "today and unreadable values are dropped and counted, so one bad row "
                 "cannot make every fund look merged or closed" % min_rows),
    })
    return chosen, diag


def peer_sample(codes, cap=None) -> tuple:
    """(deterministic age-NEUTRAL sample of at most `cap` codes, was_truncated).

    FIX: the old `sorted(out)[:MAX_PEERS]` kept the numerically
    smallest scheme codes. AMFI issues codes chronologically, so that was an AGE FILTER
    wearing a sample's clothes - it quietly ranked every fund against the oldest schemes
    in its category.

    Ordering is by md5(code), which has no relationship to age and is stable across runs
    and machines (unlike hash(), salted per process). Stability matters on its own: a peer
    set that churned week to week is exactly the defect to avoid.
    """
    uniq = sorted(set(codes))
    cap = MAX_PEERS if cap is None else cap
    if not cap or len(uniq) <= cap:
        return uniq, False
    ranked = sorted(uniq, key=lambda c: hashlib.md5(str(c).encode()).hexdigest())
    return sorted(ranked[:cap]), True


def max_drawdown_window(series: dict, d_start: str, d_end: str):
    """Deepest peak-to-trough decline between two CALENDAR DATES (inclusive).

    FIX: drawdown used `navs[-756:]`, i.e. the last 756 PRINTS. A
    scheme that prints less often, launched later, or has feed gaps covers a different
    calendar span in the same 756 rows, so peers were being compared over misaligned
    windows and the resulting percentile was not measuring the same market for everyone.
    """
    dates = series.get("dates") or []
    navs = series.get("navs") or []
    lo = bisect_left(dates, d_start)
    hi = bisect_right(dates, d_end)
    return max_drawdown(navs[lo:hi])


def covers_window(series: dict, d_start: str, d_end: str,
                  max_stale_days: int = MAX_STALE_DAYS) -> bool:
    """Does this series actually span [d_start, d_end]? Partial cover is NOT comparable."""
    dates = series.get("dates") or []
    if not dates or dates[0] > d_start:
        return False
    try:
        return (_dt(d_end) - _dt(dates[-1])).days <= max_stale_days
    except ValueError:
        return False


def is_index_category(category: str, name: str = "") -> bool:
    c, n = (category or "").lower(), (name or "").lower()
    return ("index fund" in c or "index funds" in c or "etf" in c
            or "index fund" in n or " etf" in n)


def is_liquid_category(category: str, name: str = "") -> bool:
    return "liquid fund" in (category or "").lower() or "liquid" in (name or "").lower()


def infer_plan_option(plan: str, option: str, name: str) -> tuple:
    """Resolve (plan, option) from the feed, falling back to the scheme NAME.

    ~41% of live rows leave Plan/Option blank. Where the name is silent too the answer is
    "" - UNKNOWN - never a guess: an unknown row is simply not admitted to a peer set.
    """
    n = (name or "")
    nl = n.lower()
    p = (plan or "").strip()
    if not p:
        p = "Direct Plan" if "direct" in nl else ("Regular Plan" if "regular" in nl else "")
    o = (option or "").strip()
    if not o:
        if "idcw" in nl or "dividend" in nl or "payout" in nl:
            o = "IDCW"
        elif "growth" in nl:
            o = "Growth"
    return p, o


def is_direct_growth(plan: str, option: str, name: str) -> bool:
    return plan_class(plan, option, name) == "Direct/Growth"


def plan_class(plan: str, option: str, name: str = "") -> str:
    """'Direct/Growth' | 'Regular/Growth' | 'Direct/IDCW' | 'Regular/IDCW' | '' (unknown).

    FIX (27-Aug-2026): the peer set was Direct/Growth-only
    but the OWNED fund was never checked, so a Regular-plan holding was ranked against a
    peer group carrying roughly 1%/yr less TER. Measured on the real
    large-cap set of 27-Aug-2026: the same fund's percentile fell 10.7 -> 7.1 -> 3.6 -> 0.0
    as the TER gap widened 0.50 -> 0.75 -> 1.00 pp, because the peer returns span only
    ~11.5pp. That is a structural handicap of the PLAN, presented as fund behaviour.

    '' is returned whenever either half is genuinely unknown - never a guess. ~41% of live
    feed rows leave Plan/Option blank, and which peer group the owner is measured against
    is far too consequential to fill in.
    """
    p, o = infer_plan_option(plan, option, name)
    pl = ("Direct" if p.lower().startswith("direct")
          else "Regular" if p.lower().startswith("regular") else "")
    ol = ("Growth" if o.lower().startswith("growth")
          else "IDCW" if o.lower().startswith("idcw") else "")
    return f"{pl}/{ol}" if pl and ol else ""


def index_token(name: str) -> str | None:
    """The index a passive fund tracks, taken from its own name ('Nifty Next 50').

    Peers for an index fund are the funds tracking the SAME index, not its SEBI category -
    'Other Scheme - Index Funds' lumps 267 Direct/Growth schemes across every index there
    is, which would make a percentile meaningless.
    """
    n = " ".join((name or "").split())
    starters = ("Nifty", "Sensex", "BSE", "S&P BSE", "Nasdaq", "NYSE", "MSCI", "CRISIL",
                "Hang Seng", "FTSE")
    stoppers = {"index", "fund", "etf", "plan", "growth", "direct", "regular", "-",
                "idcw", "scheme", "fof"}
    words = n.split()
    for i, w in enumerate(words):
        if any(w.lower() == s.split()[0].lower() for s in starters):
            out = [w]
            for nxt in words[i + 1:]:
                if nxt.strip("-").lower() in stoppers or not nxt.strip("-"):
                    break
                out.append(nxt)
            return " ".join(out).strip("- ") or None
    return None


# ============================================================== PURE: series maths
def median(xs: list):
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def _dt(day: str):
    return datetime.strptime(day, "%Y-%m-%d")


def nav_asof(series: dict, day: str, max_stale_days: int = MAX_STALE_DAYS):
    """The fund's NAV as of `day` (last published on or before it), or None.

    None when the scheme had not launched yet OR its last print before `day` is more than
    `max_stale_days` old - a long gap must not be silently carried forward as if it were a
    live observation (Rule #30: a gap stays a gap).
    """
    dates = series.get("dates") or []
    navs = series.get("navs") or []
    i = bisect_right(dates, day) - 1
    if i < 0:
        return None
    try:
        if (_dt(day) - _dt(dates[i])).days > max_stale_days:
            return None
    except ValueError:
        return None
    v = navs[i]
    return v if v and v > 0 else None


def series_return(series: dict, d_end: str, d_start: str):
    """Simple return between two calendar dates, using as-of NAVs. None if either is missing."""
    a_ = nav_asof(series, d_start)
    b_ = nav_asof(series, d_end)
    if a_ is None or b_ is None or a_ <= 0:
        return None
    return b_ / a_ - 1.0


def percentile_rank(value, peers: list):
    """Where `value` sits among `peers` (peers EXCLUDE the fund itself): 0 = worst.

    100 * count(peer < value) / n_peers. Equivalent to the classic
    count/(n-1) form when the fund is counted as one of n members of its own category.
    """
    vals = [p for p in peers if p is not None]
    if value is None or not vals:
        return None
    return round(100.0 * sum(1 for p in vals if p < value) / len(vals), 1)


def rank_slope(points: list):
    """OLS slope of percentile vs time, in percentile-points per YEAR.

    `points` = [(sessions_ago, percentile)]. Negative = the fund is drifting DOWN through
    its own peer group. None with fewer than 3 usable points.
    """
    pts = [(int(t), float(p)) for t, p in points if p is not None]
    if len(pts) < 3:
        return None
    xs = [-t / float(WIN) for t, _ in pts]          # years, increasing forward in time
    ys = [p for _, p in pts]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den <= 0:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den, 1)


def classify_trend(slope, band: float = BAND_PP) -> str:
    """Symmetric band, deliberately: an improving fund is labelled too, so the classifier
    cannot be read as a buy signal on one side and a sell signal on the other."""
    if slope is None:
        return "UNKNOWN"
    if slope <= -band:
        return "DETERIORATING"
    if slope >= band:
        return "IMPROVING"
    return "STABLE"


def decay_score(slope) -> float:
    """Only DOWNWARD drift scores. Improvement scores 0 - this is a rot detector."""
    if slope is None:
        return 0.0
    decay = max(0.0, -float(slope))
    return round(min(100.0, decay / DECAY_FULL_PP * 100.0), 1)


def self_divergence_pct(history: list, current):
    """Percentile of today's peer-relative excess return within the fund's own history."""
    vals = [h for h in history if h is not None]
    if current is None or len(vals) < MIN_SELF_POINTS:
        return None
    return round(100.0 * sum(1 for h in vals if h < current) / len(vals), 1)


def divergence_score(pct) -> float:
    """Fires only inside the bottom quartile of the fund's OWN 5y peer-relative history."""
    if pct is None:
        return 0.0
    return round(max(0.0, (SELF_TAIL_PCT - pct)) / SELF_TAIL_PCT * 100.0, 1)


def max_drawdown(navs: list):
    """Deepest peak-to-trough decline in the window, as a POSITIVE percentage."""
    vals = [v for v in navs if v and v > 0]
    if len(vals) < 2:
        return None
    peak, worst = vals[0], 0.0
    for v in vals:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1.0)
    return round(abs(worst) * 100.0, 2)


def drawdown_score(dd_rank) -> float:
    """Fires only when the fund's drawdown is WORSE than the category median (rank > 50)."""
    if dd_rank is None:
        return 0.0
    return round(max(0.0, (float(dd_rank) - 50.0)) / 50.0 * 100.0, 1)


def tracking_gap_bps(fund_ret, peer_median_ret):
    if fund_ret is None or peer_median_ret is None:
        return None
    return round(10000.0 * (fund_ret - peer_median_ret), 1)


def index_attention_score(gap_bps) -> float:
    """Only a NEGATIVE gap (tracking worse than the peer median) draws attention."""
    if gap_bps is None:
        return 0.0
    return round(min(100.0, max(0.0, -float(gap_bps))), 1)


def attention_score(rank_decay: float, self_divergence: float,
                    relative_drawdown: float, identity: float) -> float:
    """Weighted blend for the active-equity path. Rank LEVEL is not in it (weight 0)."""
    return round(WEIGHTS["rank_decay"] * float(rank_decay or 0)
                 + WEIGHTS["self_divergence"] * float(self_divergence or 0)
                 + WEIGHTS["relative_drawdown"] * float(relative_drawdown or 0)
                 + WEIGHTS["identity"] * float(identity or 0), 1)


def name_tokens(name: str) -> set:
    drop = {"fund", "plan", "direct", "regular", "growth", "option", "scheme", "the",
            "mutual", "india", "idcw", "index"}
    return {w for w in "".join(c.lower() if (c.isalnum() or c.isspace()) else " "
                              for c in (name or "")).split()
            if w and w not in drop}


def propose_codes(name: str, rich: dict, limit: int = 4) -> list:
    """Candidate scheme codes for a fund whose code is not set - for OWNER CONFIRMATION.

    Rule #66: this PROPOSES, it never writes. Nothing downstream uses these; the fund
    stays unranked until the owner confirms a code in assets.json.
    """
    want = name_tokens(name)
    if not want:
        return []
    scored = []
    for code, r in rich.items():
        have = name_tokens(r.get("name"))
        if not want <= have:
            continue
        plan, option = infer_plan_option(r.get("plan"), r.get("option"), r.get("name"))
        if plan.lower().startswith("direct") and option.lower().startswith("growth"):
            pref = 0
        elif not plan or not option:
            pref = 1                       # blank plan/option - genuinely undetermined
        else:
            pref = 2
        scored.append((pref, len(have - want), code, r))
    scored.sort()
    return [{"scheme_code": c, "name": r.get("name"), "plan": r.get("plan") or "(blank)",
             "option": r.get("option") or "(blank)", "nav": r.get("nav"),
             "nav_date": r.get("date"),
             "plan_option": ("Direct/Growth" if pref == 0 else
                             "UNDETERMINED - feed leaves plan/option blank" if pref == 1
                             else "not Direct/Growth")}
            for pref, _, c, r in scored[:limit]]


# ============================================================== IMPURE: fetch + cache
def _cache_path(code: str) -> str:
    return os.path.join(CACHE_DIR, f"{code}.json")


def _cache_fresh(payload: dict, ttl_days: int = CACHE_TTL_DAYS) -> bool:
    try:
        return (datetime.now() - datetime.fromisoformat(payload["fetched"])) \
            < timedelta(days=ttl_days)
    except Exception:
        return False


def fetch_history(code: str, use_cache: bool = True) -> dict | None:
    """{'dates': [...ISO asc...], 'navs': [...], 'meta': {...}} for one scheme, or None.

    Cached on disk (outputs/cache/mf_nav_history/, gitignored) so a re-run inside the TTL
    makes no network calls at all - a weekly monitor must not hammer a free community
    mirror, and the cache is what makes the engine cheap to re-run while developing.
    """
    p = _cache_path(code)
    if use_cache:
        cached = read_json(p)
        if isinstance(cached, dict) and _cache_fresh(cached) and cached.get("dates"):
            return cached
    raw = get_json(MFAPI_URL.format(code=code), timeout=HTTP_TIMEOUT, retries=1)
    time.sleep(THROTTLE_S)
    if not isinstance(raw, dict):
        cached = read_json(p)                      # stale cache beats nothing, but say so
        if isinstance(cached, dict) and cached.get("dates"):
            cached["stale"] = True
            return cached
        return None
    rows = raw.get("data") or []
    pairs = []
    for r in rows:
        try:
            d = datetime.strptime(r["date"], "%d-%m-%Y").strftime("%Y-%m-%d")
            v = float(r["nav"])
        except Exception:
            continue
        if v > 0:
            pairs.append((d, v))
    if not pairs:
        return None
    pairs.sort()
    keep = SELF_HIST + WIN + 30                    # everything the longest factor needs
    pairs = pairs[-keep:]
    out = {"code": str(code), "fetched": datetime.now().isoformat(timespec="seconds"),
           "meta": raw.get("meta") or {},
           "dates": [d for d, _ in pairs], "navs": [v for _, v in pairs]}
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        write_json(p, out)
    except Exception:
        pass                                        # a cache miss is not a failure
    return out


# ============================================================== per-fund analysis (pure-ish)
def feed_lag_days(row_date: str, feed_date: str):
    """Calendar days between a row's NAV date and the newest date in the feed. None if
    either is unparseable - which the caller treats as "not live"."""
    try:
        return (datetime.strptime(feed_date, "%d-%b-%Y")
                - datetime.strptime(row_date, "%d-%b-%Y")).days
    except Exception:
        return None


def is_live_row(row_date: str, feed_date: str, max_lag: int = FEED_LAG_DAYS) -> bool:
    lag = feed_lag_days(row_date, feed_date)
    return lag is not None and 0 <= lag <= max_lag


def _peer_universe(rich: dict, cat_key: str, feed_date: str, token: str = None,
                   want_plan: str = "Direct/Growth") -> list:
    """The FULL eligible peer pool: same category KEY (or same tracked index), the SAME
    plan/option class as the fund being ranked, and still printing a live NAV (dead rows
    linger for years - code 108467 still carries a 24-Apr-2020 NAV).

    Returns everything eligible. Capping is a separate, disclosed step (`peer_sample`) so
    the pool size is always reportable - the old version returned `sorted(out)[:MAX_PEERS]`,
    which both truncated silently AND truncated by age.

    `want_plan` was hardcoded to Direct/Growth: see plan_class() for the
    measured cost of ranking a Regular holding against a Direct peer group.
    """
    out = []
    for code, r in rich.items():
        if not is_live_row(r.get("date"), feed_date):
            continue
        if plan_class(r.get("plan"), r.get("option"), r.get("name")) != want_plan:
            continue
        if token is not None:
            if not is_index_category(normalise_category(r.get("category")), r.get("name")):
                continue
            if index_token(r.get("name")) != token:
                continue
        elif category_key(r.get("category")) != cat_key:
            continue
        out.append(code)
    return sorted(out)


def _identity(row: dict, meta: dict) -> dict:
    return {"category": normalise_category(row.get("category")),
            "scheme_name": row.get("name"), "plan": row.get("plan") or "(blank)",
            "option": row.get("option") or "(blank)",
            "fund_house": (meta or {}).get("fund_house") or row.get("fund_house")}


def diff_identity(prev: dict, now: dict) -> list:
    if not prev:
        return []
    return [{"field": k, "before": prev.get(k), "after": now.get(k)}
            for k in now if prev.get(k) is not None and prev.get(k) != now.get(k)]


def _plan_mismatch(fund: dict, row: dict) -> dict:
    """Does assets.json's plan for this holding agree with what the AMFI row actually is?

    Rule #66: assets.json is the owner's record of what is HELD; the AMFI row is what that
    scheme code IS. A disagreement means the code is probably pointing at the wrong plan's
    scheme, which would silently move the holding into the wrong peer group - so it is stamped on
    the row rather than resolved by picking a side.
    """
    declared = (fund.get("plan") or "").strip()
    actual = (row.get("plan") or "").strip()
    if not declared or not actual:
        return {"mismatch": False, "assets_json": declared or None,
                "amfi_feed": actual or None,
                "note": "no plan recorded on one side - nothing to compare"}
    same = declared.split()[0].lower() == actual.split()[0].lower()
    return {"mismatch": not same, "assets_json": declared, "amfi_feed": actual,
            "note": ("assets.json and the AMFI feed agree on the plan" if same else
                     "assets.json says this holding is %s but AMFI says scheme %s is %s - "
                     "confirm the scheme code against your broker app (Rule #66)"
                     % (declared, fund.get("scheme_code"), actual))}


def analyse_fund(fund: dict, rich: dict, hist: dict, peers: list, feed_date: str,
                 previous: dict, peer_pool: dict = None,
                 peer_plan_class: str = None) -> dict:
    """Everything computable for ONE owned fund. `hist` maps code -> series (fund + peers)."""
    code = fund["scheme_code"]
    series = hist.get(code) or {}
    dates = series.get("dates") or []
    row = rich.get(code) or {}
    own_plan = plan_class(row.get("plan"), row.get("option"), row.get("name"))
    out = {
        "id": fund.get("id"), "key": fund.get("key"), "name": fund.get("name"),
        "scheme_code": code, "scheme_name": row.get("name"),
        "category": normalise_category(row.get("category")),
        "history_sessions": len(dates),
        "plan_class": own_plan,
        "peer_plan_class": peer_plan_class if peer_plan_class is not None else own_plan,
        "plan_mismatch": _plan_mismatch(fund, row),
        "peers_eligible": len([c for c in peers if c != code]),   # excludes the fund itself
        "peer_pool": peer_pool or _default_peer_pool(len([c for c in peers if c != code])),
        "attention_score": 0.0, "attention_note": ATTENTION_NOTE,
    }
    prev = (previous.get(fund.get("key")) or {})
    identity = _identity(row, series.get("meta"))
    changes = diff_identity(prev.get("identity"), identity)
    out["identity"] = identity
    out["identity_change"] = {
        "changed": bool(changes), "changes": changes,
        "score": 100.0 if changes else 0.0,
        "baseline": not prev.get("identity"),
        "note": ("first run for this fund - the identity tuple is being recorded as the "
                 "baseline; changes are reported from the next run onwards"
                 if not prev.get("identity") else
                 "compares this run's category/name/plan/option/fund-house tuple against "
                 "the previous run's. A change here is a fact about the AMFI feed, not a "
                 "judgement - read the before/after and confirm against your broker app"),
    }

    # --- gates -------------------------------------------------------------------------
    amfi_nav_v = row.get("nav")
    mfapi_nav_v = (series.get("navs") or [None])[-1]
    cross = {"amfi": amfi_nav_v, "mfapi": mfapi_nav_v, "diff_pct": None, "ok": False}
    if amfi_nav_v and mfapi_nav_v:
        cross["diff_pct"] = round(abs(mfapi_nav_v - amfi_nav_v) / amfi_nav_v * 100.0, 4)
        cross["ok"] = cross["diff_pct"] <= NAV_TOL * 100.0
    out["nav_cross_check"] = cross

    if not is_live_row(row.get("date"), feed_date):
        out["status"] = "unranked"
        out["reason"] = (f"AMFI last printed a NAV for this scheme on {row.get('date')}, "
                         f"more than {FEED_LAG_DAYS} days behind the feed - treat as "
                         f"merged/closed/recategorised until confirmed")
        out["attention_score"] = round(WEIGHTS["identity"] * 100.0, 1)
        return out
    if len(dates) < MIN_SESSIONS:
        out["status"] = "unranked"
        out["reason"] = (f"only {len(dates)} sessions of NAV history "
                         f"(need {MIN_SESSIONS} = 3 years)")
        out["attention_score"] = round(WEIGHTS["identity"] * out["identity_change"]["score"], 1)
        return out
    if not cross["ok"]:
        out["status"] = "unranked"
        out["reason"] = ("AMFI and mfapi disagree on today's NAV "
                         f"({amfi_nav_v} vs {mfapi_nav_v}) - dropped rather than used (Rule #66)")
        # FIX: this was the ONLY unranked path that returned with
        # attention_score still at its initialised 0.0, so a Rule #66 source conflict -
        # the most suspicious state this engine can detect - sorted to the very bottom of
        # the artifact and of /funds, below every quiet fund.
        out["attention_score"] = round(WEIGHTS["identity"] * 100.0, 1)
        return out
    if not own_plan:
        out["status"] = "unranked"
        out["reason"] = ("AMFI leaves this scheme's plan/option blank and the name does not "
                         "settle it, so there is no peer group to rank it against - a guess "
                         "here would silently choose between Direct and Regular peers, which "
                         "differ by roughly 1%/yr of TER")
        out["attention_score"] = round(WEIGHTS["identity"] * out["identity_change"]["score"], 1)
        return out
    if out["peers_eligible"] < MIN_PEERS:
        out["status"] = "unranked"
        out["reason"] = (f"only {out['peers_eligible']} eligible Direct/Growth peers with usable history "
                         f"(need {MIN_PEERS}) - a percentile against fewer is noise")
        out["attention_score"] = round(WEIGHTS["identity"] * out["identity_change"]["score"], 1)
        return out

    out["status"] = "monitored"
    today = dates[-1]
    peer_codes = [c for c in peers if c in hist and c != code]
    peer_series = [hist[c] for c in peer_codes]

    def _asof_date(back: int):
        i = len(dates) - 1 - back
        return dates[i] if i >= 0 else None

    def _win_start(d_end: str):
        i = bisect_right(dates, d_end) - 1 - WIN
        return dates[i] if i >= 0 else None

    # --- rank LEVEL (weight 0, descriptive only) ---------------------------------------
    def _level(window: int):
        start_i = len(dates) - 1 - window
        if start_i < 0:
            return None, 0
        d0 = dates[start_i]
        f = series_return(series, today, d0)
        pr = [series_return(s, today, d0) for s in peer_series]
        pr = [x for x in pr if x is not None]
        return (percentile_rank(f, pr) if len(pr) >= MIN_PEERS else None), len(pr)

    p1, n1 = _level(WIN)
    p3, n3 = _level(WIN * 3)
    out["rank_level"] = {
        "percentile_1y": p1, "peers_1y": n1,
        "percentile_3y": p3, "peers_3y": n3,
        "weight": 0, "label": "descriptive only",
        "peers_note": ("Each window is ranked against the peers that actually HAVE that "
                       "window, so peers_1y is larger than peers_3y - a fund launched two "
                       "years ago is a real 1-year peer. Until 27-Aug-2026 a 3-year history "
                       "gate was applied to the peer set for EVERY window, so percentile_1y "
                       "was not a 1-year percentile at all."),
        "note": PERSISTENCE_NOTE,
    }

    # --- rank DECAY over 12 months, against ONE STABLE peer set -------------------------
    # Without this, each of the five percentiles would be computed
    # against whichever peers happen to have data at that date. A fund whose behaviour
    # never changed could then show "decay" purely because the peer universe changed
    # underneath the regression. So a peer must have a usable return at EVERY one of the
    # five points to take part at all, and if fewer than MIN_PEERS clear that bar the slope
    # is not emitted - refusing to score beats scoring universe churn.
    windows = []
    for back in LOOKBACKS:
        d_end = _asof_date(back)
        d_start = _win_start(d_end) if d_end else None
        if d_end and d_start:
            windows.append((back, d_end, d_start))
    stable_codes, peer_rets = [], {}
    for c in peer_codes:
        rets, ok = {}, True
        for back, d_end, d_start in windows:
            r = series_return(hist[c], d_end, d_start)
            if r is None:
                ok = False
                break
            rets[back] = r
        if ok and windows:
            stable_codes.append(c)
            peer_rets[c] = rets
    stable = len(windows) >= 3 and len(stable_codes) >= MIN_PEERS
    pts = []
    for back, d_end, d_start in windows:
        f = series_return(series, d_end, d_start)
        pr = [peer_rets[c][back] for c in stable_codes]
        pts.append({"sessions_ago": back, "as_of": d_end,
                    "percentile": (percentile_rank(f, pr) if stable else None),
                    "peers": len(stable_codes)})
    slope = rank_slope([(p["sessions_ago"], p["percentile"]) for p in pts]) if stable else None
    out["rank_decay"] = {
        "slope_pp_per_year": slope, "trend": classify_trend(slope),
        "score": decay_score(slope), "points": pts,
        "band_pp": BAND_PP,
        "peer_set_stable": bool(stable),
        "peers_used": len(stable_codes),
        "peers_available": len(peer_codes),
        "reason": (None if stable else
                   f"only {len(stable_codes)} of {len(peer_codes)} peers have a usable "
                   f"return at ALL {len(windows)} regression points (need {MIN_PEERS}), so "
                   f"there is no stable peer set to regress against - not scored, because a "
                   f"slope fitted across a shifting peer set measures universe churn rather "
                   f"than the fund"),
        "peer_set_note": ("All five points are ranked against the SAME peers - a peer must "
                          "span the whole 12 months to be counted at any point."),
        "endpoints": {"a_year_ago": pts[-1]["percentile"] if pts else None,
                      "today": pts[0]["percentile"] if pts else None},
        "percentile_change_pp": (
            None if not pts or pts[0]["percentile"] is None or pts[-1]["percentile"] is None
            else round(pts[0]["percentile"] - pts[-1]["percentile"], 1)),
        "overlapping_windows": True,
        "note": ("Slope of the fund's within-category percentile over the last year, in "
                 "percentile points. Symmetric band, so improvement is labelled too. "
                 "Read the endpoints, not the rate: the five observations are trailing "
                 "1-year returns taken 63 sessions apart, so consecutive points share about "
                 "three quarters of their window and the fit has far fewer effective "
                 "degrees of freedom than five - the slope is descriptive of this window "
                 "only and must not be extrapolated. It is an anomaly statistic: NO "
                 "EVIDENCE IS OFFERED that rank decay predicts anything, and none is "
                 "borrowed from statistics about rank LEVEL, which this engine scores at "
                 "weight 0 precisely because it does not trust it (Rule #65)."),
    }

    # --- self-history divergence (fund-specific, market stripped out) -------------------
    excess = []
    for i in range(max(0, len(dates) - 1 - SELF_HIST), len(dates)):
        d_end = dates[i]
        d_start = _win_start(d_end)
        if not d_start:
            continue
        f = series_return(series, d_end, d_start)
        if f is None:
            continue
        pr = [x for x in (series_return(s, d_end, d_start) for s in peer_series)
              if x is not None]
        if len(pr) < MIN_PEERS:
            continue
        m = median(pr)
        if m is not None:
            excess.append(f - m)
    now_excess = excess[-1] if excess else None
    self_pct = self_divergence_pct(excess[:-1] if len(excess) > 1 else [], now_excess)
    self_win_start = dates[max(0, len(dates) - 1 - SELF_HIST)]
    peers_at_start = sum(1 for c in peer_codes
                         if (hist[c].get("dates") or [""])[0] <= self_win_start)
    out["self_divergence"] = {
        "excess_vs_peer_median_pct": (round(now_excess * 100, 2)
                                      if now_excess is not None else None),
        "self_percentile": self_pct, "history_points": max(0, len(excess) - 1),
        "score": divergence_score(self_pct),
        "survivorship_bias": {
            "present": True,
            "direction": ("UPWARD on the historical peer median, so this fund's OWN past "
                          "excess is understated and today's self-percentile reads HIGHER "
                          "than it truly is - survivorship makes this factor look kinder to "
                          "the past than reality was"),
            "peers_now": len(peer_codes),
            "peers_with_history_at_window_start": peers_at_start,
            "window_start": self_win_start,
            "why_not_corrected": ("AMFI publishes surviving schemes only; funds merged or "
                                  "liquidated inside the window leave no free record, so "
                                  "the dead cohort cannot be reconstructed. Disclosed, not "
                                  "modelled (Rule #30)."),
            "weight_carried": WEIGHTS["self_divergence"],
            "note": SURVIVORSHIP_NOTE,
        },
        "note": ("Trailing-1y return MINUS the eligible-peer median, placed inside the "
                 "fund's own 5-year distribution of that same number. Subtracting the peer "
                 "median strips out market-wide drawdowns, so it reflects fund-specific "
                 "divergence rather than beta. An anomaly statistic, not a forecast."),
    }

    # --- 3y drawdown over ONE CALENDAR WINDOW, ranked against funds that faced it -------
    # FIX: this used navs[-756:], i.e. the last 756 PRINTS, which is a
    # different calendar span for any scheme that prints less often, launched later, or has
    # feed gaps - so peers were compared over misaligned windows. The window is now dates,
    # and a peer that does not cover the whole of it is EXCLUDED and counted, not compared
    # over a shorter span.
    dd_end = dates[-1]
    dd_start = dates[max(0, len(dates) - 1 - DD_WIN)]
    f_dd = max_drawdown_window(series, dd_start, dd_end)
    dd_codes = [c for c in peer_codes if covers_window(hist[c], dd_start, dd_end)]
    peer_dd = [x for x in (max_drawdown_window(hist[c], dd_start, dd_end) for c in dd_codes)
               if x is not None]
    dd_rank = percentile_rank(f_dd, peer_dd) if len(peer_dd) >= MIN_PEERS else None
    out["relative_drawdown"] = {
        "max_dd_pct": f_dd, "peer_rank_pct": dd_rank, "peers": len(peer_dd),
        "window_start": dd_start, "window_end": dd_end,
        "peers_excluded_short_history": len(peer_codes) - len(dd_codes),
        "peer_median_dd_pct": (round(median(peer_dd), 2) if peer_dd else None),
        "score": drawdown_score(dd_rank),
        "window_note": ("Every fund here is measured over the SAME calendar window "
                        f"({dd_start} to {dd_end}); peers that do not span it are excluded "
                        "rather than compared over a shorter, easier period."),
        "note": ("Downside only, peer-relative: 100 = the deepest 3y drawdown in the "
                 "category. Realised pain vs funds that faced the same market - no claim "
                 "that a high rank predicts future loss."),
    }

    out["attention_score"] = attention_score(
        out["rank_decay"]["score"], out["self_divergence"]["score"],
        out["relative_drawdown"]["score"], out["identity_change"]["score"])
    out["weights"] = dict(WEIGHTS)
    return out


def analyse_index_fund(fund: dict, rich: dict, hist: dict, peers: list,
                       token: str, previous: dict) -> dict:
    """Index funds get the tracking-gap path instead - a category percentile is meaningless
    for a passive fund; the honest question is whether it tracks as well as the others
    tracking the same index."""
    code = fund["scheme_code"]
    series = hist.get(code) or {}
    dates = series.get("dates") or []
    row = rich.get(code) or {}
    prev = (previous.get(fund.get("key")) or {})
    identity = _identity(row, series.get("meta"))
    changes = diff_identity(prev.get("identity"), identity)
    out = {
        "id": fund.get("id"), "key": fund.get("key"), "name": fund.get("name"),
        "scheme_code": code, "scheme_name": row.get("name"),
        "category": normalise_category(row.get("category")), "is_index": True,
        "history_sessions": len(dates),
        "peers_eligible": len([c for c in peers if c != code]),   # excludes the fund itself
        "identity": identity,
        "identity_change": {"changed": bool(changes), "changes": changes,
                            "score": 100.0 if changes else 0.0,
                            "baseline": not prev.get("identity")},
        "attention_note": ATTENTION_NOTE,
    }
    if len(dates) < WIN + 1:
        out["status"] = "unranked"
        out["reason"] = (f"only {len(dates)} sessions of NAV history - need "
                         f"{WIN + 1} (1 year) to measure a tracking gap")
        out["attention_score"] = round(out["identity_change"]["score"] * WEIGHTS["identity"], 1)
        return out
    if out["peers_eligible"] < MIN_PEERS:
        out["status"] = "unranked"
        out["reason"] = (f"only {out['peers_eligible']} Direct/Growth funds tracking "
                         f"'{token}' with usable history (need {MIN_PEERS})")
        out["attention_score"] = round(out["identity_change"]["score"] * WEIGHTS["identity"], 1)
        return out

    out["status"] = "monitored"
    today = dates[-1]
    d0 = dates[len(dates) - 1 - WIN]
    f = series_return(series, today, d0)
    pr = [x for x in (series_return(hist[c], today, d0)
                      for c in peers if c in hist and c != code) if x is not None]
    gap = tracking_gap_bps(f, median(pr))
    out["index_tracking"] = {
        "index_token": token, "peers": len(pr),
        "fund_1y_return_pct": (round(f * 100, 2) if f is not None else None),
        "peer_median_1y_return_pct": (round(median(pr) * 100, 2) if pr else None),
        "gap_bps": gap,
        "flag": ("ATTENTION" if gap is not None and gap <= INDEX_GAP_ATTENTION_BPS else "OK"),
        "score": index_attention_score(gap),
        "proxy_note": INDEX_PROXY_NOTE,
    }
    out["attention_score"] = round(max(out["index_tracking"]["score"],
                                       out["identity_change"]["score"]), 1)
    return out


# ============================================================== gather + build
def automation_status() -> dict:
    """Is anything actually refreshing this artifact? Answered by INSPECTION, not memory.

    The engine is in neither shared/engine_registry.py
    nor the daily cron, so the "weekly monitor" runs only when a human runs it, and /funds
    renders a bare date with no staleness guard - the same silent-staleness failure this
    engine exists to detect. Both files live outside this module and cannot be edited from
    here, so the honest move is to look and say so. Detecting it (rather than hardcoding
    "manual only") means this line corrects itself on the day the wiring lands.
    """
    def _mentions(rel: str) -> bool:
        try:
            with open(os.path.join(_ROOT, rel), encoding="utf-8", errors="replace") as fh:
                return "mf_rot_monitor" in fh.read()
        except Exception:
            return False

    in_reg = _mentions(os.path.join("shared", "engine_registry.py"))
    in_cron = _mentions(os.path.join(".github", "workflows", "autonomous_daily.yml"))
    wired = in_reg and in_cron
    return {
        "in_engine_registry": in_reg,
        "in_daily_cron": in_cron,
        "refresh": ("automated - refreshed by the daily cron and covered by the registry's "
                    "freshness guard" if wired else
                    "MANUAL ONLY - nothing refreshes this artifact on a schedule, so treat "
                    "`generated` as the as-of date and re-run the engine before relying on "
                    "it. Registry freshness guards are keyed off shared/engine_registry.py, "
                    "which this engine is not in, so no staleness warning will ever fire."),
        "note": ("Detected by reading shared/engine_registry.py and "
                 ".github/workflows/autonomous_daily.yml, not asserted from memory. Wiring "
                 "both is deliberate: the cron would move the ~117 outbound mfapi GETs off "
                 "this laptop onto a cloud runner (see the Rule #10 paragraph above)."),
    }


def load_report(path: str = None) -> dict | None:
    """The last written artifact, or None. This is what the /funds page reads.

    Deliberately NOT build(): a page render must never trigger an AMFI feed read plus ~70
    mfapi calls. The engine runs weekly and the page reads what it wrote (Rule #67 - read
    the artifact, do not recompute a second, divergent copy of the same numbers).
    """
    r = read_json(path or str(output_path(ARTIFACT, "reports")))
    return r if isinstance(r, dict) and r.get("funds") is not None else None


def _previous(path: str = None) -> dict:
    """Last run's per-fund identity + absence counter, keyed by assets.json `key`."""
    prev = read_json(path or str(output_path(ARTIFACT, "reports")))
    if not isinstance(prev, dict):
        return {}
    return {f.get("key"): f for f in (prev.get("funds") or []) if f.get("key")}


def gather(use_cache: bool = True) -> dict:
    """The only impure step: one AMFI feed read + one mfapi call per uncached scheme."""
    text = get_text(amfi_nav.NAVALL_URL, timeout=amfi_nav.HTTP_TIMEOUT,
                    retries=amfi_nav.HTTP_RETRIES,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                           "portfoliosync/1.0"})
    if not text:
        return {"ok": False, "reason": "AMFI feed unreachable - no fresh data, "
                                       "previous artifact left untouched"}
    rich = amfi_nav.parse_navall_rich(text)
    if len(rich) < 100:
        return {"ok": False,
                "reason": f"AMFI feed parsed to only {len(rich)} rows - refusing to write"}
    # Validated, never a bare max() over ~14,290 feed strings.
    feed_date, bad_dates = newest_feed_date(rich)
    if not feed_date:
        return {"ok": False,
                "reason": (f"no usable NAV date in the AMFI feed "
                           f"({bad_dates['unparseable']} unreadable, "
                           f"{bad_dates['future_dated']} dated in the future) - "
                           f"refusing to write")}
    category_splits = detect_category_splits(rich)

    store = a.load()
    previous = _previous()
    funds, excluded, proposals = [], [], []
    hist: dict = {}

    for m in store.get("mf", []):
        code = m.get("scheme_code")
        name = m.get("name") or m.get("key")
        if is_liquid_category("", name):
            excluded.append({"key": m.get("key"), "name": name, "status": "excluded",
                             "reason": EXCLUDE_LIQUID_REASON})
            continue
        if not code:
            cands = propose_codes(name, rich)
            excluded.append({
                "key": m.get("key"), "name": name, "status": "unranked",
                "reason": "cannot evaluate - scheme_code is not set in assets.json",
                "fix": ("confirm the right scheme code against your broker app and set it in "
                        "assets.json (Rule #66: the broker is the authority; this engine "
                        "proposes, it never writes)"),
                "candidate_codes_for_owner_confirmation": cands,
            })
            if cands:
                proposals.append({"key": m.get("key"), "name": name, "candidates": cands})
            continue
        code = str(code)
        if code not in rich:
            prev = previous.get(m.get("key")) or {}
            misses = int(prev.get("missing_from_feed_runs") or 0) + 1
            excluded.append({
                "key": m.get("key"), "name": name, "scheme_code": code,
                "status": "unranked", "missing_from_feed_runs": misses,
                "reason": ("not in today's AMFI feed (possible merger/closure/"
                           "recategorisation)" if misses < 2 else
                           "absent from the AMFI feed on 2 consecutive runs - check for a "
                           "merger, closure or recategorisation"),
                "identity_change_score": 100.0 if misses >= 2 else 0.0,
            })
            continue
        funds.append({**m, "scheme_code": code})

    # --- build the peer universes, then fetch history once per unique scheme ------------
    plan = []
    for f in funds:
        row = rich[f["scheme_code"]]
        cat = normalise_category(row.get("category"))
        cat_k = category_key(row.get("category"))
        is_idx = is_index_category(cat, row.get("name"))
        tok = index_token(row.get("name")) if is_idx else None
        # FIX: peers must share the OWNED fund's plan/option class, not a
        # hardcoded Direct/Growth. An unknown plan yields no pool at all - analyse_fund
        # then reports the fund unranked rather than ranking it against a guessed group.
        want_plan = plan_class(row.get("plan"), row.get("option"), row.get("name"))
        if (is_idx and not tok) or not want_plan:
            pool = []
        else:
            pool = _peer_universe(rich, cat_k, feed_date, token=tok, want_plan=want_plan)
        pool = [c for c in pool if c != f["scheme_code"]]      # never a peer of itself
        # FIX: a disclosed, age-neutral sample instead of sorted()[:MAX_PEERS].
        peers, truncated = peer_sample(pool, MAX_PEERS)
        plan_label = want_plan or "UNKNOWN plan/option"
        pool_block = {
            "eligible_in_category": len(pool),
            "sampled": bool(truncated),
            "sample_size": len(peers),
            "cap": MAX_PEERS,
            "category_key": cat_k,
            "plan_class": plan_label,
            "note": ((f"category has {len(pool)} eligible {plan_label} peers; a "
                      f"{len(peers)}-fund sample was taken (stable hash of the scheme code, "
                      f"which is age-neutral and repeatable) to cap calls on a free mirror")
                     if truncated else
                     f"all {len(pool)} eligible {plan_label} peers used; no sample taken"),
        }
        plan.append((f, cat, peers, tok, is_idx, pool_block, want_plan))

    need = sorted({f["scheme_code"] for f, _, _, _, _, _, _ in plan}
                  | {c for _, _, peers, _, _, _, _ in plan for c in peers})
    fetched = failed = 0
    for code in need:
        s = fetch_history(code, use_cache=use_cache)
        if s and s.get("dates"):
            hist[code] = s
            fetched += 1
        else:
            failed += 1

    rows = []
    for f, cat, peers, tok, is_idx, pool_block, want_plan in plan:
        # FIX: the peer gate is the SHORTEST window any factor needs (1 year),
        # not MIN_SESSIONS. Applying the 3-year gate here meant "percentile_1y" excluded
        # every peer younger than three years, so it was never a 1-year percentile. Each
        # factor now qualifies its own peers for its own window, further down.
        usable = [c for c in peers
                  if c in hist and len(hist[c].get("dates") or []) >= WIN + 1]
        if f["scheme_code"] not in hist:
            rows.append({"id": f.get("id"), "key": f.get("key"), "name": f.get("name"),
                         "scheme_code": f["scheme_code"], "status": "unranked",
                         "category": cat, "attention_score": 0.0, "peer_pool": pool_block,
                         "reason": "NAV history unavailable from mfapi.in for this scheme",
                         "attention_note": ATTENTION_NOTE})
            continue
        if is_idx:
            row = analyse_index_fund(f, rich, hist, usable, tok, previous)
            row["peer_pool"] = pool_block
            rows.append(row)
        else:
            rows.append(analyse_fund(f, rich, hist, usable, feed_date, previous,
                                     peer_pool=pool_block, peer_plan_class=want_plan))

    rows.sort(key=lambda r: (-(r.get("attention_score") or 0), r.get("name") or ""))
    total = len(store.get("mf", []))
    return {
        "ok": True, "feed_date": feed_date, "schemes_in_feed": len(rich),
        "feed_dates_unparseable": bad_dates,
        "feed_date_diagnostics": bad_dates.as_dict(),
        "category_splits_detected": category_splits,
        "schemes_fetched": fetched, "schemes_unavailable": failed,
        "funds": rows + excluded,
        "monitored": sum(1 for r in rows if r.get("status") == "monitored"),
        "total_funds": total,
        "code_proposals": proposals,
    }


def build(write: bool = True, use_cache: bool = True) -> dict:
    g = gather(use_cache=use_cache)
    if not g.get("ok"):
        # Degrade honestly: write NOTHING. The previous artifact stays byte-identical
        # rather than being replaced by a fresher-looking but emptier one.
        return {"ok": False, "reason": g.get("reason"), "written": False}

    monitored = g["monitored"]
    total = g["total_funds"]
    not_monitored = [f for f in g["funds"] if f.get("status") != "monitored"]
    coverage = (f"{monitored} of {total} fund{'s' if total != 1 else ''} monitored."
                + (" Not monitored: " + "; ".join(
                    f"{f.get('name')} ({f.get('reason')})" for f in not_monitored) + "."
                   if not_monitored else ""))
    watch = [f["name"] for f in g["funds"]
             if f.get("status") == "monitored"
             and (f.get("attention_score") or 0) >= LOOK_AT_THESE_CUTOFF]

    # artifact_type must come from the vocabulary in shared/canonical.py (Rule #67). This
    # artifact derives from no canonical file: it is the sole writer of its own numbers,
    # straight off the two upstreams named below.
    meta = meta_block("canonical-adjacent", "engines/strategy/mf_rot_monitor.py")
    meta["upstream_sources"] = [amfi_nav.NAVALL_URL, MFAPI_URL.format(code="{code}")]
    meta["upstream_note"] = LINEAGE_NOTE
    meta["feed_date"] = g["feed_date"]

    out = {
        "_meta": meta,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "framing": FRAMING,
        "coverage": coverage,
        "monitored": monitored,
        "total_funds": total,
        "feed_date": g["feed_date"],
        "schemes_in_feed": g["schemes_in_feed"],
        "feed_dates_unparseable": int(g.get("feed_dates_unparseable", 0)),
        "feed_date_diagnostics": g.get("feed_date_diagnostics", {}),
        "category_splits_detected": g.get("category_splits_detected", []),
        "schemes_fetched": g["schemes_fetched"],
        "schemes_unavailable": g["schemes_unavailable"],
        "weights": dict(WEIGHTS),
        "calibration_note": CALIBRATION_NOTE,
        "look_at_these_cutoff": LOOK_AT_THESE_CUTOFF,
        "automation": automation_status(),
        "look_at_these": watch,
        "funds": g["funds"],
        "code_proposals": g["code_proposals"],
        "attention_note": ATTENTION_NOTE,
        "persistence_note": PERSISTENCE_NOTE,
        "lineage_note": LINEAGE_NOTE,
        "index_proxy_note": INDEX_PROXY_NOTE,
        "freshness_incident": (
            "Disclosed 27-Aug-2026: the stored NAVs on record were frozen at 19-Aug-2026 "
            "because AMFI changed the NAVAll feed from 6 to 8 columns and the parser "
            "silently skipped every row. The parser is fixed; earlier NAV-derived numbers "
            "were up to 8 days stale."),
        "note": ("No recommendation is produced here - no buy, sell, switch or ranking of "
                 "funds the owner does not hold. Rank level is emitted with weight 0. "
                 "TER, scheme AUM, portfolio holdings/overlap, style drift and fund-manager "
                 "tenure are NOT available on free data and are not modelled or implied."),
        "known_limitations": list(KNOWN_LIMITATIONS),
    }
    if write:
        write_json(output_path(ARTIFACT, "reports"), out)
        out["written"] = True
    return out


def _print(out: dict) -> None:
    if not out.get("ok", True) and out.get("reason"):
        print("mf_rot_monitor: no fresh data -", out["reason"])
        print("  previous artifact left untouched (nothing written).")
        return
    print(f"MF ROT / DIVERGENCE MONITOR ({out['generated']} IST)  feed {out['feed_date']}")
    print(f"  {out['coverage']}")
    print(f"  {out['framing']}")
    print("")
    for f in out["funds"]:
        st = f.get("status")
        if st != "monitored":
            print(f"  {(f.get('name') or '?'):<26} [{st or 'excluded':<9}] {f.get('reason')}")
            for c in (f.get("candidate_codes_for_owner_confirmation") or []):
                print(f"        candidate for owner confirmation: {c['scheme_code']} "
                      f"{c['name'][:44]} [{c['plan_option']}] plan={c['plan']} "
                      f"option={c['option']} NAV {c['nav']}")
            continue
        if f.get("is_index"):
            it = f["index_tracking"]
            print(f"  {f['name']:<26} [index   ] track gap {it['gap_bps']} bps vs peer-median "
                  f"of {it['peers']} '{it['index_token']}' funds ({it['flag']})  "
                  f"attention {f['attention_score']}")
            continue
        rl, rd, sd, dd = (f["rank_level"], f["rank_decay"], f["self_divergence"],
                          f["relative_drawdown"])
        print(f"  {f['name']:<26} [{f['category']}]  peers {f['peers_eligible']}")
        print(f"        rank level 1y {rl['percentile_1y']} / 3y {rl['percentile_3y']} pct "
              f"(weight 0, descriptive only)")
        print(f"        rank decay  {rd['slope_pp_per_year']} pp/yr -> {rd['trend']} "
              f"(score {rd['score']})")
        print(f"        divergence  excess {sd['excess_vs_peer_median_pct']}% at self-pct "
              f"{sd['self_percentile']} over {sd['history_points']} pts (score {sd['score']})")
        print(f"        drawdown 3y {dd['max_dd_pct']}% vs peer median "
              f"{dd['peer_median_dd_pct']}%, rank {dd['peer_rank_pct']} (score {dd['score']})")
        print(f"        identity    {'CHANGED ' + str(rd and f['identity_change']['changes']) if f['identity_change']['changed'] else 'unchanged'}"
              f"{' (baseline run)' if f['identity_change'].get('baseline') else ''}")
        print(f"        ATTENTION   {f['attention_score']}")
    if out.get("look_at_these"):
        print(f"\n  Look at these (attention >= {out.get('look_at_these_cutoff')}, unusual "
              f"vs own history + peers, NOT a sell signal):",
              ", ".join(out["look_at_these"]))
    print("\n ", out["attention_note"])
    print(" ", out["persistence_note"])
    if out.get("calibration_note"):
        print(" ", out["calibration_note"])
    auto = out.get("automation") or {}
    if auto.get("refresh"):
        print(" ", auto["refresh"])


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    _print(build())
