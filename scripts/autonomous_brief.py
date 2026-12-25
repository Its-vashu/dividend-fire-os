"""
AUTONOMOUS DAILY BRIEF — CI-friendly Telegram summary (no app deps).

Runs inside GitHub Actions (free cloud cron) so the system is autonomous even
when the laptop is off. Reads engine output files and sends ONE Telegram message:
market context (regime + FII/DII), dip-hold screen (FALSIFIED: a matched random entry
beats it OOS, kept as a paper-tracked quality/value screen only, never "validated"),
hold-ledger scoreboard, and clearly-labeled INFO-ONLY extras. Pure stdlib + requests;
Telegram creds from env (repo secrets).

WORDING: the message states facts. It never tells the reader to buy, sell or exit a stock
and it prints no conviction percentage. Engine codes go through shared.plain_words.

DIP-HOLD FALSIFICATION (read this before touching any dip-hold section below):
dip_steelman.json (26-Jun) and dip_clusterrobust.json (26-Jun, stock-level,
clustering-robust) both found a matched RANDOM entry beats dip-hold entry
OOS - dip net 0.865%/trade vs random 1.905%/trade (z=-4.92, p=0.0, n=1382); random beat
dip in 45/47 stocks (p=0.0). outputs/reports/forward_test_verdict.json (27-Aug-2026, the
repo's own most recent canonical verdict) carries this forward: verdict.what_is_missing
reads "FALSIFIED - OOS-falsified: a matched RANDOM entry beats this edge", and its
Hinglish recommendation states outright "Dip-hold OOS-FALSIFIED hai: random entry usse
behtar karti hai." No section below may call this "validated", "the only proven edge",
or mark a pick with a bare unlabelled star - every dip-hold-adjacent line must say
FALSIFIED, because a real person reads this every day.

Paper-only (Rule #57): this REPORTS what the screens found. It never places orders.
Every input file is optional — missing/corrupt files degrade gracefully.
"""
import os
import sys
import json
from datetime import datetime, timezone, timedelta

try:
    import requests
except Exception:  # CI/local box without requests -> print-only mode, never crash
    requests = None

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Windows cp1252 consoles choke on emoji in the muted-print fallback path
# (UnicodeEncodeError would kill the whole brief) — degrade, never die.
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

TELEGRAM_LIMIT = 4096  # hard API cap; we trim bullets, never the footer

from shared.plain_words import shown, shown_counts

try:
    from shared.notify_gate import notifications_enabled, log_muted
except Exception:  # fail-safe = muted
    def notifications_enabled():
        return False

    def log_muted(channel, title, body):
        return None


# Hinglish one-liners per fii_dii_module.classify_flow_sentiment() labels
FLOW_SENTIMENT_HINGLISH = {
    "FII_SELLING_DII_ABSORBING": "FII ne becha, DII ne kharida",
    "DII_SELLING_FII_ABSORBING": "DII ne becha, FII ne kharida",
    "STRONG_BUYING": "FII aur DII dono ne kharida",
    "POSITIVE": "kul milakar kharidari zyada, FII thoda kam",
    "STRONG_SELLING": "FII aur DII dono ne becha",
    "NEGATIVE": "kul milakar bikri zyada",
    "NEUTRAL": "kharidari aur bikri lagbhag barabar",
}


def _load(rel):
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def send(msg: str) -> bool:
    # MASTER MUTE GATE (Rule #57): nothing goes to Telegram until validated + user flips on.
    if not notifications_enabled():
        log_muted("autonomous_brief", "Daily Brief", msg)
        print("Telegram MUTED (paper phase) — would have sent:\n", msg)
        return False
    if not TOKEN or not CHAT or requests is None:
        print("Telegram creds/requests missing — printing instead:\n", msg)
        return False
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    base = {"chat_id": CHAT, "disable_web_page_preview": True}
    # Try Markdown first; if Telegram rejects it (400 — unbalanced _ / * / [ in dynamic
    # text like 'dip_hold_oos.py' or 'WAIT_FOR_DIP'), RETRY AS PLAIN TEXT so the brief
    # ALWAYS delivers. A formatting glitch must never silently drop the daily phone ping.
    last = None
    for payload in ({**base, "text": msg, "parse_mode": "Markdown"},
                    {**base, "text": msg}):
        try:
            r = requests.post(url, json=payload, timeout=15)
            r.raise_for_status()
            if "parse_mode" not in payload:
                print("Telegram sent as plain text (Markdown was rejected).")
            return True
        except Exception as e:
            last = e
            continue
    print("Telegram send failed (Markdown + plain both):", last)
    return False


def _regime_lines(ist):
    """Market regime line from market_regime.json (cache/outputs/root), stale-flagged."""
    reg = (_load("outputs/cache/market_regime.json")
           or _load("outputs/market_regime.json")
           or _load("market_regime.json"))
    if not reg or not reg.get("regime"):
        return []
    age_note = ""
    try:
        detected = datetime.fromisoformat(str(reg.get("detected_at", ""))[:19])
        age_days = (ist.replace(tzinfo=None) - detected).days
        if age_days >= 3:
            age_note = f" (data {age_days}d purana)"
    except Exception:
        pass
    nifty = reg.get("nifty_price")
    pos = ""
    if nifty is not None and reg.get("ma_200"):
        pos = f", Nifty {nifty} {'>' if reg.get('above_200ma') else '<'} 200MA"
    line = f"• Regime: *{reg['regime']}*{pos}{age_note}"
    rec = (reg.get("strategy_adjustment") or {}).get("recommendation")
    if rec:
        line += f" — _{rec}_"
    return [line]


def _fii_dii_lines(ist):
    """Today's FII/DII flows with the direction-aware Hinglish sentiment label."""
    cache = _load("outputs/cache/fii_dii_cache.json")
    data = (cache or {}).get("data") or {}
    if data.get("fii_net") is None and data.get("dii_net") is None:
        return ["• FII/DII: data nahi mila aaj"]
    date = data.get("date", "?")
    stale = f" ({date} ka data)" if date != ist.strftime("%Y-%m-%d") else ""
    label = FLOW_SENTIMENT_HINGLISH.get(
        data.get("sentiment", ""), data.get("recommendation", "sentiment unknown"))
    return [f"• FII Rs {data.get('fii_net', '?')} Cr / DII Rs {data.get('dii_net', '?')} Cr{stale} — {label}"]


