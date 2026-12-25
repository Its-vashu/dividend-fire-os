"""
Words a user sees for the short codes the engines work with.

The engines use codes such as EXIT, TRIM or ADD to sort and count. Those codes stay in the
code and in the JSON files. On a page, in the daily message or in printed output they would
read like an instruction to trade, so everything shown to a person goes through `shown()`.
Each text states what a rule found. None of them tells anyone to buy or sell.
"""
from __future__ import annotations

SHOWN = {
    # one state per holding
    "EXIT": "Failed a safety rule",
    "REPLACE": "Does not fit your rules",
    "TRIM": "Outside your limits",
    "ADD": "Matches your filter",
    "WATCH": "Needs a look",
    "REVIEW": "Needs a look",
    "HOLD": "No flags",
    "DIVIDEND-HOLD": "Ex-date this week",
    # screens
    "BUY": "Matches your filter",
    "BUY_AND_HOLD": "Matches your filter",
    "WAIT_FOR_DIP": "Near your filter",
    # single-stock check
    "CLEAN_LEAD": "Checks passed",
    "ADD_SMALL": "Checks passed, with notes",
    "WAIT": "Open points",
    "AVOID": "Serious flag",
    # opportunity fund
    "DEPLOY": "All filters passed",
    "PAPER_DEPLOY": "All filters passed (paper)",
    "WAIT_FUND_BUCKET": "No cash in the fund",
    "CAUTION_CUT_RADAR": "Dividend at risk",
    "VERIFY_FIRST": "Not checked yet",
    # news guard
    "EXIT_NOW": "Serious bad news",
    "BOOK_PROFIT": "Bad news, price above entry",
    "NEAR_STOP": "Close to your stop price",
    # asset classes against the target weights
    "TRIM/redirect-away": "above your target",
    "ADD/redirect-here": "below your target",
    "on-target": "on target",
    # where the market stands against its own history
    "FAVORABLE": "Weaker than usual",
    "NEUTRAL": "Mixed",
    "CAUTIOUS": "Dearer than usual",
}


def shown(code) -> str:
    """Plain words for a code. An unknown code comes back unchanged."""
    return SHOWN.get(str(code), str(code)) if code is not None else ""


def shown_counts(counts) -> str:
    """{'TRIM': 2, 'HOLD': 5} -> 'Outside your limits: 2 · No flags: 5'."""
    total = {}
    for code, n in (counts or {}).items():
        total[shown(code)] = total.get(shown(code), 0) + n
    return " · ".join(f"{text}: {n}" for text, n in total.items())
