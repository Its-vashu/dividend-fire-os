"""
EDGE-TEST HARNESS (P0.2) — the ONE standardized machine every future hypothesis runs through.

Non-negotiables baked in (so no future test can skip them):
  * WALK-FORWARD: every test is split chronologically into train / validate / untouched-HOLDOUT.
    The holdout is the honest OOS and is where the pre-registered decision is made.
  * TWO CONTROLS, ALWAYS: (1) buy-hold TRI over the same window, (2) a random-entry / random-timing
    control matched to the strategy's trade count (trade mode) or in-market fraction (timing mode).
    An "edge" that does not beat BOTH controls is not an edge.
  * PRE-REGISTERED THRESHOLDS: the decision criteria are passed in BEFORE the run, hashed, and
    timestamped (prereg_locked_at) before any number is computed (computed_at is stamped after).
    verify_prereg() re-hashes the stored block — a post-hoc edit to the criteria breaks the hash
    and is flagged invalid. run_test refuses to run without a pre-registration.
  * FDR / MULTIPLE TESTING: every artifact carries the family size + a Benjamini-Hochberg note, so
    a "significant" result found after many tries is read with the right skepticism.
  * SURVIVORSHIP: if the DB lacks point-in-time constituents (it does — a recorded gap), the test
    runs in explicit BOUNDS mode and labels the as-run number as the OPTIMISTIC (survivor-biased)
    bound. Never silently ignored.

Rule #65 (no direction prediction as truth) / #57 (research-only, nothing deploys) / #66 (honest
about data gaps). Pure/deterministic given a fixed seed + panel; reads price panels from research.db
OR from an injected panel (so tests are network-free). numpy for the math.
"""
from __future__ import annotations

import os
import sys
import json
import math
import random
import hashlib
from datetime import datetime, timezone

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.paths import output_path, write_json
from shared import research_db as rdb

DEFAULT_COST = 0.66
DEFAULT_SPLITS = (0.5, 0.25, 0.25)   # train / validate / holdout (chronological)


# ============================================================ small stats (pure)
def wilson_ci(wins: int, n: int, z: float = 1.96):
    if n == 0:
        return [None, None]
    p = wins / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [round((c - m) / d * 100, 1), round((c + m) / d * 100, 1)]


def prop_z(w1, n1, w2, n2):
    """Two-proportion z-test (win-rate of cond1 vs cond2). Returns (z, two-sided p)."""
    if n1 == 0 or n2 == 0:
        return (None, None)
    p1, p2 = w1 / n1, w2 / n2
    p = (w1 + w2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return (0.0, 1.0)
    z = (p1 - p2) / se
    pval = 2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2))))
    return (round(z, 2), round(pval, 4))


def bh_note(family_size: int, alpha: float = 0.05) -> dict:
    """Benjamini-Hochberg multiple-testing note (does not decide — informs)."""
    return {"family_size": family_size, "alpha": alpha,
            "procedure": "Benjamini-Hochberg",
            "note": (f"With {family_size} test(s) in the family, control FDR: sort p-values ascending, "
                     f"reject H_(i) iff p_(i) <= (i/{family_size})*{alpha}. A single low p-value found "
                     "after many tries is NOT significant on its own.")}


# ============================================================ backtests (pure, on arrays)
def _ma(c, i, n):
    lo = max(0, i - n)
    return float(np.mean(c[lo:i])) if i > lo else float(c[i])


def dip_entry(c, hi, t, dip_frac=0.95, ma_n=200):
    """The reference dip rule: price <= dip_frac x 20-session high AND above the 200-session MA."""
    if t < 1:
        return False
    high20 = np.max(hi[max(0, t - 20):t])
    return bool(c[t] <= dip_frac * high20 and c[t] > _ma(c, t, ma_n))


def _apply_tax(net_pct, hold_days, tax):
    """Apply capital-gains tax on a POSITIVE per-trade net (losses untaxed). tax=None -> unchanged."""
    if not tax or net_pct <= 0:
        return net_pct
    rate = tax.get("stcg_pct", 0) if hold_days < tax.get("ltcg_days", 365) else tax.get("ltcg_pct", 0)
    return net_pct * (1 - rate / 100.0)