def _hold_ledger_lines():
    """Open + resolved scoreboard from hold_tracker_report.json (graceful if absent)."""
    ht = _load("outputs/reports/hold_tracker_report.json")
    if not ht or not ht.get("total_holds"):
        return []
    lines = ["*Hold ledger (paper, +3% over ~weeks):*"]
    resolved = (ht.get("hit_3pct") or 0) + (ht.get("timed_out") or 0)
    lines.append(
        f"• {ht.get('still_maturing', 0)} open (avg {ht.get('open_avg_progress_pct', 0)}% to +3%); "
        f"{ht.get('hit_3pct', 0)}/{resolved} resolved holds hit +3%"
        + (f", {ht['timed_out']} timed out" if ht.get("timed_out") else ""))
    # The resolved-only win% (win_rate_resolved_pct) is SURVIVORSHIP-BIASED toward 100% by
    # construction — a hold closes early precisely BECAUSE it won (+3%), while not-yet-winners
    # stay OPEN — so we NEVER headline it; we headline the honest all-in rate instead.
    # A "100% win" headline is badly misleading.
    hv = ht.get("honest_view") or {}
    hwr = hv.get("honest_win_rate_pct")
    if hwr is not None:
        den = hv.get("denominator")
        lines.append(
            f"• *Honest win rate: {hwr}%*"
            + (f" ({hv.get('resolved_wins')} wins / {den} holds matured ≥{hv.get('maturity_sessions', 14)} sessions)"
               if den else "")
            + " — the win rate of closed holds alone looks better than it is.")
    lines.append("_In the test ~19% of the +3% hits came on day 1 and ~85% within 14 sessions._")
    lines.append("")
    return lines


def _md_escape(text):
    """Escape Telegram-Markdown specials in RELAYED text (12 Jun 2026 fix).

    One stray '_' / '*' / '[' / '`' from an artifact string (an NSE subject line,
    a WELL_CALIBRATED verdict) makes the entity count odd and Telegram rejects
    the WHOLE brief with 400 can't-parse-entities — escaping the relay path makes
    that impossible.
    """
    return (str(text).replace("_", "\\_").replace("*", "\\*")
            .replace("[", "\\[").replace("`", "\\`"))


def _guard_ok(text):
    """Re-screen relayed artifact text through the honesty guard (cheap import).

    The engines guard at construction, but a hand-edited/corrupt artifact would
    otherwise flow straight to Telegram — drop such lines, never relay them.
    Fail-open=False: if the guard can't be imported we still relay (the
    producing engines already screened), but when it IS available it re-screens.
    """
    try:
        from shared.honesty_guard import find_direction_claims
        return not find_direction_claims(str(text))
    except Exception:
        return True


def _event_radar_lines(ist):
    """EVENT RADAR section: next session's KNOWN events + width-only bands.

    Pure JSON relay (Rule #65) — every relayed line was guard-checked at
    construction AND is re-screened + Markdown-escaped here. A STALE radar
    (for_trading_day already past) skips the whole section instead of relaying
    yesterday's 'KAL ...' messages as fresh. Footer italic lines don't start
    with '• ' so the 4096-trim loop drops bullets first.
    """
    radar = _load("outputs/reports/event_radar.json")
    if not radar:
        return []
    session = str(radar.get("for_trading_day") or "")[:10]
    today_iso = ist.strftime("%Y-%m-%d")
    if session and session < today_iso:
        return []  # stale radar — engine run failed; silence beats wrong "KAL"

    def _fresh_for_session(doc):
        """A bands/flags artifact is only trustworthy if its OWN for_trading_day
        matches the radar session (each engine runs under '|| true', so one can
        be fresh while another silently kept yesterday's file)."""
        if not isinstance(doc, dict):
            return {}
        d = str(doc.get("for_trading_day") or "")[:10]
        return doc if (not session or d == session) else {}

    bands = _fresh_for_session(_load("outputs/reports/probability_bands.json"))
    flags_doc = _fresh_for_session(_load("outputs/reports/big_move_flags.json"))
    calib = _load("outputs/reports/band_calibration_report.json")
    oos = _load("outputs/reports/band_walkforward_oos.json")

    stock_events = [e for e in (radar.get("stock_events") or []) if isinstance(e, dict)]
    market_events = [e for e in (radar.get("market_events") or []) if isinstance(e, dict)]
    flag_levels = {f.get("symbol"): f.get("level")
                   for f in (flags_doc.get("flags") or []) if isinstance(f, dict)}
    high_syms = [s for s, lvl in flag_levels.items() if lvl == "HIGH"]
    band_msgs = {s.get("symbol"): s.get("hinglish")
                 for s in (bands.get("stocks") or []) if isinstance(s, dict)}

    try:
        session_label = datetime.strptime(session, "%Y-%m-%d").strftime("%d-%b")
    except ValueError:
        session_label = session or "?"
    lines = [f"*EVENT RADAR — {session_label} session ke KNOWN events "
             "(direction UNKNOWN, Rule #65):*"]

    def _relay(text, prefix="• "):
        if text and _guard_ok(text):
            lines.append(prefix + _md_escape(text))

    if not stock_events and not market_events and not high_syms:
        lines.append(f"• Koi known event nahi (universe "
                     f"{radar.get('universe_size', '?')} stocks) — normal-day bands apply.")
    else:
        for e in stock_events[:4]:
            _relay(e.get("hinglish"))
        for e in market_events[:2]:
            _relay(e.get("hinglish"))
        # watch list = events-on-session UNION HIGH big-move flags, max 4
        watch = []
        for s in [e.get("symbol") for e in stock_events] + high_syms:
            if s and s not in watch:
                watch.append(s)
        if watch:
            lines.append("*Stocks to watch (band = width only, direction nahi):*")
            for s in watch[:4]:
                msg = band_msgs.get(s) or f"{s}: band data nahi (probability_bands.json)"
                lvl = flag_levels.get(s)
                if lvl in ("ELEVATED", "HIGH"):
                    msg = f"{msg} [flag {lvl}]"
                _relay(msg)

    # OOS footer reads the artifact's OWN verdict — a claim must die when the
    # artifact stops supporting it. 'OOS-validated' wording only
    # when verdict.bands_honest_68/95 True; lift suffix only when flag_informative.
    if oos and isinstance(oos.get("aggregate"), dict):
        b68 = oos["aggregate"].get("band68") or {}
        b95 = oos["aggregate"].get("band95") or {}
        verdict = oos.get("verdict") or {}
        honest = (verdict.get("bands_honest_68") is True
                  and verdict.get("bands_honest_95") is True)
        bm = oos.get("big_move_flag") or {}
        lift_txt = (f"; flag lift {bm.get('lift')}x same artifact"
                    if bm.get("lift") is not None and verdict.get("flag_informative") is True
                    else "")
        if honest:
            lines.append(f"_Bands OOS-validated (live formula replay): 68%-band held "
                         f"{b68.get('coverage_pct', '?')}% / 95%-band "
                         f"{b95.get('coverage_pct', '?')}% (n={b68.get('n', '?')} OOS days, "
                         f"band\\_walkforward\\_oos.json{lift_txt})_")
        else:
            lines.append(f"_Bands OOS coverage {b68.get('coverage_pct', '?')}% / "
                         f"{b95.get('coverage_pct', '?')}% — below stated probability, "
                         f"'% chance' claim disabled (Rule #65)_")
    else:
        lines.append("_Bands OOS validation pending — koi accuracy claim nahi (Rule #65)_")

    if calib and isinstance(calib.get("self_report"), dict):
        sr = calib["self_report"]
        unres = calib.get("n_unresolved") or 0
        unres_txt = f", {unres} unresolved" if unres else ""
        if sr.get("ready"):
            cov = ((calib.get("coverage") or {}).get("band68") or {}).get("coverage_pct")
            # verdict (e.g. WELL_CALIBRATED) carries an underscore -> escape it,
            # else its lone '_' unbalances Telegram italics and 400s the brief.
            verdict_txt = _md_escape(sr.get("verdict") or "")
            lines.append(f"_Live calibration ({sr.get('days_observed', '?')} days"
                         f"{unres_txt}): 68-band {cov}% — {verdict_txt}_")
        else:
            lines.append(f"_Calibration self-report: {sr.get('days_observed', 0)}/"
                         f"{sr.get('needed_days', 30)} days{unres_txt} — pending_")

    lines.append("")
    return lines


