"""Deterministic Rule #57 coverage for engines/validation/forward_test_verdict.py.

These tests lock the current production semantics:
  - 30 resolved + 60.0% is the minimum gate for a strategy.
  - Pending/open rows are excluded from resolved counts.
  - Ambiguous/unrecognized mass-trade outcomes are handled exactly as the
    production readers currently do.
  - The top-level verdict remains keyed to the existing deployment_strategy
    behavior (dip_hold drives gate_met).
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import engines.validation.forward_test_verdict as ftv


def _sample(win: bool, pnl: float, symbol: str) -> dict:
    return {
        "symbol": symbol,
        "win": win,
        "gross_pnl_pct": pnl,
        "days_held": 1,
        "source": "synthetic",
    }


def _series(wins: int, losses: int, prefix: str) -> list[dict]:
    samples = []
    for i in range(wins):
        samples.append(_sample(True, 3.0, f"{prefix}W{i}"))
    for i in range(losses):
        samples.append(_sample(False, -0.66, f"{prefix}L{i}"))
    return samples


def _write_jsonl(path, rows) -> None:
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")


def test_29_resolved_at_or_above_60_percent_is_still_below_gate():
    block = ftv._strategy_block("dip_hold", _series(18, 11, "A"), pending=0)

    assert block["resolved"] == 29
    assert block["wins"] == 18
    assert block["win_rate_raw_pct"] == pytest.approx(62.1, abs=0.1)
    assert block["gate"]["resolved_ok"] is False
    assert block["gate"]["win_rate_ok"] is True
    assert block["gate"]["gate_met"] is False


def test_30_resolved_at_exactly_60_percent_passes_gate(monkeypatch):
    # Pure gate ARITHMETIC at the boundary. The evidence-derived falsification veto is
    # neutralised so this asserts the 30/60.0 threshold itself and nothing else; the veto
    # has its own tests below.
    monkeypatch.setattr(ftv, "_falsification_check", lambda name: None)
    block = ftv._strategy_block("dip_hold", _series(18, 12, "B"), pending=0)

    assert block["resolved"] == 30
    assert block["wins"] == 18
    assert block["win_rate_raw_pct"] == pytest.approx(60.0, abs=0.01)
    assert block["gate"]["resolved_ok"] is True
    assert block["gate"]["win_rate_ok"] is True
    assert block["gate"]["gate_met"] is True


def test_30_resolved_below_60_percent_fails_gate():
    block = ftv._strategy_block("dip_hold", _series(17, 13, "C"), pending=0)

    assert block["resolved"] == 30
    assert block["wins"] == 17
    assert block["win_rate_raw_pct"] == pytest.approx(56.7, abs=0.1)
    assert block["gate"]["resolved_ok"] is True
    assert block["gate"]["win_rate_ok"] is False
    assert block["gate"]["gate_met"] is False


def test_hold_ledger_excludes_open_rows_from_resolved_count(tmp_path, monkeypatch):
    ledger = tmp_path / "hold_ledger.jsonl"
    _write_jsonl(
        ledger,
        [
            {"symbol": "A", "status": "WIN3", "cur_ret_pct": 3.0, "days_held": 5},
            {"symbol": "B", "status": "TIMEOUT", "cur_ret_pct": -0.7, "days_held": 12},
            {"symbol": "C", "status": "OPEN", "cur_ret_pct": 0.0, "days_held": 2},
            {"symbol": "D", "status": "PENDING", "cur_ret_pct": 0.0, "days_held": 1},
        ],
    )

    monkeypatch.setattr(ftv, "HOLD_LEDGER", str(ledger))

    out = ftv._read_hold_ledger()

    assert out["available"] is True
    assert len(out["samples"]) == 2
    assert out["pending"] == 2
    assert [row["symbol"] for row in out["samples"]] == ["A", "B"]
    assert out["samples"][0]["win"] is True
    assert out["samples"][1]["win"] is False


def test_mass_trades_handle_ambiguous_and_unrecognized_as_currently_implemented(tmp_path, monkeypatch):
    trades = tmp_path / "mass_paper_trades.json"
    trades.write_text(
        json.dumps(
            {
                "trades": [
                    {"symbol": "A", "outcome": "TARGET_HIT", "pnl_pct": 3.1},
                    {"symbol": "B", "outcome": "AMBIGUOUS_SAME_DAY", "pnl_pct": 0.0},
                    {"symbol": "C", "outcome": "SOMETHING_ELSE", "pnl_pct": 1.0},
                    {"symbol": "D", "outcome": "STOP_HIT", "pnl_pct": -0.8},
                ]
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(ftv, "MASS_TRADES", str(trades))

    out = ftv._read_mass_trades()

    assert out["available"] is True
    assert out["ambiguous"] == 1
    assert out["pending"] == 1
    assert len(out["samples"]) == 2
    assert [row["symbol"] for row in out["samples"]] == ["A", "D"]
    assert out["samples"][0]["win"] is True
    assert out["samples"][1]["win"] is False


class _FixedDate:
    @staticmethod
    def today() -> date:
        return date(2026, 7, 1)


def _install_verdict_fixtures(monkeypatch, dip_samples, short_samples):
    monkeypatch.setattr(ftv, "date", _FixedDate)
    monkeypatch.setattr(
        ftv,
        "_read_hold_ledger",
        lambda: {"samples": dip_samples, "pending": 4, "available": True},
    )
    monkeypatch.setattr(
        ftv,
        "_read_mass_trades",
        lambda: {"samples": short_samples, "pending": 0, "ambiguous": 0, "available": True},
    )
    monkeypatch.setattr(
        ftv,
        "_read_live_predictions",
        lambda: {"samples": [], "pending": 0, "available": True},
    )
    monkeypatch.setattr(
        ftv,
        "_oos_baseline",
        lambda: {"artifact": "outputs/reports/dip_hold_oos.json", "note": "synthetic"},
    )
    # These fixtures exist to test the gate ARITHMETIC on synthetic win/loss series, so the
    # evidence-derived falsification veto is neutralised here. The veto itself is covered by
    # test_falsification_veto_* below, against the real artifact shape.
    monkeypatch.setattr(ftv, "_falsification_check", lambda name: None)


def test_top_level_gate_stays_keyed_to_dip_hold_deployment_strategy(monkeypatch):
    dip_pass = _series(18, 12, "D")
    short_fail = _series(10, 20, "E")
    _install_verdict_fixtures(monkeypatch, dip_pass, short_fail)

    out = ftv.build_verdict()

    # D1 (Rule #67): provenance is stamped and additive — the gate result is unchanged.
    assert out["_meta"]["artifact_type"] == "canonical"
    assert out["_meta"]["generated_by"] == "engines/validation/forward_test_verdict.py"

    assert out["strategies"]["dip_hold"]["gate"]["gate_met"] is True
    assert out["strategies"]["short_tf"]["gate"]["gate_met"] is False
    assert out["verdict"]["gate_met"] is True
    # FIXED 28-Aug-2026: deployment_strategy used to be the hardcoded literal
    # "dip_hold (only validated edge — Rule #65)" in EVERY scenario, including this one where
    # it happened to be true (gate genuinely met, veto neutralised). It is now DERIVED from
    # gate_met/dip_falsified — this asserts the derived label under the gate-met branch.
    assert out["verdict"]["deployment_strategy"] == "dip_hold — gate MET, see recommendation for sizing"


def test_top_level_gate_remains_false_when_dip_hold_fails_even_if_short_tf_passes(monkeypatch):
    dip_fail = _series(17, 13, "F")
    short_pass = _series(18, 12, "G")
    _install_verdict_fixtures(monkeypatch, dip_fail, short_pass)

    out = ftv.build_verdict()

    assert out["strategies"]["dip_hold"]["gate"]["gate_met"] is False
    assert out["strategies"]["short_tf"]["gate"]["gate_met"] is True
    assert out["verdict"]["gate_met"] is False
    # Falsification is neutralised by _install_verdict_fixtures here, so this is the
    # "under-resolved/under-winrate, not (yet) falsified" branch of the derived label.
    assert out["verdict"]["deployment_strategy"] == "none — gate not yet met (see what_is_missing)"


# ---------------------------------------------------------------------------
# FALSIFICATION + RESOLUTION-BIAS VETOES (added 27-Aug-2026)
#
# Why these exist: forward_test_verdict.json is typed "canonical" and its
# strategies.dip_hold.gate.gate_met is the flag opportunity_fund.deploy_plan()
# uses to allow a real-money DEPLOY. It was publishing gate_met=True on a 100%
# win rate that no loss could ever lower — a dip-hold RESOLVES only by hitting
# +3%, so the resolved set is winners by construction — while the repo's own OOS
# artifacts showed a matched RANDOM entry beating the edge (p=0.0). These tests
# make both vetoes load-bearing so the interlock cannot silently reopen.
# ---------------------------------------------------------------------------
def _steelman(tmp_path, dip_beats_random):
    p = tmp_path / "dip_steelman.json"
    p.write_text(json.dumps({"rows": [{
        "target": 3.0, "dip_n": 1382, "dip_net": 0.865, "rand_net": 1.905,
        "dip_vs_rand_z": -4.92, "dip_vs_rand_p": 0.0,
        "dip_beats_random": dip_beats_random}]}), encoding="utf-8")
    return str(p)


def test_falsification_veto_fires_when_random_beats_the_edge(monkeypatch, tmp_path):
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", _steelman(tmp_path, False))
    veto = ftv._falsification_check("dip_hold")
    assert veto is not None
    assert "random" in veto["reason"].lower()

    # and it must close the gate even on a sample that would otherwise pass
    blk = ftv._strategy_block("dip_hold", _series(40, 10, "F"), pending=0)
    assert blk["gate"]["gate_met"] is False
    assert any("FALSIFIED" in m for m in blk["what_is_missing"])


def test_falsification_veto_lifts_when_the_edge_beats_its_control(monkeypatch, tmp_path):
    """No code edit needed to clear it — a passing artifact is enough (Rule #65)."""
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", _steelman(tmp_path, True))
    assert ftv._falsification_check("dip_hold") is None
    blk = ftv._strategy_block("dip_hold", _series(40, 10, "G"), pending=0)
    assert blk["gate"]["gate_met"] is True


def test_missing_evidence_is_not_treated_as_falsification(monkeypatch, tmp_path):
    """Absence of evidence is not evidence — the veto must NOT fire on a missing file.

    But it must not fail OPEN silently either: the absence is reported explicitly, so a
    vanished artifact is distinguishable from "read it, nothing falsified". Both halves are
    asserted here — inverting the first would fabricate a falsification, dropping the second
    is the silent single-point-of-failure this flag exists to close.
    """
    gone = tmp_path / "does_not_exist.json"
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", str(gone))

    assert ftv._falsification_check("dip_hold") is None      # still no fabricated veto

    status = ftv._falsification_evidence_status("dip_hold")
    assert status["registered"] is True
    assert status["falsification_evidence_present"] is False
    assert status["status"] == "MISSING"
    assert "does_not_exist.json" in status["path"]           # WHICH file is gone

    # and the flag + the missing path reach the built strategy block, not just the helper
    blk = ftv._strategy_block("dip_hold", _series(40, 10, "M"), pending=0)
    ev = blk["falsification_evidence"]
    assert ev["falsification_evidence_present"] is False
    assert ev["veto_active"] is False
    assert "does_not_exist.json" in ev["path"]
    assert any("UNCHECKED OOS veto" in m for m in blk["what_is_missing"])
    # an UNCHECKED veto is not a falsification — it must not masquerade as one, or the
    # stale-edge guard (which keys off this token) would report a falsification that the
    # evidence never actually established.
    assert not any("FALSIFIED" in m.upper() for m in blk["what_is_missing"])


def test_unreadable_evidence_is_reported_not_silently_cleared(monkeypatch, tmp_path):
    """Same contract for a corrupt artifact: UNKNOWN, never a pass (Rule #30)."""
    bad = tmp_path / "dip_steelman.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", str(bad))

    assert ftv._falsification_check("dip_hold") is None
    status = ftv._falsification_evidence_status("dip_hold")
    assert status["falsification_evidence_present"] is False
    assert status["status"] == "UNREADABLE"


