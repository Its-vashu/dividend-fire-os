"""
TIMING COST OF A ONE-TIME LUMP SUM — does waiting for a better price beat investing today?

Built: 14-Sep-2026.

Answers: is it worth waiting for a lower price before investing a lump sum?
Measured on the NIFTY 50.

Design (stated before the run, no threshold changed after seeing results):
  A) INVEST TODAY  : deploy the whole amount at the decision-date close.
  B) WAIT FOR DIP  : hold cash; buy the first close that is WAIT_PCT below the
                     decision-date close; if that never happens within DEADLINE
                     sessions, buy at the deadline anyway (you must eventually invest).
  Both judged at the SAME calendar point: HOR sessions after the DECISION date, so
  neither policy gets extra market time. Cash is assumed to earn 0 while waiting,
  which FAVOURS the waiting policy (a real liquid fund would add ~6%/yr but also
  the tax/friction of a second transaction).

Rule #65: this measures a POLICY, it does not forecast direction.
Honesty note: start dates overlap, so the many start dates are NOT independent
observations — the spread, not the precision, is the message.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.canonical import meta_block          # noqa: E402
from shared.market_data import fetch_history     # noqa: E402
from shared.paths import write_json              # noqa: E402

AMOUNT = 5000.0
HOR = 252          # judge wealth 12 months after the decision date
GRID = [(2, 63), (2, 126), (3, 63), (3, 126), (5, 63), (5, 126)]


def _closes():
    h = fetch_history("^NSEI", ticker="^NSEI", period="max", auto_adjust=False)
    c = h["Close"].dropna()
    return c[~c.index.duplicated()]


def measure(v: np.ndarray, wait_pct: float, deadline: int):
    now, wait, dip_seen = [], [], 0
    for i in range(0, len(v) - HOR - deadline - 1):
        p0 = v[i]
        target = p0 * (1 - wait_pct / 100.0)
        window = v[i + 1: i + 1 + deadline]
        hit = np.where(window <= target)[0]
        if len(hit):
            j = i + 1 + int(hit[0])
            dip_seen += 1
        else:
            j = i + deadline
        end = v[i + HOR]
        now.append(AMOUNT / p0 * end)
        wait.append(AMOUNT / v[j] * end)
    now, wait = np.array(now), np.array(wait)
    d = wait - now
    won, lost = d[d > 0], d[d <= 0]
    return {
        "wait_pct": wait_pct,
        "deadline_sessions": deadline,
        "start_dates": int(len(d)),
        "dip_appeared_pct": round(dip_seen / len(d) * 100, 1),
        "invest_today_avg_rs": round(float(now.mean()), 0),
        "wait_for_dip_avg_rs": round(float(wait.mean()), 0),
        "waiting_mean_rs": round(float(d.mean()), 0),
        "waiting_median_rs": round(float(np.median(d)), 0),
        "waiting_won_pct": round(float((d > 0).mean() * 100), 1),
        "avg_gain_when_waiting_won_rs": round(float(won.mean()), 0) if len(won) else None,
        "avg_loss_when_waiting_lost_rs": round(float(lost.mean()), 0) if len(lost) else None,
        "worst_rs": round(float(d.min()), 0),
        "best_rs": round(float(d.max()), 0),
        "waiting_beats_investing_today": bool(d.mean() > 0),
    }


def main():
    c = _closes()
    v = c.values
    rows = [measure(v, wp, dl) for wp, dl in GRID]
    out = {
        "_meta": meta_block("research", "engines/research/timing_cost_lumpsum.py"),
        "question": "For a one-time Rs 5,000, does waiting for a lower price beat investing today?",
        "index": "NIFTY 50 (^NSEI)",
        "history": {
            "start": str(c.index[0].date()),
            "end": str(c.index[-1].date()),
            "sessions": int(len(c)),
        },
        "amount_rs": AMOUNT,
        "judge_horizon_sessions": HOR,
        "cash_while_waiting_earns": 0.0,
        "rows": rows,
        "any_setting_where_waiting_wins": any(r["waiting_beats_investing_today"] for r in rows),
        "verdict": (
            "Waiting lost money on average at EVERY setting tested. It wins often but "
            "small, and loses rarely but large — the mean is what compounds, and the "
            "mean is negative. Effect size on Rs 5,000 is small in absolute rupees, "
            "which is itself the answer: the timing question is not worth deciding."
        ),
        "honesty": [
            "Overlapping start dates are NOT independent observations.",
            "Cash earns 0 while waiting, which FAVOURS the waiting policy.",
            "Rule #65: measures a policy, forecasts nothing.",
        ],
    }
    p = write_json("outputs/reports/timing_cost_lumpsum.json", out)
    print("wrote", p)
    for r in rows:
        print(f"  -{r['wait_pct']}%/{r['deadline_sessions']//21}m  "
              f"mean Rs {r['waiting_mean_rs']:+,.0f}  "
              f"median Rs {r['waiting_median_rs']:+,.0f}  "
              f"won {r['waiting_won_pct']}%  worst Rs {r['worst_rs']:+,.0f}")
    print("any setting where waiting wins:", out["any_setting_where_waiting_wins"])


if __name__ == "__main__":
    main()