def _watchlist_lines(ist):
    """Watchlist names whose price has reached the price the user typed in.

    Reads watchlist.json + the live-price cache (refreshed in the cloud post-close).
    Only shows names at or below that price. Pure data relay, no direction claim.
    Dip-hold's own timing edge is FALSIFIED (see module docstring) — this is a
    quality-stock price alert, not an endorsed play.

    STALE GUARD (Rule #1): a hit only counts if the price is TODAY's.
    A stale cache (yfinance IP-block on the post-close refresh leaves days-old prices)
    could show a hit the stock has since recovered from. Per-symbol as_of comes from shared.live_prices.save_cache; a hit whose price
    is not from today's IST date is dropped, not shown. Mirrors the sibling relay guards.
    """
    wl = _load("watchlist.json")
    items = (wl or {}).get("items") if isinstance(wl, dict) else None
    if not items:
        return []
    pc = _load("outputs/cache/live_prices.json")
    prices = (pc or {}).get("prices", {}) if isinstance(pc, dict) else {}
    ages = (pc or {}).get("as_of", {}) if isinstance(pc, dict) else {}
    today = ist.strftime("%Y-%m-%d")
    hits, skipped_stale = [], 0
    for i in items:
        if not isinstance(i, dict):
            continue
        sym, tgt = i.get("symbol"), i.get("target_price")
        cmp = prices.get(sym)
        if sym and tgt and cmp is not None and cmp <= tgt:
            if str(ages.get(sym, ""))[:10] != today:      # price not from today -> can't confirm
                skipped_stale += 1
                continue
            hits.append((sym, cmp, tgt, i.get("note", "")))
    if not hits:
        if skipped_stale:
            return ["_Aapki price list: aaj ke prices nahi mile, isliye list nahi dikhayi. "
                    "Taaza price broker app mein dekh lo._", ""]
        return []
    hits.sort(key=lambda h: h[1] / h[2])  # deepest below target first
    out = ["*🎯 Aapki price list — price wahan pahunch gaya jo aapne likha tha:*"]
    for sym, cmp, tgt, note in hits[:6]:
        out.append(f"• {sym} @ Rs {cmp} (aapka price Rs {tgt}){' — ' + note if note else ''}")
    out.append("_Ye sirf price alert hai, salah nahi. Dip par kharidne ka idea test mein "
               "FALSIFIED nikla: random din ki entry us se behtar rahi (p=0.0)._")
    out.append("")
    return out


