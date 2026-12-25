"""PACK VIEW — the structured render-layer of answer_pack.json.

WHY THIS EXISTS. `answers[]` is a flat FAQ: twelve question/answer STRINGS. A phone app
built on that alone can only ever be a wall of paragraphs, which is exactly what v1 looked
like — a debug dump with rounded corners. The numbers a screen actually wants to show BIG
(net worth, the sleeve split, the SIP, the month-by-month dividend, the per-holding
result) all exist in the source artifacts; the pack simply never emitted them in a shape a
layout could use.

THE CONTRACT IS UNCHANGED: every string here is formatted in PYTHON. The renderer places
strings, it never formats a number, never does arithmetic on money, and never learns a
canonical field path (Rules #23/#67). The only numbers that cross the wire are `bar`
fractions in 0..1 — pure layout widths, never money — precomputed here for the same reason.

`_meta.artifact_type` stays `derived`: this block is a re-shaping of values that other
canonical artifacts own. It never invents a figure. Where an input is missing the field
says so ('pata nahi') rather than rendering a zero (Rule #30).
"""
from __future__ import annotations

from shared.plain_words import shown


# Groups in the order a person should read them: flagged holdings first. The codes are
# internal; the app shows shared.plain_words.shown(code).
_VERDICT_ORDER = ("EXIT", "REPLACE", "TRIM", "ADD", "WATCH", "HOLD")

_VERDICT_NOTE = {
    "EXIT": "Kisi safety rule mein fail. Wajah har stock ke saath likhi hai.",
    "REPLACE": "Aapke rules se mel nahi khata. Wajah saath likhi hai.",
    "TRIM": "Aapki limit se bahar.",
    "ADD": "Aapke price filter se mel khata hai.",
    "WATCH": "Kisi rule ne kuch paaya hai.",
    "HOLD": "Kisi rule ne kuch nahi paaya.",
}