def _run_trades(arrays, entry_fn, target_pct, max_hold, cost, tax, lo_frac, hi_frac,
                random_counts=None, seed=0, picks_by_sym=None):
    """Core non-overlapping trade backtest over [lo_frac,hi_frac) of each symbol's series.
    entry_fn(c,hi,t)->bool. If random_counts is given, ignore entry_fn and place that many RANDOM
    entries per symbol (matched-count control). If picks_by_sym is given (EVENT-driven tests), enter
    at those EXACT per-symbol indices (in-range) — the same explicit-index plumbing the random
    control uses, so an event backtest still runs THROUGH the harness (no bespoke loop). Returns
    aggregate metrics + per-trade nets."""
    rng = random.Random(seed)
    wins = total = 0
    days, rets = [], []
    for sym, d in arrays.items():
        c, hi = d["c"], d["hi"]
        n = len(c)
        start = max(200, int(n * lo_frac))
        end = int(n * hi_frac)
        if end - start < 5:
            continue
        if random_counts is not None:
            # matched random-entry control: k random non-overlapping entries in [start,end-2]
            k = random_counts.get(sym, 0)
            cand = list(range(start, max(start + 1, end - 1)))
            rng.shuffle(cand)
            picks = sorted(cand[:k])
        elif picks_by_sym is not None:
            # explicit EVENT entries: exact indices for this symbol that fall in [start,end-1)
            picks = sorted(p for p in picks_by_sym.get(sym, []) if start <= p < end - 1)
        else:
            picks = None
        t = start
        placed = 0
        pick_i = 0
        while t < end - 1:
            if picks is not None:
                if pick_i >= len(picks):
                    break
                t = picks[pick_i]; pick_i += 1
                enter = True
            else:
                enter = entry_fn(c, hi, t)
            if not enter:
                t += 1
                continue
            entry = c[t]
            tgt = entry * (1 + target_pct / 100.0)
            exit_t = min(t + max_hold, n - 1)
            won = False
            for j in range(t + 1, exit_t + 1):
                if hi[j] >= tgt:
                    net = _apply_tax(target_pct - cost, j - t, tax)
                    rets.append(net); days.append(j - t)
                    won = True
                    t = j + 1
                    break
            if not won:
                hold = exit_t - t
                net = _apply_tax((c[exit_t] / entry - 1) * 100 - cost, hold, tax)
                rets.append(net); days.append(hold)
                t = exit_t + 1
            total += 1
            placed += 1
            if won:
                wins += 1
    if total == 0:
        return {"n": 0, "wins": 0, "win_rate_pct": None, "net_pct_per_trade": None,
                "avg_hold_sessions": None, "wilson95": [None, None], "per_symbol_counts": {}}
    arr = np.array(rets)
    return {"n": total, "wins": wins, "win_rate_pct": round(wins / total * 100, 1),
            "net_pct_per_trade": round(float(arr.mean()), 3),
            "avg_hold_sessions": round(float(np.mean(days)), 1) if days else None,
            "wilson95": wilson_ci(wins, total)}


def _strategy_counts(arrays, entry_fn, target_pct, max_hold, cost, tax, lo_frac, hi_frac):
    """Per-symbol trade counts of the STRATEGY (so the random control can match them exactly)."""
    counts = {}
    for sym, d in arrays.items():
        c, hi = d["c"], d["hi"]
        n = len(c)
        start = max(200, int(n * lo_frac)); end = int(n * hi_frac)
        k = 0
        t = start
        while t < end - 1:
            if entry_fn(c, hi, t):
                entry = c[t]; tgt = entry * (1 + target_pct / 100.0)
                exit_t = min(t + max_hold, n - 1)
                jhit = None
                for j in range(t + 1, exit_t + 1):
                    if hi[j] >= tgt:
                        jhit = j; break
                k += 1
                t = (jhit + 1) if jhit is not None else (exit_t + 1)
            else:
                t += 1
        counts[sym] = k
    return counts