def _deep_value_lines(ist):
    """Deep-value screen for the phone: names from the 20-name list that match the filter.

    Pure relay of deep_value_alert.json as a value screen, NOT a prediction (Rule #65).
    ★ = above its 200-day average, nothing more: the dip idea is FALSIFIED (see module
    docstring). An alert file older than today is tagged with its age, so an old price is
    never passed off as a fresh one (Rule #1). Adds the fund and market notes.
    """
    dv = _load("outputs/signals/deep_value_alert.json")
    if not dv:
        return []
    buys = dv.get("buy_now") or []
    if not buys:
        return []
    # STALE GUARD: if the engine file is from a prior day, warn loudly (never pass off
    # yesterday's price as today's). Mirrors the EVENT RADAR staleness skip.
    gen = str(dv.get("generated") or "")[:10]
    stale = ""
    try:
        sd = (datetime.strptime(ist.strftime("%Y-%m-%d"), "%Y-%m-%d")
              - datetime.strptime(gen, "%Y-%m-%d")).days
        if sd >= 1:
            stale = f"  (⚠ {sd}d PURANA — engine run missed; neeche ke prices STALE hain)"
    except ValueError:
        pass
    # Every row gets the same label: the dip idea is falsified, so nothing sets one row apart.
    out = [f"*💎 DEEP-VALUE SCREEN (aapke filter se match, prediction NAHI):*{stale}"]
    for r in buys[:5]:
        mark = "★" if r.get("validated") else ""   # above-200MA trend filter only
        knife = " — abhi bhi gir raha hai" if r.get("falling_knife") else ""
        out.append(f"• {r['symbol']}{mark} Rs {r['cmp']} — apne 52-week high se "
                   f"{abs(r['pct_below_52w_high'])}% neeche{knife}")
    out.append("_★ = 200-day average ke upar. Dip par kharidne ka idea test mein FALSIFIED "
               "nikla: random din ki entry us se behtar rahi (p=0.0). Ye list sirf filter "
               "ka result hai, salah nahi._")
    fr = dv.get("fund_readiness") or {}
    if fr.get("note") and _guard_ok(fr["note"]):
        out.append("_" + _md_escape(fr["note"]) + "_")
    reg = dv.get("regime") or {}
    if reg.get("note") and _guard_ok(reg["note"]):
        out.append("_" + _md_escape(reg["note"]) + "_")
    out.append("")
    return out


def _deep_verify_top_lines(ist):
    """Second-source check of the first few names on the deep-value screen (reads
    deep_verify_top.json = {generated, picks:[...]}). Every name shown is cross-checked
    (NSE + Screener + news). Stale-guarded + Markdown-escaped. Backward-compatible with the
    old single-pick file shape."""
    d = _load("outputs/signals/deep_verify_top.json")
    if not d:
        return []
    picks = d.get("picks") or ([d] if d.get("symbol") else [])
    if not picks:
        return []
    gen = str(d.get("generated") or picks[0].get("generated") or "")[:10]
    try:
        if (datetime.strptime(ist.strftime("%Y-%m-%d"), "%Y-%m-%d")
                - datetime.strptime(gen, "%Y-%m-%d")).days >= 1:
            return []      # stale -> skip
    except ValueError:
        pass
    out = ["*🔬 Screen ke naam, doosre source se check kiye hue:*"]
    for p in picks[:3]:
        pr = p.get("price") or {}
        f = p.get("fundamentals") or {}
        n = p.get("news") or {}
        bits = []
        for k, lbl in (("pe", "PE"), ("div_yield_pct", "yld"), ("roce_pct", "ROCE")):
            if f.get(k) is not None:
                bits.append(f"{lbl} {f[k]}")
        flags = ""
        if n.get("catastrophic"):
            flags += " 🚨" + ",".join(n["catastrophic"][:2])
        if n.get("sector_headwind"):
            flags += " ⚠" + ",".join(n["sector_headwind"][:2])
        if n.get("positive_catalysts"):
            flags += " ✅" + ",".join(n["positive_catalysts"][:2])
        out.append(f"• {_md_escape(str(p.get('symbol')))} — {shown(p.get('verdict', '?'))}, Rs {p.get('cmp')} "
                   f"({_md_escape(pr.get('label', ''))}; {', '.join(bits)}){_md_escape(flags)}")
    out.append("_Price aur numbers NSE, Screener aur news se milaye gaye hain. Ye check hai, salah nahi._")
    out.append("")
    return out


def _advisor_lines(ist):
    """What needs a look today, from system_advisor.json: the first line plus the top
    HIGH/MED items. Stale-guarded + escaped."""
    d = _load("outputs/reports/system_advisor.json")
    if not d or not d.get("suggestions"):
        return []
    gen = str(d.get("generated") or "")[:10]
    try:
        if (datetime.strptime(ist.strftime("%Y-%m-%d"), "%Y-%m-%d")
                - datetime.strptime(gen, "%Y-%m-%d")).days >= 1:
            return []
    except ValueError:
        pass
    focus = d.get("top_focus", "")
    out = [f"*🧭 AAJ DEKHNE LAYAK:* {_md_escape(focus)}"]
    for s in [x for x in d["suggestions"]
              if x.get("priority") in ("HIGH", "MED") and x.get("text") != focus][:4]:
        out.append(f"• [{s['priority']}] {_md_escape(s.get('text', ''))}")
    out.append("")
    return out


def _holding_action_lines(ist):
    """Holdings that one of the user's own rules flagged (REVIEW/TRIM/DIVIDEND-HOLD),
    from holding_actions.json. Stale-guarded; holdings without a flag are only counted."""
    d = _load("outputs/reports/holding_actions.json")
    if not d or not d.get("rows"):
        return []
    gen = str(d.get("generated") or "")[:10]
    try:
        if (datetime.strptime(ist.strftime("%Y-%m-%d"), "%Y-%m-%d")
                - datetime.strptime(gen, "%Y-%m-%d")).days >= 1:
            return []
    except ValueError:
        pass
    flagged = [r for r in d["rows"] if r.get("action") in ("REVIEW", "TRIM", "DIVIDEND-HOLD")]
    if not flagged:
        return []
    out = ["*🧱 HOLDINGS CHECK (aapki khud ki limits ke hisaab se):*"]
    for r in flagged[:8]:
        reason = (r.get("reasons") or [""])[0]
        out.append(f"• {_md_escape(str(r['symbol']))}: {shown(r['action'])} "
                   f"({r.get('weight_pct')}% weight) "
                   f"— {_md_escape(reason)}")
    c = d.get("counts", {})
    out.append(f"_{shown_counts(c)}. Sirf rules ka result hai, salah nahi._")
    out.append("")
    return out


def _staleness_lines(ist):
    """Holdings-staleness guard (Rule #66): warn at the TOP of the brief if holdings.json is old
    or undated, so a stale single-source-of-truth can't silently drive wrong downstream analysis."""
    try:
        from shared import holdings_store as hs
        s = hs.staleness()
    except Exception:
        return []
    if not (s.get("is_stale") or s.get("unknown")):
        return []
    age = "date unknown" if s.get("unknown") else f"{s.get('age_days')} days old"
    return [f"*⚠️ HOLDINGS STALE — data {age}.* Reconcile vs broker on /portfolio; till then treat "
            f"every number below as possibly stale (Rule #66 safety).", ""]