def _f(x):
    """Numeric or None — bools are not numbers here."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x)


def _age_label(fr: dict) -> str:
    """'aaj' / '6 din purana' — the ONE place freshness becomes words for a screen.

    v1 said it three times per card (a badge, a 'STALE:' prefix inside the sentence, and a
    footer) which made every row look equally alarming and so carried no signal at all.
    """
    if not isinstance(fr, dict):
        return ""
    d = fr.get("age_days")
    if not isinstance(d, int):
        return ""
    if d <= 0:
        return "aaj"
    if d == 1:
        return "kal"
    return f"{d} din purana"


def _fr_of(answers: dict, aid: str) -> dict:
    a = answers.get(aid) or {}
    return a.get("freshness") or {}


def _status_of(answers: dict, aid: str) -> str:
    return (answers.get(aid) or {}).get("status") or "GAP"


# --------------------------------------------------------------------------- hero / split

def _floor_note(networth: dict) -> str:
    """One line, not the report paragraph.

    networth.json's `excludes_note` is written for a report reader and runs four lines.
    Rendered under the headline on a phone it was a block of orange that buried the
    split rows it was meant to qualify. The CLAIM is unchanged — this total is a floor,
    the real figure is higher — only the word count is.
    """
    if not (networth or {}).get("is_floor"):
        return ""
    unknown = ((networth.get("breakdown") or {}).get("mutual_funds") or {}).get(
        "value_unknown_funds") or []
    who = f" ({', '.join(unknown)})" if unknown else ""
    return (f"Ye FLOOR hai — {len(unknown) or 1} fund ki value nahi pata{who}, "
            "isliye chhod diya (Rs 0 nahi gina). Asli total isse zyada hai.")


def _hero(networth: dict, answers: dict, inr) -> dict:
    total = _f((networth or {}).get("total"))
    fr = _fr_of(answers, "networth")
    return {
        "value": inr(total),
        "caption": "Total paisa",
        "status": _status_of(answers, "networth"),
        "age": _age_label(fr),
        # networth.json sets this when a sleeve's value could not be read at all: the
        # headline is then a FLOOR, not the total. Saying so is the whole point (Rule #30).
        "is_floor": bool((networth or {}).get("is_floor")),
        "floor_note": _floor_note(networth),
    }


_SLEEVES = (
    ("equity", "Shares"),
    ("mutual_funds", "Mutual funds"),
    ("us_stocks", "US stocks"),
)


def _splits(networth: dict, inr) -> list:
    bd = (networth or {}).get("breakdown") or {}
    out = []
    for key, label in _SLEEVES:
        row = bd.get(key) or {}
        val = _f(row.get("value"))
        p = _f(row.get("pct"))
        out.append({
            "label": label,
            "value": inr(val),
            "pct": "pata nahi" if p is None else f"{p:.0f}%",
            "bar": 0.0 if p is None else max(0.0, min(1.0, p / 100.0)),
            # A sleeve can be partly unpriced — the split is then honest-but-incomplete.
            "note": _sleeve_note(key, row),
        })
    return out


def _sleeve_note(key: str, row: dict) -> str:
    if key == "equity":
        priced, held = row.get("priced"), row.get("holdings")
        if isinstance(priced, int) and isinstance(held, int) and priced < held:
            return f"{held - priced} ka bhaav nahi mila"
        return ""
    if key == "mutual_funds":
        unknown = row.get("value_unknown_funds") or []
        if unknown:
            return f"{len(unknown)} fund ki value nahi pata ({', '.join(unknown)})"
    return ""


# ------------------------------------------------------------------------------- tiles

# The four numbers worth a glance, in the order they matter to a small SIP investor.
_TILE_SPECS = (
    ("monthly_sip", "Har mahine", "ja raha hai"),
    ("dividend_now", "Dividend", "aa raha hai"),
    ("goal_progress", "Goal", "poora hua"),
    ("years_to_goal_25k", "Lagenge", "is raftaar pe"),
)


def _tiles(reports: dict, answers: dict, inr) -> list:
    """The four glance numbers.

    Every value is READ from the exact canonical field its answer uses (Rule #67) — this
    layer must never arrive at a different figure than the sentence right below it. That
    is why years comes from `years_ledger.baseline` and not from `years_to_goal.p50`:
    the latter is a DIFFERENT goal (Rs 50k/mo) and would show a different number from the answer.
    """
    income = reports.get("income") or {}
    roadmap = reports.get("dividend_roadmap") or {}
    state = roadmap.get("current_state") or {}
    ledger = ((reports.get("goal_timeline") or {}).get("years_ledger") or {})
    baseline = ledger.get("baseline") or {}

    sip = _f((income.get("sip") or {}).get("amount"))
    monthly_div = _f(state.get("monthly_dividend"))
    progress = _f(roadmap.get("progress_pct"))
    years = _f(baseline.get("years_det"))

    by_id = {
        "monthly_sip": (inr(sip), "/mahina"),
        "dividend_now": (inr(monthly_div), "/mahina"),
        "goal_progress": ("pata nahi" if progress is None else f"{progress:.2f}%",
                          "Rs 25,000/mo ka"),
        "years_to_goal_25k": ("pata nahi" if years is None else f"{years:.0f} saal", ""),
    }

    out = []
    for aid, label, sub in _TILE_SPECS:
        val, unit = by_id[aid]
        out.append({
            "id": aid,
            "label": label,
            "value": val,
            "unit": unit,
            "sub": sub,
            "status": _status_of(answers, aid),
            "age": _age_label(_fr_of(answers, aid)),
        })
    return out


# ---------------------------------------------------------------------------- holdings

def _group(verdict: str, items: list) -> dict:
    """One verdict group. If every row gives the SAME reason, say it once.

    Five rows that all end with the same sentence are one fact printed five times; the
    repetition hides the two rows whose reason is actually different.
    """
    whys = {r["why"] for r in items if r["why"]}
    shared = whys.pop() if len(whys) == 1 and len(items) > 1 else None
    if shared:
        items = [dict(r, why="") for r in items]
    return {
        "verdict": shown(verdict),
        "n": len(items),
        "note": shared or _VERDICT_NOTE.get(verdict, ""),
        "items": items,
    }


def _holdings(reports: dict, answers: dict, inr) -> dict:
    """Real per-symbol rows, grouped by verdict — the thing a 'Holdings' tab must show.

    Quantity comes from holdings.json (the broker-authority store, Rule #66); price and
    verdict come from position_engine. A symbol the position engine does not cover still
    appears, with its verdict left unknown — dropping it would silently shrink the
    portfolio on screen.
    """
    lots = (reports.get("holdings") or {}).get("lots") or []
    qty_by_symbol = {}
    for lot in lots:
        sym = lot.get("symbol")
        q = _f(lot.get("qty"))
        if sym and q is not None:
            qty_by_symbol[sym] = qty_by_symbol.get(sym, 0.0) + q

    pos_by_symbol = {}
    for p in (reports.get("position_engine") or {}).get("positions") or []:
        if p.get("symbol"):
            pos_by_symbol[p["symbol"]] = p

    rows = []
    for sym in sorted(set(qty_by_symbol) | set(pos_by_symbol)):
        pos = pos_by_symbol.get(sym) or {}
        ev = pos.get("evidence") or {}
        qty = qty_by_symbol.get(sym)
        cmp_ = _f(ev.get("cmp"))
        value = None if (qty is None or cmp_ is None) else qty * cmp_
        reasons = [r for r in (pos.get("reasons") or []) if isinstance(r, str)]
        rows.append({
            "symbol": sym,
            "verdict": pos.get("verdict") or "UNKNOWN",
            "qty": "pata nahi" if qty is None else f"{qty:g}",
            "cmp": inr(cmp_, 2),
            "value": inr(value),
            "value_num": value or 0.0,          # sort key only — never rendered
            "weight": ("pata nahi" if _f(ev.get("weight_pct")) is None
                       else f"{_f(ev.get('weight_pct')):.1f}%"),
            "why": reasons[0] if reasons else "",
        })

    rows.sort(key=lambda r: -r["value_num"])

    groups = []
    for verdict in _VERDICT_ORDER:
        items = [dict(r, verdict=shown(verdict)) for r in rows if r["verdict"] == verdict]
        if items:
            groups.append(_group(verdict, items))
    other = [r for r in rows if r["verdict"] not in _VERDICT_ORDER]
    if other:
        groups.append({"verdict": "BAAKI", "n": len(other),
                       "note": "Position engine ne inhe cover nahi kiya.", "items": other})

    return {
        "groups": groups,
        "n": len(rows),
        "status": _status_of(answers, "sell_what"),
        "age": _age_label(_fr_of(answers, "sell_what")),
        # Rule #57 in one line, shown once at the top of the screen instead of on every row.
        "disclaimer": "Ye fixed rules ka nateeja hai, salah nahi. System koi order nahi lagata.",
    }


# ---------------------------------------------------------------------------- dividend

def _dividend(reports: dict, answers: dict, inr) -> dict:
    cal = reports.get("dividend_salary_calendar") or {}
    months = cal.get("months") or []
    amounts = [_f(m.get("amount")) or 0.0 for m in months]
    peak = max(amounts) if amounts else 0.0

    rows = []
    for m in months:
        amt = _f(m.get("amount")) or 0.0
        who = [c.get("symbol") for c in (m.get("contributors") or []) if c.get("symbol")]
        rows.append({
            "month": m.get("month") or "?",
            "value": inr(amt),
            "bar": 0.0 if peak <= 0 else max(0.0, min(1.0, amt / peak)),
            "is_zero": bool(m.get("is_zero")),
            "is_light": bool(m.get("is_light")),
            "who": ", ".join(who[:4]) if who else "koi nahi",
        })

    return {
        "months": rows,
        "annual": inr(_f(cal.get("annual_expected"))),
        "avg": inr(_f(cal.get("avg_month"))),
        "status": _status_of(answers, "next_dividend"),
        "age": _age_label(_fr_of(answers, "next_dividend")),
        "gaps": [g for g in (cal.get("data_gaps") or []) if isinstance(g, str)],
    }


# ------------------------------------------------------------------------------ health

def _health(reports: dict, answers: dict) -> dict:
    h = reports.get("system_health") or {}
    arts = h.get("artifacts") or {}
    score = _f(h.get("health_score"))
    fresh, total = arts.get("fresh"), arts.get("total")

    checks = []
    if isinstance(fresh, int) and isinstance(total, int):
        checks.append({"label": "Data fresh hai",
                       "value": f"{fresh}/{total}",
                       "status": "OK" if fresh >= total else "STALE",
                       "why": ""})

    # These are LISTS of artifact names, not counts — name what is wrong, because "3"
    # gives nothing to act on.
    for key, label in (("stale", "Purane"), ("failed", "Fail"), ("missing", "Gayab")):
        v = arts.get(key)
        if isinstance(v, list):
            checks.append({"label": label, "value": str(len(v)),
                           "status": "OK" if not v else "STALE",
                           "why": ", ".join(str(x) for x in v[:3])})

    # Rule #57 lives here. A CLOSED gate is the correct, healthy state — never amber it.
    gate_met = ((reports.get("forward_test_verdict") or {}).get("verdict") or {}).get("gate_met")
    checks.append({
        "label": "Paper test",
        "value": "chal raha hai" if gate_met is False else ("poora" if gate_met else "pata nahi"),
        "status": "OK",
        "why": "Sirf paper pe. Koi trading rule sahi saabit nahi hua.",
    })

    return {
        "score": "pata nahi" if score is None else f"{score:.0f}/100",
        "verdict": h.get("verdict") or "pata nahi",
        "checks": checks,
        "statement": h.get("honest_statement") or "",
        "age": _age_label(_fr_of(answers, "data_fresh")),
    }


# --------------------------------------------------------------------------- attention

def _attention(answers_list: list) -> list:
    """The short 'dekhne layak' list — only rows that are genuinely off.

    STALE answers, plus the three standing findings that are facts about the portfolio
    rather than freshness problems (concentration, fee leak, fund behaving oddly).
    """
    out = []
    for a in answers_list:
        if a.get("status") == "STALE":
            out.append({"title": a.get("q_hi") or a.get("id"),
                        "detail": f"Number sahi hai, par {_age_label(a.get('freshness') or {})}.",
                        "status": "STALE"})
    flagged = {"overlap", "mf_leak", "mf_rot"}
    for a in answers_list:
        if a.get("id") in flagged and a.get("status") != "STALE":
            out.append({"title": a.get("q_hi") or a.get("id"),
                        "detail": a.get("short") or "",
                        "status": "FLAG"})
    return out


# ------------------------------------------------------------------------------- build

def build_view(reports: dict, answers_list: list, inr) -> dict:
    """Assemble the render-layer. `inr` is injected so there is exactly ONE money
    formatter in the process — importing it here would make a second one possible."""
    reports = reports or {}
    answers = {a.get("id"): a for a in (answers_list or []) if isinstance(a, dict)}
    networth = reports.get("networth") or {}
    return {
        "hero": _hero(networth, answers, inr),
        "splits": _splits(networth, inr),
        "tiles": _tiles(reports, answers, inr),
        "holdings": _holdings(reports, answers, inr),
        "dividend": _dividend(reports, answers, inr),
        "health": _health(reports, answers),
        "attention": _attention(answers_list or []),
        "note": ("Render-layer. Har string yahin Python mein bani hai; phone sirf rakhta "
                 "hai, kabhi ginta nahi. `bar` sirf width hai (0..1), paisa nahi."),
    }