def _explicit_counts(arrays, picks_by_sym, lo_frac, hi_frac):
    """Per-symbol count of EVENT entries that fall in a split's [start,end-1) — so the random
    control can be matched exactly to the event count (each explicit pick == one placed trade)."""
    counts = {}
    for sym, d in arrays.items():
        n = len(d["c"]); start = max(200, int(n * lo_frac)); end = int(n * hi_frac)
        counts[sym] = len([p for p in picks_by_sym.get(sym, []) if start <= p < end - 1])
    return counts


def _place_one(c, hi, entry_i, target_pct, max_hold, cost, tax, n):
    """One trade opened at entry_i: (net_pct, hold_sessions, won)."""
    entry = c[entry_i]; tgt = entry * (1 + target_pct / 100.0)
    exit_t = min(entry_i + max_hold, n - 1)
    for j in range(entry_i + 1, exit_t + 1):
        if hi[j] >= tgt:
            return (_apply_tax(target_pct - cost, j - entry_i, tax), j - entry_i, True)
    hold = exit_t - entry_i
    return (_apply_tax((c[exit_t] / entry - 1) * 100 - cost, hold, tax), hold, False)


def _agg(total, wins, rets, days):
    if total == 0:
        return {"n": 0, "wins": 0, "win_rate_pct": None, "net_pct_per_trade": None,
                "avg_hold_sessions": None, "wilson95": [None, None]}
    arr = np.array(rets)
    return {"n": total, "wins": wins, "win_rate_pct": round(wins / total * 100, 1),
            "net_pct_per_trade": round(float(arr.mean()), 3),
            "avg_hold_sessions": round(float(np.mean(days)), 1) if days else None,
            "wilson95": wilson_ci(wins, total)}


def _feasible(sym_picks, start, end, n, max_hold):
    """Entries in [start,end) whose FULL holding completes within the series (p+max_hold<=n-1).
    This is the random-control feasibility contract (0.5b): signal + random share this window."""
    return sorted(p for p in sym_picks if start <= p < end and p + max_hold <= n - 1)


def _event_trades(arrays, picks_by_sym, target, max_hold, cost, tax, lo, hi):
    """Place EVERY feasible event entry (no truncation). Returns (metrics, feasible_counts_by_sym)."""
    wins = total = 0; rets = []; days = []; counts = {}
    for sym, d in arrays.items():
        c, hp = d["c"], d["hi"]; n = len(c)
        start = max(200, int(n * lo)); end = int(n * hi)
        feas = _feasible(picks_by_sym.get(sym, []), start, end, n, max_hold)
        counts[sym] = len(feas)
        for p in feas:
            net, hold, won = _place_one(c, hp, p, target, max_hold, cost, tax, n)
            rets.append(net); days.append(hold); total += 1; wins += int(won)
    return _agg(total, wins, rets, days), counts


def _random_matched(arrays, counts, target, max_hold, cost, tax, lo, hi, seed):
    """Random entries sampled ONLY from feasible windows, EXACTLY counts[sym] per symbol (0.5b)."""
    rng = random.Random(seed)
    wins = total = 0; rets = []; days = []; placed = {}
    for sym, d in arrays.items():
        c, hp = d["c"], d["hi"]; n = len(c)
        start = max(200, int(n * lo)); end = int(n * hi)
        hi_feas = min(end, n - max_hold)                  # feasible upper bound (full holding fits)
        cand = list(range(start, max(start + 1, hi_feas)))
        k = min(counts.get(sym, 0), len(cand))
        placed[sym] = k
        rng.shuffle(cand)
        for p in cand[:k]:
            net, hold, won = _place_one(c, hp, p, target, max_hold, cost, tax, n)
            rets.append(net); days.append(hold); total += 1; wins += int(won)
    m = _agg(total, wins, rets, days)
    m["placed_by_sym_total"] = sum(placed.values())
    return m