def _market_intel_lines(ist):
    """Market Intelligence awareness: which PUBLIC event is relevant to MY stocks.
    Only the rows that need a look (Needs Attention + Review/Verify) are relayed — Monitor/
    info events stay silent. Stale-guarded + honesty-guarded (Rule #65 — no direction)."""
    d = _load("outputs/reports/market_intelligence.json")
    if not d or not d.get("brief"):
        return []
    gen = str(d.get("generated") or "")[:10]
    try:
        if (datetime.strptime(ist.strftime("%Y-%m-%d"), "%Y-%m-%d")
                - datetime.strptime(gen, "%Y-%m-%d")).days >= 1:
            return []
    except ValueError:
        pass
    brief = d["brief"]
    alerts = brief.get("risk_alerts", []) or []
    review = brief.get("items_requiring_review", []) or []
    if not alerts and not review:
        return []
    out = ["*📡 MARKET INTELLIGENCE (news -> MERE stock; awareness, no prediction):*"]
    for a in alerts[:5]:
        why = a.get("why", "")
        if not _guard_ok(why):
            continue
        out.append(f"• 🚨 {a.get('impact_level')}: {_md_escape(str(a.get('symbol') or '-'))} "
                   f"({_md_escape(str(a.get('category')))}) — {_md_escape(why)}")
    for r in review[:5]:
        out.append(f"• 🔍 {_md_escape(str(r.get('action')))}: {_md_escape(str(r.get('symbol') or '-'))} "
                   f"({_md_escape(str(r.get('category')))})")
    out.append(f"_{shown_counts(d.get('action_counts', {}))}. Sirf jaankari hai, salah nahi._")
    out.append("")
    return out


def _lookthrough_lines(ist):
    """Concentration finding from engines/analysis/lookthrough_overlap.json (a MONTHLY
    engine, Rule #67 - read only, never recompute). This is a phone message, not the
    /overlap page: at most a headline % + fund names + the correlation proxy, never a
    table, and never a rupee figure - unlike the KPI block above (which allows SIP
    rupees), this finding is inherently percentage/count/correlation-based, so it needs
    ZERO rupee amounts and none are ever emitted (Rule #10, stricter here on purpose).

    Silent (returns []) when nothing is actually concentrated - noise on the phone is
    its own failure (same convention as _market_intel_lines). When the artifact EXISTS
    but is old, the finding is still shown, tagged STALE with its real age - hiding a
    stale finding is exactly the silent-staleness failure this repo keeps having;
    showing a stale number as if fresh is the other one. The staleness threshold comes
    from shared/engine_registry.py's lookthrough_overlap entry (monthly, warn_days),
    never a hardcoded number - KPI_STALE_DAYS=3 is for DAILY artifacts and would flag
    this monthly one as stale on day 4."""
    d = _load("outputs/reports/lookthrough_overlap.json")
    if not d:
        return ["*Overlap check:* lookthrough\\_overlap.json missing - concentration "
               "check aaj nahi pata (monthly engine, run karo).", ""]

    from shared import engine_registry
    entry = next((e for e in engine_registry.all_engines()
                 if e["id"] == "lookthrough_overlap"), None)
    warn_days = (entry or {}).get("warn_days", 50)
    age = _artifact_age_days(d, ist)
    if age is None:
        age_tag = "(age unknown - undated artifact)"
    elif age >= warn_days:
        age_tag = f"({age}d purana - STALE, mahine se nahi chala)"
    else:
        age_tag = f"({age}d)"

    cats = ((d.get("category_concentration") or {}).get("by_category")) or []
    multi = [c for c in cats if c.get("is_multi_fund")]
    if not multi:
        return []

    top = max(multi, key=lambda c: c.get("pct_of_mf_sleeve") or 0)
    pct = top.get("pct_of_mf_sleeve")
    n = top.get("fund_count")
    label = _md_escape(str(top.get("category_label") or "?"))
    if pct is None or not n:
        return []

    out = [f"*Overlap check:* MF sleeve ka *{pct:.1f}%* ek hi category mein "
          f"({label}, {n} funds) - alag naam, ek hi bet ho sakta hai {age_tag}"]

    corr = next((p for p in (d.get("fund_pair_correlation") or [])
                if p.get("category") == top.get("category_key")
                and p.get("correlation") is not None), None)
    if corr:
        out.append(f"_r={corr['correlation']:+.2f} NAV correlation - PROXY hai, holdings "
                  f"overlap NAHI (same-category funds naturally correlate; see /overlap)._")
    out.append("")
    return out


def _tax_reminder_lines(ist):
    """A6 tax rituals whose window is ACTIVE today (LTCG harvest 1-15 Mar, Form 15G Apr, ITR +
    regime/87A by 31 Jul). Date-window based, not a prediction — surfaces only in-window so the
    owner is pinged at the right time (no new dashboard). Silent the rest of the year."""
    try:
        from engines.allocation.tax_checklist import tax_reminders
        rem = tax_reminders(ist.date())
    except Exception:
        return []
    if not rem:
        return []
    out = ["*🧾 TAX — ye window abhi khuli hai:*"]
    for r in rem:
        out.append(f"• {_md_escape(r['action'])} — {r['deadline']}")
    out.append("_Saal mein ek baar ka kaam. Poori list: tax page._")
    out.append("")
    return out