def test_empty_evidence_file_is_reported_as_unchecked(monkeypatch, tmp_path):
    """A readable artifact with no comparison rows tested nothing — the repo has lost a feed
    to an upstream shape change before (rows silently empty). UNCHECKED, not cleared."""
    empty = tmp_path / "dip_steelman.json"
    empty.write_text(json.dumps({"rows": []}), encoding="utf-8")
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", str(empty))

    assert ftv._falsification_check("dip_hold") is None      # still nothing fabricated
    status = ftv._falsification_evidence_status("dip_hold")
    assert status["falsification_evidence_present"] is False
    assert status["status"] == "EMPTY"
    blk = ftv._strategy_block("dip_hold", _series(40, 10, "E2"), pending=0)
    assert any("UNCHECKED OOS veto" in m for m in blk["what_is_missing"])


def test_evidence_present_flag_is_true_when_the_artifact_reads(monkeypatch, tmp_path):
    """The flag has to be able to say True, or it proves nothing when it says False."""
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", _steelman(tmp_path, False))
    status = ftv._falsification_evidence_status("dip_hold")
    assert status["falsification_evidence_present"] is True
    assert status["status"] == "READ"

    blk = ftv._strategy_block("dip_hold", _series(40, 10, "P"), pending=0)
    assert blk["falsification_evidence"]["falsification_evidence_present"] is True
    assert blk["falsification_evidence"]["veto_active"] is True