def slot_portfolio_stats(entries_by_sym, panel, holding, cost, tax, n_slots=20, liquid_annual=6.0):
    """0.5a — FINITE, meaningful portfolio drawdown via a fixed-fraction SLOT simulation. N_slots
    concurrent positions, each sized 1/N_slots of current equity at entry, idle cash at the liquid
    rate, marked-to-market daily on a global date axis. Replaces sequential full-capital compounding
    (which produced the -100% artifact). panel[sym]={'close':[...],'dates':[...]}. Returns
    {cagr_pct, maxdd_pct, n_trades, n_taken, n_slots, peak_concurrent}. PURE."""
    # build trades (entry_date, exit_date, sym, entry_px) + per-sym date->close
    trades = []
    close_by = {}
    for sym, d in entries_by_sym.items():
        p = panel.get(sym)
        if not p:
            continue
        c = p["close"]; dts = p["dates"]; n = len(c)
        close_by[sym] = dict(zip(dts, c))
        for i in d:
            j = min(i + holding, n - 1)
            if j <= i or c[i] <= 0:
                continue
            trades.append((dts[i], dts[j], sym, float(c[i])))
    if len(trades) < 5:
        return {"cagr_pct": None, "maxdd_pct": None, "n_trades": len(trades), "n_taken": 0,
                "n_slots": n_slots, "peak_concurrent": 0}
    trades.sort(key=lambda t: t[0])
    # global daily axis (union of all involved dates) within the active span
    all_dates = sorted({dt for _, _, sym, _ in trades for dt in panel[sym]["dates"]
                        if trades[0][0] <= dt <= trades[-1][1]})
    entries_on = {}
    for tr in trades:
        entries_on.setdefault(tr[0], []).append(tr)
    liq_daily = (1 + liquid_annual / 100.0) ** (1 / 252.0) - 1
    cash = 1.0
    open_pos = []            # dicts: sym, entry_px, invested, exit_date
    last_close = {}          # sym -> last seen close (forward fill)
    eq = []; taken = 0; peak_conc = 0
    for day in all_dates:
        # update last known close for MTM
        for sym in close_by:
            if day in close_by[sym]:
                last_close[sym] = close_by[sym][day]
        # 1) exits
        still = []
        for pos in open_pos:
            if pos["exit_date"] == day:
                px = close_by[pos["sym"]].get(day, last_close.get(pos["sym"], pos["entry_px"]))
                gross = px / pos["entry_px"] - 1.0
                net = gross * 100 - cost
                if tax and net > 0:
                    net *= (1 - tax["stcg_pct"] / 100.0)
                cash += pos["invested"] * (1 + net / 100.0)
                pos["closed"] = True
            else:
                still.append(pos)
        open_pos = still
        # 2) entries (slot-capped, 1/N_slots of current equity)
        cur_mtm = cash + sum(pp["invested"] * (last_close.get(pp["sym"], pp["entry_px"]) / pp["entry_px"])
                             for pp in open_pos)
        for tr in entries_on.get(day, []):
            if len(open_pos) >= n_slots:
                break
            invest = min(cash, cur_mtm / n_slots)
            if invest <= 1e-9:
                continue
            cash -= invest
            open_pos.append({"sym": tr[2], "entry_px": tr[3], "invested": invest, "exit_date": tr[1]})
            taken += 1
        peak_conc = max(peak_conc, len(open_pos))
        # 3) idle cash grows at liquid rate
        cash *= (1 + liq_daily)
        # 4) mark equity
        equity = cash + sum(pp["invested"] * (last_close.get(pp["sym"], pp["entry_px"]) / pp["entry_px"])
                            for pp in open_pos)
        eq.append(equity)
    eq = np.array(eq)
    peak = np.maximum.accumulate(eq)
    maxdd = float(((eq - peak) / peak).min() * 100)
    yrs = max((_dparse(all_dates[-1]) - _dparse(all_dates[0])).days / 365.0, 0.5)
    cagr = (float(eq[-1]) ** (1 / yrs) - 1) * 100
    return {"cagr_pct": round(cagr, 2), "maxdd_pct": round(maxdd, 2), "n_trades": len(trades),
            "n_taken": taken, "n_slots": n_slots, "peak_concurrent": peak_conc,
            "span_years": round(yrs, 1)}