# ==============================================================================
#  KPI BLOCK  --  *** PRIVACY RULE. DO NOT WEAKEN. ***
#
#  Telegram is a THIRD-PARTY BROADCAST CHANNEL. What follows is the owner's whole
#  financial position, pushed to a phone through servers nobody here controls
#  (Rule #10 — data sovereignty).
#
#  THEREFORE, PERMANENTLY:
#    - NEVER emit the absolute rupee NET WORTH / corpus / portfolio value, nor any
#      combination it can be reconstructed from (sleeve rupees; dividend Rs + yield %;
#      a "Rs 5.00 L" shorthand). Percentages of a PUBLIC constant (the Rs 25,000 goal)
#      are fine; percentages of the corpus are not.
#    - ONLY percentages, deltas, states, and small PLAN inputs (the running SIP, the
#      Rs 25,000 / Rs 50,000 goal figures) — none of which leak position size.
#
#  It is tempting to "just print the rupee net worth, it's more
#  useful on the phone". DON'T. That is the exact trade this block exists to refuse.
#  Flipping one f-string back to absolute rupees fails
#  engines/testing/test_autonomous_brief_kpi.py::test_absolute_rupee_net_worth_is_never_broadcast.
#  Full rupee numbers live on the LOCAL dashboard (/cockpit) — never on the wire.
#
#  Second rule: READ ONLY. Every figure comes from an already-computed canonical
#  artifact (Rule #67). This block never recomputes and never fetches — a brief that
#  did its own math could disagree with the dashboard, and then neither is trusted.
# ==============================================================================

KPI_STALE_DAYS = 3   # older than this: disclose the age loudly, never relay as "current"


def _rs(n):
    """Rupees for the wire. Plain thousands grouping is safe here *because* nothing
    at lakh scale is ever allowed into this block (see the privacy rule above)."""
    return f"Rs {n:,.0f}"


def _ddmmmyyyy(iso):
    """2027-02-28 -> 28-Feb-2027 (Rule #23 house format; ISO is ambiguous on a phone)."""
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d-%b-%Y")
    except (ValueError, TypeError):
        return str(iso)


def _artifact_stamp(d):
    """Best 'when was this computed' stamp a canonical artifact offers."""
    if not isinstance(d, dict):
        return None
    meta = d.get("_meta") or {}
    for v in (meta.get("last_verified"), d.get("generated"),
              d.get("timestamp"), d.get("updated_at")):
        if v:
            return str(v)
    return None


def _artifact_age_days(d, ist):
    """Whole days between the artifact's stamp and now (IST). None = undatable."""
    s = _artifact_stamp(d)
    if not s:
        return None
    s = s.strip().replace("Z", "").replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            # clamp: an artifact stamped later today must read 0d, never -1d
            return max(0, (ist.replace(tzinfo=None) - datetime.strptime(s, fmt)).days)
        except ValueError:
            continue
    return None


def _age_tag(d, ist):
    """Every KPI number carries its own age. Missing/stale is DISCLOSED, never hidden
    behind a number that merely looks current (Rule #1 / #65)."""
    if d is None:
        return "(artifact MISSING)"
    age = _artifact_age_days(d, ist)
    if age is None:
        return "(age unknown — undated artifact)"
    if age >= KPI_STALE_DAYS:
        return f"({age}d purana — STALE, aaj ka nahi)"
    return f"({age}d)"


def _kpi_lines(ist):
    """The owner's headline scoreboard, first thing on the phone.

    Reads five ALREADY-COMPUTED canonical artifacts and renders them privacy-safe.
    Nothing here is recomputed or fetched. Read the privacy rule above before editing.
    """
    cockpit = _load("outputs/reports/money_cockpit.json")
    roadmap = _load("outputs/reports/dividend_roadmap.json")
    timeline = _load("outputs/reports/goal_timeline.json")
    assets = _load("assets.json")
    health = _load("outputs/reports/system_health.json")

    out = ["*KPI — aaj ka scoreboard (canonical artifacts, Rule #67):*"]

    # --- 1. Portfolio shape. MIX PERCENTAGES ONLY — no sleeve rupees, no total. ---
    if not cockpit:
        out.append(f"• Mix: money\\_cockpit.json {_age_tag(None, ist)} — mix aaj nahi pata.")
    else:
        br = cockpit.get("networth_breakdown") or {}
        bits = [f"{(br.get(k) or {}).get('pct')}% {lbl}"
                for k, lbl in (("equity", "equity"), ("mutual_funds", "MF"),
                               ("us_stocks", "US"))
                if (br.get(k) or {}).get("pct") is not None]
        gain = ((roadmap or {}).get("current_state") or {}).get("capital_gain_pct")
        seg = [" / ".join(bits) if bits else "mix unavailable"]
        if gain is not None:
            seg.append(f"equity unrealised *{gain:+.1f}%*")
        em = (cockpit.get("emergency") or {}).get("funded_pct")
        if em is not None:
            seg.append(f"emergency fund {em:.0f}% funded")
        out.append(f"• Mix: {' · '.join(seg)} {_age_tag(cockpit, ist)}")

    # --- 2. Dividend vs the Rs 25,000/mo goal. % of a PUBLIC constant — safe. ---
    if not roadmap:
        out.append(f"• Dividend: dividend\\_roadmap.json {_age_tag(None, ist)} — "
                   f"goal progress aaj nahi pata.")
    else:
        pct = roadmap.get("progress_pct")
        target = roadmap.get("target_monthly") or 25000
        line = (f"• Dividend: *{pct:.2f}%* of the {_rs(target)}/mo goal"
                if pct is not None else "• Dividend: progress % missing from artifact")
        traj = roadmap.get("trajectory") or {}
        if traj.get("growth_pct") is not None and traj.get("days_tracked"):
            line += f" · {traj['growth_pct']:+.1f}% in {traj['days_tracked']}d tracked"
        out.append(f"{line} {_age_tag(roadmap, ist)}")

    # --- 3. Years-to-goal for the goal that was ACTUALLY SET.
    # Do not read goal_timeline's top-level `target_monthly_real` + `years_to_goal.p50`.
    # They answer the Rs 50,000/mo STRETCH mission at a 4% withdrawal rate with a 10%/yr
    # SIP step-up: the wrong target, an unsupportable withdrawal rate and a hidden career
    # assumption. Read `primary_goal` instead: the stated Rs 25,000/mo, the researched 3.5%
    # Indian withdrawal rate, at the SIP actually running.
    # The honest answer is usually the longer one. Publish it.
    if not timeline:
        out.append(f"• Goal: goal\\_timeline.json {_age_tag(None, ist)} — "
                   f"years-to-goal aaj nahi pata.")
    else:
        pg = timeline.get("primary_goal") or {}
        run = pg.get("at_running_sip") or {}
        if not pg or run.get("years_det") is None:
            out.append(f"• Goal: primary\\_goal missing from artifact — Rs 25,000 answer aaj "
                       f"nahi pata (engine purana hai?) {_age_tag(timeline, ist)}")
        else:
            tgt = pg.get("target_monthly_real") or 25000
            swr = (pg.get("swr") or {}).get("plan_pct") or 3.5
            mc = run.get("years_mc") or {}
            band = (f", MC p50 {mc['p50']:.0f}" if mc.get("p50") is not None else "")
            out.append(f"• Goal: *{run['years_det']:.1f} saal* to {_rs(tgt)}/mo real @ {swr}% "
                       f"withdrawal, SIP {_rs(run.get('monthly') or 0)}/mo flat{band}"
                       f" {_age_tag(timeline, ist)}")
            # The faster number exists and is real — but only if INCOME rises. Show it,
            # labelled as the career assumption it is, so the honest headline is not the
            # whole story and the actual lever stays visible.
            cfg = pg.get("at_configured_sip") or {}
            if cfg.get("years_det") is not None and (cfg.get("stepup_real_pct") or 0) > 0:
                out.append(f"• Goal (agar income badhi): *{cfg['years_det']:.1f} saal* — maante "
                           f"hue SIP har saal +{cfg['stepup_real_pct']:.0f}% REAL badhe. Ye "
                           f"CAREER assumption hai, setting nahi; {pg.get('cost_of_the_stepup_assumption_years')} "
                           f"saal ka farq isi pe tika hai. {_age_tag(timeline, ist)}")

    # --- 4. SIP actually RUNNING (assets.json is the authority — a paused SIP is not income). ---
    if not assets:
        out.append(f"• SIP: assets.json {_age_tag(None, ist)} — running SIP aaj nahi pata.")
    else:
        mf = assets.get("mf") or []
        running = sum(float(f.get("sip_amount") or 0) for f in mf)
        paused = [f for f in mf if f.get("sip_paused_until")]
        line = f"• SIP running: *{_rs(running)}/mo*"
        for f in paused:
            amt = float(f.get("sip_amount_when_resumed") or 0)
            line += (f" (+{_rs(amt)} paused till "
                     f"{_md_escape(_ddmmmyyyy(f.get('sip_paused_until')))})")
        out.append(f"{line} {_age_tag(assets, ist)}")

    # --- 5. Is the machine that produced the four numbers above actually healthy? ---
    if not health:
        out.append(f"• System: system\\_health.json {_age_tag(None, ist)} — "
                   f"health aaj nahi pata.")
    else:
        arts = health.get("artifacts") or {}
        seg = [f"health {health.get('health_score')}/100 {health.get('verdict', '')}".strip()]
        if arts.get("total"):
            seg.append(f"{arts.get('fresh')}/{arts['total']} artifacts fresh")
        out.append(f"• System: {' · '.join(seg)} {_age_tag(health, ist)}")

    out.append("_Rupee net worth jaan-boojh ke NAHI bheja — Telegram third-party channel "
               "hai (Rule #10). Poore numbers local /cockpit pe._")
    out.append("")
    return out