def test_strategy_with_no_registered_evidence_reports_unknown_not_false(monkeypatch):
    """short_tf has no OOS artifact registered at all. That is UNKNOWN (None), not a
    checked-and-absent False — Rule #30 forbids collapsing the two."""
    blk = ftv._strategy_block("short_tf", _series(5, 5, "N"), pending=0)
    ev = blk["falsification_evidence"]
    assert ev["registered"] is False
    assert ev["falsification_evidence_present"] is None
    assert ev["status"] == "NONE_REGISTERED"
    # no evidence registered => nothing to report as missing from the gate's checklist
    assert not any("UNCHECKED OOS veto" in m for m in blk["what_is_missing"])


def test_vanished_evidence_keeps_the_gate_closed_and_says_so(monkeypatch, tmp_path):
    """THE failure mode this flag exists for: dip_steelman.json disappears.

    Veto 1 (falsification) legitimately stops firing — nothing may be fabricated from an
    absent file. The gate must still be CLOSED by veto 2 (a ledger that records no losses),
    the artifact must SAY the evidence is gone, and nothing in it may call dip_hold
    validated.
    """
    lossless = _series(163, 0, "X")          # mirrors the real ledger: 163 resolved, 0 losses
    _install_verdict_fixtures(monkeypatch, lossless, _series(5, 25, "Y"))
    # _install_verdict_fixtures already neutralises _falsification_check — which is exactly
    # what a vanished evidence file does. Point the registry at the missing path too so the
    # evidence STATUS reflects the same disappearance.
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold",
                        str(tmp_path / "dip_steelman_GONE.json"))

    out = ftv.build_verdict()
    dip = out["strategies"]["dip_hold"]

    assert dip["gate"]["gate_met"] is False           # veto 2 still holds it closed
    assert out["verdict"]["gate_met"] is False
    ev = dip["falsification_evidence"]
    assert ev["falsification_evidence_present"] is False
    assert "dip_steelman_GONE.json" in ev["path"]
    assert any("UNCHECKED OOS veto" in m for m in out["verdict"]["what_is_missing"])
    assert "CHETAVNI" in out["verdict"]["recommendation"]
    # with 163 resolved it must NOT claim the sample is too small
    assert "30+ resolved chahiye" not in out["verdict"]["recommendation"]
    # nothing anywhere in the artifact may call the falsified-but-now-unchecked strategy
    # validated
    _assert_no_field_validates_a_falsified_strategy(out)
    assert not [s for s in _walk_strings(out)
                if _unnegated_validated_claims(s) and "dip_hold" in s]