def _dparse(s):
    from datetime import date
    return date.fromisoformat(s)


def _buy_hold(arrays, lo_frac, hi_frac):
    """Equal-weight buy-and-hold of the universe over [lo,hi) — the buy-hold (TRI-proxy) control."""
    rets, cagrs = [], []
    for sym, d in arrays.items():
        c = d["c"]; n = len(c)
        s = max(200, int(n * lo_frac)); e = int(n * hi_frac) - 1
        if e - s < 20 or c[s] <= 0:
            continue
        tot = (c[e] / c[s] - 1) * 100
        yrs = max((e - s) / 252.0, 1e-6)
        rets.append(tot); cagrs.append(((c[e] / c[s]) ** (1 / yrs) - 1) * 100)
    if not rets:
        return {"n": 0, "total_return_pct": None, "cagr_pct": None}
    return {"n": len(rets), "total_return_pct": round(float(np.mean(rets)), 2),
            "cagr_pct": round(float(np.mean(cagrs)), 2)}


# ------------------------------------------------ timing mode (index in/out vs buy-hold)
def _cagr(equity, periods_per_year, n_periods):
    if len(equity) < 2 or equity[0] <= 0 or n_periods <= 0:
        return None
    yrs = n_periods / periods_per_year
    return round((float(equity[-1] / equity[0]) ** (1 / yrs) - 1) * 100, 1)


def _timing(levels, signal_fn, ppy=12):
    """levels: index series (e.g. monthly). signal_fn(levels,i)->bool in-market for period i+1.
    Returns strategy (in/out), buy-hold, and hit-rate + in-market fraction."""
    lv = np.asarray(levels, float)
    n = len(lv)
    eq_s, eq_b = [1.0], [1.0]
    in_mkt = 0; hits = 0; decisions = 0
    for i in range(1, n):
        r = lv[i] / lv[i - 1] - 1
        want = signal_fn(lv, i - 1)   # decide using info up to i-1 (no look-ahead)
        eq_b.append(eq_b[-1] * (1 + r))
        eq_s.append(eq_s[-1] * (1 + r) if want else eq_s[-1])
        if want:
            in_mkt += 1
        decisions += 1
        if (want and r > 0) or ((not want) and r <= 0):
            hits += 1
    return {"strat_cagr": _cagr(eq_s, ppy, n - 1), "bh_cagr": _cagr(eq_b, ppy, n - 1),
            "hit_rate_pct": round(hits / decisions * 100, 1) if decisions else None,
            "pct_in_market": round(in_mkt / decisions * 100, 1) if decisions else None,
            "n_periods": n - 1}


def _random_timing(levels, in_market_frac, ppy=12, seed=0):
    lv = np.asarray(levels, float)
    n = len(lv); rng = random.Random(seed)
    eq = [1.0]; in_mkt = 0
    for i in range(1, n):
        r = lv[i] / lv[i - 1] - 1
        want = rng.random() < in_market_frac
        eq.append(eq[-1] * (1 + r) if want else eq[-1])
        if want:
            in_mkt += 1
    return {"strat_cagr": _cagr(eq, ppy, n - 1), "pct_in_market": round(in_mkt / (n - 1) * 100, 1)}


def mom12_signal(levels, i):
    """Parameter-free 12-month trend: in-market if level[i] > level[i-12] (else cash)."""
    if i < 12:
        return True
    return bool(levels[i] > levels[i - 12])


# ============================================================ pre-registration
def _split_seed(base: int, split: str) -> int:
    """Deterministic per-split seed (builtin hash() is PYTHONHASHSEED-randomized -> not reproducible)."""
    h = int(hashlib.sha1(split.encode("utf-8")).hexdigest()[:6], 16) % 1000
    return base + h


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, default=str)