def build() -> str:
    ist = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    lines = [
        "*Dividend FIRE — daily brief (sirf jaankari, investment advice nahi)*",
        f"_🟢 heartbeat: run fired {ist.strftime('%d-%b %H:%M')} IST. "
        f"No brief by ~4 PM = cron missed (local app ka /selfcheck page dekho)._",
        "",
    ]

    # ---- 0a. Holdings staleness guard (Rule #66) — warn FIRST if the source of truth is stale ----
    lines.extend(_staleness_lines(ist))

    # ---- 0a2. KPI scoreboard: net-worth MIX %, dividend vs goal, years-to-goal, SIP, health.
    # Sits directly under the Rule #66 staleness banner (normally empty, so this is the first
    # content shown) — deliberately NOT above it, so "treat every number below as possibly
    # stale" keeps covering the KPIs when holdings.json is old. Privacy-constrained: see the
    # loud block above _kpi_lines(). ----
    lines.extend(_kpi_lines(ist))

    # ---- 0. System advisor: what needs a look today ----
    lines.extend(_advisor_lines(ist))

    # ---- 0b. Tax rituals in-window (A6): LTCG harvest / Form 15G / ITR — only when active ----
    lines.extend(_tax_reminder_lines(ist))

    # ---- 1. Market context: regime + today's FII/DII ----
    ctx = _regime_lines(ist) + _fii_dii_lines(ist)
    if ctx:
        lines.append("*Market context:*")
        lines.extend(ctx)
        lines.append("")

    # ---- 1b. Watchlist: names that reached the price the user typed in ----
    lines.extend(_watchlist_lines(ist))

    # ---- 1c. Deep-value screen: names that match the filter ----
    lines.extend(_deep_value_lines(ist))

    # ---- 1d. Second-source check of the first names on that screen ----
    lines.extend(_deep_verify_top_lines(ist))

    # ---- 1e. Holdings flagged by the user's own rules (REVIEW/TRIM/DIVIDEND-HOLD) ----
    lines.extend(_holding_action_lines(ist))

    # ---- 1f. Market Intelligence: which PUBLIC event is relevant to MY stocks ----
    lines.extend(_market_intel_lines(ist))

    # ---- 1g. Look-through overlap: is the MF sleeve + direct book actually diversified?
    # A MONTHLY finding (engines/analysis/lookthrough_overlap.json), relayed to the phone
    # so a concentration finding is not only visible on its page.
    # Percentages/counts/correlation only, no rupees (Rule #10, see the function). ----
    lines.extend(_lookthrough_lines(ist))

    # ---- 2. Dip-hold candidates - FALSIFIED edge, quality screen only ----
    pc = _load("outputs/signals/phased_conviction.json")
    if pc and pc.get("candidates"):
        locked = [r for r in pc["candidates"] if r.get("verdict") in ("BUY", "WAIT_FOR_DIP")]
        if locked:
            lines.append("*Paper test ke naam (dip idea FALSIFIED hai, random entry us se "
                         "behtar rahi):*")
            for r in locked[:8]:
                a = r.get("action", {})
                lines.append(f"• {r['symbol']} ({r['cap']}) — {shown(r['verdict'])}, "
                             f"price Rs {a.get('entry')}")
            lines.append("")

    dh = _load("outputs/signals/dip_hold_candidates.json")
    if dh and dh.get("candidates"):
        # Base-rate numbers read LIVE from dip_hold_oos.json — a hardcoded string here
        # (92.5%/89.6%/+0.69%) would drift from the canonical artifact. It must always
        # reflect the current OOS measurement.
        _oos = _load("outputs/reports/dip_hold_oos.json")
        _row3 = next((r for r in (_oos or {}).get("results", [])
                     if abs(float(r.get("target_pct") or 0) - 3.0) < 1e-9), None)
        if _row3:
            _full, _half = _row3.get("full") or {}, _row3.get("second_half") or {}
            _rate_txt = (f"Isolated base rate {_full.get('win_rate_pct', '?')}% full / "
                        f"{_half.get('win_rate_pct', '?')}% recent @ +3%, net "
                        f"{_half.get('net_pct_per_trade', '?')}%/trade, hold "
                        f"~{_half.get('avg_days_to_resolve', '?')}d")
        else:
            _rate_txt = "base rate unavailable (dip_hold_oos.json missing target_pct=3)"
        lines.append(f"*DIP-HOLD candidates (paper test) — idea FALSIFIED: random entry did "
                    f"better (p=0.0; docs/DIP\\_HOLD\\_GENERALIZATION.md). {_rate_txt}, and "
                    f"random days beat that:*")
        for c in dh["candidates"][:5]:
            lines.append(f"• {c['symbol']} Rs {c['cmp']} — {abs(c['dip_from_20d_high_pct'])}% "
                         f"below its 20-day high")
        lines.append("")

    # ---- 3. Hold ledger scoreboard ----
    lines.extend(_hold_ledger_lines())

    # ---- 3b. EVENT RADAR: next session ke KNOWN events + width bands (Rule #65) ----
    lines.extend(_event_radar_lines(ist))

    # ---- 4. INFO ONLY (no proven edge) ----
    info = []
    # engines/prediction/profit_assured_engine.py's OWN docstring (honesty
    # banner) already says the dip-timing premise is FALSIFIED and reframes itself as a
    # "NEUTRAL quality-in-pullback watchlist only" — so never show its names without
    # that context.
    pa = _load("outputs/signals/profit_assured_signals.json")
    if pa and pa.get("signals"):
        for s in pa["signals"][:3]:
            info.append(f"• {s.get('symbol')} Rs {s.get('entry_price')} — quality-pullback "
                       f"screen (dip idea is FALSIFIED)")

    # move_attribution.py's OWN docstring: "NOT next-day prediction (we proved that is
    # ~50%: walk-forward 49%, LSTM 53.7%)" — the class of technical signal mover_scan.json
    # ranks on has been measured (walkforward_results.json) at 31.0-50.7% hit rate across
    # 15/30/60/90d horizons, i.e. at or below a coin flip at every horizon past 15 days.
    ms = _load("outputs/reports/mover_scan.json")
    if ms and ms.get("candidates"):
        highs = [c for c in ms["candidates"] if c.get("conviction") == "HIGH"]
        for c in highs[:3]:
            info.append(f"• {c['symbol']} Rs {c['price']} — volume {c.get('vol_vs_20d')}x of its "
                       f"20-day average (this kind of signal was right 31-50.7% of the time "
                       f"in tests, a coin flip or worse)")

    qp = _load("outputs/signals/quick_pop.json")
    qp_note = False
    _pop_probe = _load("outputs/reports/oneday_pop_probe.json")
    if qp and qp.get("picks"):
        # Freshness guard: quick_pop has no for_trading_day, so a stale file would relay
        # WEEKS-OLD wrong prices. Only relay if generated TODAY (IST). It is
        # net-negative anyway (Rule #65), so silence beats stale wrong numbers.
        _qp_gen = str(qp.get("generated") or "")[:10]
        _today_ist = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
        if _qp_gen == _today_ist:
            for p in qp["picks"][:3]:
                info.append(f"• {p.get('symbol')} — touched +1% on {p.get('pop_1pct_rate')}% "
                            f"of past days")
            qp_note = True

    if info:
        lines.append("*INFO ONLY — nothing here beat a coin flip in tests:*")
        lines.extend(info)
        if qp_note:
            _qb = (_pop_probe or {}).get("quick_book_1.5pct") or {}
            _net = _qb.get("net_per_trade_pct")
            _net_txt = f"{_net:+.2f}%/trade probe" if _net is not None else "net-negative probe"
            lines.append(f"_Selling after a small pop is NET NEGATIVE after costs ({_net_txt}). "
                         f"The dip idea is FALSIFIED too._")
        lines.append("")

    body = lines

    footer = [
        "_Not investment advice. Paper tests only, no order is ever placed._",
    ]

    # ---- 5. Fit under Telegram 4096-char limit: trim bullets, never the footer ----
    def _render():
        return "\n".join(body + footer)

    msg = _render()
    while len(msg) > TELEGRAM_LIMIT:
        # drop the last bullet line (INFO ONLY trims first since it sits lowest)
        bullet_idx = [i for i, l in enumerate(body) if l.startswith("• ")]
        if bullet_idx:
            body.pop(bullet_idx[-1])
        elif len(body) > 3:  # keep header block intact
            body.pop()
        else:
            msg = _render()[:TELEGRAM_LIMIT]
            break
        msg = _render()
    return msg


def main():
    msg = build()
    ok = send(msg)
    print("brief sent:" if ok else "brief NOT sent:", msg[:200])
    # Surface a SILENT delivery failure: if the gate is OPEN (we meant to deliver) but the
    # send failed (missing/expired secret, Telegram outage), exit non-zero so the workflow
    # turns RED instead of green-with-no-phone. Muted phase keeps exiting 0 (ok=False expected).
    if notifications_enabled() and not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