def test_lossless_ledger_cannot_satisfy_the_gate(monkeypatch, tmp_path):
    """A 100% rate on a ledger that records no losses is an artefact, not evidence."""
    monkeypatch.setitem(ftv.FALSIFICATION_EVIDENCE, "dip_hold", _steelman(tmp_path, True))
    blk = ftv._strategy_block("dip_hold", _series(163, 0, "H"), pending=144)
    assert blk["win_rate_raw_pct"] == 100.0
    assert blk["losses"] == 0
    assert blk["gate"]["gate_met"] is False
    assert any("resolution-biased" in m for m in blk["what_is_missing"])


# ---------------------------------------------------------------------------
# SELF-CONTRADICTION GUARD (added 28-Aug-2026)
#
# Why this exists: outputs/reports/forward_test_verdict.json — the file that decides whether
# real money may ever be deployed — was found asserting BOTH of these at once:
#   what_is_missing[0]        "FALSIFIED — OOS-falsified: a matched RANDOM entry beats this
#                               edge"
#   verdict.deployment_strategy   "dip_hold (only validated edge — Rule #65)"
# gate_met itself was NEVER wrong (the falsification veto already forced it False); only a
# hand-written text label had drifted out of sync with the verdict sitting right next to it in
# the same JSON object. This is mechanically checked from now on: it walks EVERY string in the
# WHOLE built artifact (not just deployment_strategy — a future field could reintroduce the
# same mistake anywhere) and fails if any of them makes an un-negated "validated" claim about a
# strategy that this SAME artifact's own what_is_missing calls FALSIFIED.
# ---------------------------------------------------------------------------
def _walk_strings(obj):
    """Every string value anywhere inside a nested dict/list/tuple structure."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _walk_strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _walk_strings(v)


_VALIDATED_CLAIM_RE = re.compile(r"(.{0,40})\bvalidated\b", re.I)
_NEGATION_RE = re.compile(r"\b(not|never|n't|isn't|cannot|no|false|falsified)\b", re.I)


def _unnegated_validated_claims(text):
    """Every 'validated' in *text* whose preceding ~40 chars carry no negation/falsification
    word — i.e. a POSITIVE claim that something is validated, not a denial of one."""
    return [m.group(0) for m in _VALIDATED_CLAIM_RE.finditer(text)
            if not _NEGATION_RE.search(m.group(1))]


def _falsified_strategy_names(out):
    return {name for name, blk in out["strategies"].items()
            if any("FALSIFIED" in m for m in blk.get("what_is_missing", []))}


def _assert_no_field_validates_a_falsified_strategy(out):
    falsified = _falsified_strategy_names(out)
    if not falsified:
        return
    problems = []
    for s in _walk_strings(out):
        for claim in _unnegated_validated_claims(s):
            if any(name in s for name in falsified):
                problems.append((claim, s))
    assert not problems, (
        "artifact makes a POSITIVE 'validated' claim for a strategy its own what_is_missing "
        f"calls FALSIFIED ({falsified}) — this is the exact 28-Aug-2026 contradiction "
        f"(deployment_strategy vs what_is_missing[0]):\n" +
        "\n".join(f"  {claim!r} inside: {full!r}" for claim, full in problems))


def test_no_field_calls_a_falsified_strategy_validated_synthetic(monkeypatch, tmp_path):
    """Force dip_hold into the FALSIFIED state via a synthetic (deterministic, not live-data-
    dependent) veto, then scan the WHOLE built artifact for the contradiction."""
    dip_series = _series(40, 10, "V")     # 80% win rate — would clear the gate on its own
    short_series = _series(5, 5, "W")
    _install_verdict_fixtures(monkeypatch, dip_series, short_series)
    veto = {"reason": "OOS-falsified: a matched RANDOM entry beats this edge — synthetic",
            "evidence": ["synthetic"]}
    monkeypatch.setattr(ftv, "_falsification_check",
                        lambda name: veto if name == "dip_hold" else None)

    out = ftv.build_verdict()
    assert out["strategies"]["dip_hold"]["gate"]["gate_met"] is False
    assert "dip_hold" in _falsified_strategy_names(out)
    _assert_no_field_validates_a_falsified_strategy(out)


def test_no_field_calls_a_falsified_strategy_validated_on_the_real_artifact():
    """Same guard, but against whatever build_verdict() produces RIGHT NOW from real on-disk
    evidence — proves today's actual artifact (not just a synthetic scenario) is clean."""
    out = ftv.build_verdict()
    _assert_no_field_validates_a_falsified_strategy(out)


def test_the_guard_itself_actually_catches_the_original_bug():
    """The guard must not be a tautology: replay it against the EXACT old hardcoded string and
    confirm it would have failed. Without this, the guard's own correctness is unverified."""
    fake_out = {
        "strategies": {"dip_hold": {"what_is_missing": ["FALSIFIED — random beats this edge"]}},
        "verdict": {"deployment_strategy": "dip_hold (only validated edge — Rule #65)"},
    }
    with pytest.raises(AssertionError):
        _assert_no_field_validates_a_falsified_strategy(fake_out)