def prereg_hash(prereg: dict) -> str:
    return hashlib.sha1(_canon(prereg).encode("utf-8")).hexdigest()[:16]


def verify_prereg(artifact: dict) -> bool:
    """True iff the artifact's stored prereg still hashes to its stored prereg_hash (post-hoc edits break it)."""
    pr = artifact.get("prereg")
    return bool(pr) and prereg_hash(pr) == artifact.get("prereg_hash")


def _resolve(flat: dict, token):
    """Resolve a criterion operand: a metric-path string in `flat`, else a literal float."""
    if isinstance(token, (int, float)):
        return float(token)
    if isinstance(token, str) and token in flat:
        return flat[token]
    try:
        return float(token)
    except (TypeError, ValueError):
        return None


def _evaluate_criteria(prereg: dict, flat: dict) -> dict:
    """Evaluate the pre-registered criteria against the computed metrics (mechanical, no wiggle)."""
    ops = {">": lambda a, b: a > b, "<": lambda a, b: a < b,
           ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b,
           "approx": lambda a, b: abs(a - b) <= 0.0}
    results = []
    all_pass = True
    for cr in prereg.get("criteria", []):
        lv = _resolve(flat, cr.get("left"))
        rv = _resolve(flat, cr.get("right"))
        tol = cr.get("tol", 0.0)
        op = cr.get("op")
        if lv is None or rv is None:
            ok = False
        elif op == "approx":
            ok = abs(lv - rv) <= tol
        else:
            ok = ops.get(op, lambda a, b: False)(lv, rv)
        all_pass = all_pass and ok
        results.append({"desc": cr.get("desc"), "left": cr.get("left"), "op": op,
                        "right": cr.get("right"), "left_val": lv, "right_val": rv,
                        "tol": tol, "pass": bool(ok)})
    return {"criteria": results, "all_pass": bool(all_pass and results)}


# ============================================================ define + run
def define_test(name, universe, entry_rule=None, exit_rule=None, holding=180,
                costs=DEFAULT_COST, tax=None, mode="trade", signal=None,
                entry_rule_name=None) -> dict:
    """Declare a test. exit_rule (trade) = {"target_pct":3.0}. `universe` = list of symbols (trade)
    or an index_name (timing). Returns a spec dict consumed by run_test."""
    return {"name": name, "mode": mode, "universe": universe,
            "entry_rule": entry_rule, "entry_rule_name": entry_rule_name or getattr(entry_rule, "__name__", "custom"),
            "exit_rule": exit_rule or {"target_pct": 3.0}, "holding": holding,
            "costs": costs, "tax": tax, "signal": signal,
            "signal_name": getattr(signal, "__name__", None) if signal else None}


def _flatten(walk: dict, extra: dict) -> dict:
    flat = {}
    for split, conds in walk.items():
        for cond, metrics in conds.items():
            if isinstance(metrics, dict):
                for m, v in metrics.items():
                    if isinstance(v, (int, float)):
                        flat[f"{split}.{cond}.{m}"] = float(v)
    for k, v in extra.items():
        if isinstance(v, (int, float)):
            flat[k] = float(v)
    return flat


def run_test(spec: dict, prereg: dict, con=None, panel=None, index_levels=None,
             splits=DEFAULT_SPLITS, seed=42, family_size=1, write=True, event_entries=None) -> dict:
    """Execute a defined test with its PRE-REGISTERED criteria. Panels come from research.db (con)
    or an injected `panel`/`index_levels` (tests). Writes one artifact per test.

    event_entries (trade mode): {sym: [entry_idx,...]} for EVENT-driven signals (e.g. insider
    clusters). When given, the strategy enters at those exact indices and the random control is
    matched to the per-split event count — still fully through the harness's controls."""
    if not prereg or not prereg.get("stated_before_run") or not prereg.get("criteria"):
        raise ValueError("run_test requires a pre-registration with stated_before_run=True and non-empty criteria")
    ph = prereg_hash(prereg)
    locked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # BEFORE compute

    own_con = False
    if con is None and panel is None and index_levels is None:
        con = rdb.connect(); own_con = True

    mode = spec["mode"]
    walk = {}
    extra = {}
    surv = {}

    if mode == "trade":
        # build arrays {sym: {c,hi}} from injected panel or DB
        if panel is not None:
            arrays = {s: {"c": np.asarray(d["close"], float), "hi": np.asarray(d["high"], float)}
                      for s, d in panel.items()}
        else:
            raw = rdb.get_price_panel(con, symbols=spec["universe"])
            arrays = {s: {"c": np.asarray(d["close"], float), "hi": np.asarray(d["high"], float)}
                      for s, d in raw.items() if len(d["close"]) >= 250}
        entry_fn = spec["entry_rule"]
        target = spec["exit_rule"].get("target_pct", 3.0)
        mh, cost, tax = spec["holding"], spec["costs"], spec["tax"]
        bounds = {"train": (0.0, splits[0]),
                  "validate": (splits[0], splits[0] + splits[1]),
                  "holdout": (splits[0] + splits[1], 1.0)}
        for split, (lo, hi) in bounds.items():
            if event_entries is not None:
                # 0.5b feasible-window contract: signal + random share the SAME feasible windows
                # (full holding completes) -> EXACT per-symbol count match.
                strat, feas_counts = _event_trades(arrays, event_entries, target, mh, cost, tax, lo, hi)
                rnd = _random_matched(arrays, feas_counts, target, mh, cost, tax, lo, hi,
                                      _split_seed(seed, split))
            else:
                strat = _run_trades(arrays, entry_fn, target, mh, cost, tax, lo, hi)
                counts = _strategy_counts(arrays, entry_fn, target, mh, cost, tax, lo, hi)
                rnd = _run_trades(arrays, entry_fn, target, mh, cost, tax, lo, hi,
                                  random_counts=counts, seed=_split_seed(seed, split))
            bh = _buy_hold(arrays, lo, hi)
            walk[split] = {"strategy": strat, "random": rnd, "buyhold": bh}
        h = walk["holdout"]
        if h["strategy"]["n"] and h["random"]["n"]:
            z, p = prop_z(h["random"]["wins"], h["random"]["n"], h["strategy"]["wins"], h["strategy"]["n"])
            extra["holdout.random_vs_strategy_winrate_z"] = z
            extra["holdout.random_vs_strategy_winrate_p"] = p
            # robust "does the strategy beat random?" deltas (>0 => random better => no strategy edge)
            extra["holdout.random_minus_strategy_win"] = round(
                h["random"]["win_rate_pct"] - h["strategy"]["win_rate_pct"], 2)
            if h["random"]["net_pct_per_trade"] is not None and h["strategy"]["net_pct_per_trade"] is not None:
                extra["holdout.random_minus_strategy_net"] = round(
                    h["random"]["net_pct_per_trade"] - h["strategy"]["net_pct_per_trade"], 3)
        universe_size = len(arrays)

    elif mode == "timing":
        if index_levels is not None:
            levels = list(index_levels)
        else:
            levels = rdb.get_index_series(con, spec["universe"])["level"]
        sig = spec["signal"] or mom12_signal
        n = len(levels)
        bounds = {"train": (0.0, splits[0]),
                  "validate": (splits[0], splits[0] + splits[1]),
                  "holdout": (splits[0] + splits[1], 1.0)}
        for split, (lo, hi) in bounds.items():
            seg = levels[int(n * lo):int(n * hi)]
            if len(seg) < 24:
                walk[split] = {"strategy": {}, "buyhold": {}, "random": {}}
                continue
            tm = _timing(seg, sig)
            frac = (tm["pct_in_market"] or 0) / 100.0
            rt = _random_timing(seg, frac, seed=_split_seed(seed, split))
            walk[split] = {
                "strategy": {"cagr_pct": tm["strat_cagr"], "hit_rate_pct": tm["hit_rate_pct"],
                             "pct_in_market": tm["pct_in_market"], "n_periods": tm["n_periods"]},
                "buyhold": {"cagr_pct": tm["bh_cagr"]},
                "random": {"cagr_pct": rt["strat_cagr"], "pct_in_market": rt["pct_in_market"]}}
        universe_size = 1

    else:
        raise ValueError(f"unknown mode {mode}")

    # ---- survivorship: bounds mode unless point-in-time constituents exist ----
    pit = rdb.has_pit_constituents(con) if con is not None else False
    surv = {"mode": "POINT_IN_TIME" if pit else "BOUNDS",
            "note": ("point-in-time constituents present — universe is as-of-date correct" if pit else
                     "NO point-in-time constituents (recorded data gap) — the as-run number is the "
                     "OPTIMISTIC bound (survivors only); the true edge is <= this. Worst-case bias is "
                     "un-quantified until membership history + delisted price series are ingested."),
            "bias_direction": ("none" if pit else "as-run OVERSTATES edge (survivorship)")}

    gaps = rdb.list_gaps(con) if con is not None else []
    flat = _flatten(walk, extra)
    evaluation = _evaluate_criteria(prereg, flat)
    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")   # AFTER compute

    try:
        from shared.canonical import meta_block
        meta = meta_block("research", "engines/research/edge_harness.py")
    except Exception:
        meta = {"artifact_type": "research", "generated_by": "engines/research/edge_harness.py"}

    artifact = {
        "_meta": meta,
        "test_name": spec["name"], "mode": mode,
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "prereg": prereg, "prereg_hash": ph,
        "prereg_locked_at": locked_at, "computed_at": computed_at,
        "config": {"universe_size": universe_size, "entry_rule": spec.get("entry_rule_name"),
                   "exit_rule": spec.get("exit_rule"), "holding": spec.get("holding"),
                   "costs_pct": spec.get("costs"), "tax": spec.get("tax"),
                   "signal": spec.get("signal_name"), "splits": list(splits), "seed": seed},
        "controls_note": "ALWAYS run: (1) buy-hold TRI-proxy, (2) random matched to strategy count/fraction.",
        "walk_forward": walk,
        "significance": {k: v for k, v in extra.items()},
        "multiple_testing": bh_note(family_size),
        "survivorship": surv,
        "data_gaps": gaps,
        "prereg_evaluation": evaluation,
        "verdict": _verdict(spec, walk, evaluation, surv, mode),
    }
    if write:
        fname = f"harness_{spec['name']}.json".replace(" ", "_").lower()
        write_json(output_path(fname, "research"), artifact)
    if own_con:
        con.close()
    return artifact


def _verdict(spec, walk, evaluation, surv, mode):
    h = walk.get("holdout", {})
    passed = evaluation["all_pass"]
    if mode == "trade":
        s, r = h.get("strategy", {}), h.get("random", {})
        core = (f"HOLDOUT: strategy win {s.get('win_rate_pct')}% (net {s.get('net_pct_per_trade')}) vs "
                f"random {r.get('win_rate_pct')}% (net {r.get('net_pct_per_trade')}).")
    else:
        s, b = h.get("strategy", {}), h.get("buyhold", {})
        core = (f"HOLDOUT: timing CAGR {s.get('cagr_pct')}% vs buy-hold {b.get('cagr_pct')}%.")
    return (f"{core} Pre-registered criteria {'ALL PASS' if passed else 'NOT all pass'}. "
            f"Survivorship: {surv['mode']} ({surv['bias_direction']}). "
            "Research-only (Rule #57); one test, read with the FDR note.")


if __name__ == "__main__":
    # smoke: define a dip test spec (no run without a DB/panel)
    spec = define_test("smoke_dip", universe=["X"], entry_rule=dip_entry,
                       exit_rule={"target_pct": 3.0}, holding=180)
    print("defined:", spec["name"], "mode", spec["mode"], "entry", spec["entry_rule_name"])
