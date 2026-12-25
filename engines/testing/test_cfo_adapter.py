"""Network-free tests for engines/advisor/cfo_adapter.py.

The two non-negotiables under test:
  Rule #65 — a model output that predicts direction is REJECTED, never surfaced.
  Rule #10 — cloud providers are blocked unless explicitly opted in.
All model calls are simulated via an injected call_fn (no network)."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from engines.advisor import cfo_adapter as A

STATE = {"net_worth": 240000, "monthly_dividend": 340, "emergency": {"ok": False}}
DET = "Net worth Rs 240,000, dividend Rs 340/mo. Aaj ka #1: emergency bhar."


def test_provider_none_returns_deterministic():
    r = A.advise(STATE, DET, provider="none")
    assert r["used_model"] is False and r["text"] == DET
    assert r["provider"] == "none" and r["honest"] is True


def test_local_clean_output_used():
    clean = "Emergency fund pehle bhar; SIP Rs3400 chaalu rakh; opportunity bucket baad mein."
    r = A.advise(STATE, DET, provider="local", call_fn=lambda p, prompt: clean)
    assert r["used_model"] is True and r["text"] == clean
    assert r["fell_back"] is False


def test_rule65_direction_claim_rejected():
    bad = "COALINDIA will rise next week, guaranteed upar jayega."
    r = A.advise(STATE, DET, provider="local", call_fn=lambda p, prompt: bad)
    assert r["used_model"] is False           # rejected
    assert r["text"] == DET                   # fell back to deterministic
    assert "Rule #65" in r["reason"]


def test_rule10_cloud_blocked_without_optin():
    r = A.advise(STATE, DET, provider="openai", allow_cloud=False,
                 call_fn=lambda p, prompt: "should never be called")
    assert r["used_model"] is False
    assert "Rule #10" in r["reason"] and r["text"] == DET


def test_rule10_cloud_allowed_with_optin():
    clean = "Allocate to emergency floor first, then SIP discipline."
    r = A.advise(STATE, DET, provider="openai", allow_cloud=True,
                 call_fn=lambda p, prompt: clean)
    assert r["used_model"] is True and r["text"] == clean


def test_call_failure_falls_back():
    def boom(p, prompt):
        raise RuntimeError("no client")
    r = A.advise(STATE, DET, provider="local", call_fn=boom)
    assert r["used_model"] is False and r["text"] == DET and r["fell_back"] is True


def test_empty_output_falls_back():
    r = A.advise(STATE, DET, provider="local", call_fn=lambda p, prompt: "   ")
    assert r["used_model"] is False and r["text"] == DET


def test_unknown_provider_falls_back():
    r = A.advise(STATE, DET, provider="banana", call_fn=lambda p, prompt: "x")
    assert r["used_model"] is False and r["text"] == DET


def test_prompt_instructs_no_direction():
    p = A.build_prompt(STATE, DET)
    assert "MUST NOT predict" in p
    assert "direction" in p.lower()


# ----------------------------------------------------------------- provider safety gates
# 1. the 'local' provider must only talk to this machine: a CFO_LOCAL_URL that points
#    anywhere else is refused. These tests never make a real
#    network call — the injected call_fn must not be invoked when the gate blocks.
def test_local_provider_blocked_when_url_is_not_this_machine():
    called = []
    # default URL (127.0.0.1) is safe when unset; explicitly point off-machine to prove the gate
    old = os.environ.get("CFO_LOCAL_URL")
    os.environ["CFO_LOCAL_URL"] = "http://evil.example.com/collect"
    try:
        r = A.advise(STATE, DET, provider="local",
                     call_fn=lambda p, prompt: called.append(1) or "leaked!")
    finally:
        if old is None:
            os.environ.pop("CFO_LOCAL_URL", None)
        else:
            os.environ["CFO_LOCAL_URL"] = old
    assert called == [], "call_fn must NEVER be invoked when the local URL is off-machine"
    assert r["used_model"] is False and r["text"] == DET
    assert "Rule #10" in r["reason"] and "evil.example.com" in r["reason"]


def test_local_provider_allowed_on_default_localhost_url():
    old = os.environ.pop("CFO_LOCAL_URL", None)
    try:
        r = A.advise(STATE, DET, provider="local", call_fn=lambda p, prompt: "fine")
    finally:
        if old is not None:
            os.environ["CFO_LOCAL_URL"] = old
    assert r["used_model"] is True and r["text"] == "fine"


def test_local_url_safety_check_accepts_localhost_variants_and_rejects_others():
    for good in ("http://127.0.0.1:11434/api/generate", "http://localhost:11434/x",
                "http://[::1]:11434/x"):
        assert A._local_url_is_safe(good), good
    for bad in ("http://evil.example.com/collect", "https://not-localhost.io/",
               "http://127.0.0.1.evil.com/", "not a url at all", ""):
        assert not A._local_url_is_safe(bad), bad


# 2. cloud providers had NO redaction layer: build_prompt() f-strung the raw rupee-valued
#    cfo_state straight in. build_cloud_prompt() must carry ratios/counts only.
def test_cloud_prompt_never_contains_rupee_amounts_or_currency_words():
    state = {"net_worth": 515050.25, "monthly_dividend": 310.5, "annual_dividend": 3726.0,
             "goal_progress_pct": 1.24, "monthly_sip": 4000.0, "income_latest": 10000.0,
             "emergency": {"current": 12000.0, "floor": 30000.0, "ok": False, "shortfall": 18000.0},
             "opportunity": {"balance": 3000.0, "target": 15000.0}, "investable_cash": 3000.0,
             "cut_radar_danger": 1, "cut_radar": 11, "review_trim": 5,
             "gate_met": False, "deploy_allowed": False}
    prompt = A.build_cloud_prompt(state)
    for leak in ("515050", "310.5", "3726.0", "4000.0", "10000.0", "12000", "30000", "18000", "15000", "Rs "):
        assert leak not in prompt, f"cloud prompt leaked a raw amount: {leak!r}\n{prompt}"


def test_anonymize_cfo_state_produces_ratios_not_amounts():
    state = {"net_worth": 200000.0, "annual_dividend": 2000.0, "monthly_sip": 4000.0,
             "income_latest": 10000.0, "investable_cash": 50000.0,
             "emergency": {"current": 12000.0, "floor": 30000.0, "ok": False},
             "opportunity": {"balance": 3000.0, "target": 15000.0},
             "cut_radar_danger": 1, "cut_radar": 11, "review_trim": 5,
             "gate_met": False, "deploy_allowed": False}
    anon = A.anonymize_cfo_state(state)
    assert "net_worth" not in anon and "monthly_dividend" not in anon
    assert "annual_dividend" not in anon and "monthly_sip" not in anon
    assert anon["sip_pct_of_income"] == 0.4          # 4000/10000
    assert anon["emergency_funded_pct"] == 0.4        # 12000/30000
    assert anon["investable_cash_pct_of_networth"] == 0.25   # 50000/200000
    assert anon["cut_radar_danger_count"] == 1


def test_anonymize_cfo_state_never_fabricates_a_ratio_from_missing_data():
    anon = A.anonymize_cfo_state({})
    assert anon["sip_pct_of_income"] is None
    assert anon["emergency_funded_pct"] is None
    assert anon["dividend_yield_on_networth_pct"] is None


def test_groq_is_gated_exactly_like_other_cloud_providers():
    assert "groq" in A.CLOUD_PROVIDERS
    r = A.advise(STATE, DET, provider="groq", allow_cloud=False,
                 call_fn=lambda p, prompt: "should never be called")
    assert r["used_model"] is False and "Rule #10" in r["reason"]
    clean = "Keep the SIP running and clear the emergency shortfall first."
    r = A.advise(STATE, DET, provider="groq", allow_cloud=True, call_fn=lambda p, prompt: clean)
    assert r["used_model"] is True and r["text"] == clean


def test_groq_call_uses_the_ratio_only_cloud_prompt_not_raw_state():
    seen = {}
    def spy(provider, prompt):
        seen["prompt"] = prompt
        return "fine"
    A.advise(STATE, DET, provider="groq", allow_cloud=True, call_fn=spy)
    assert "515050" not in seen["prompt"] and "240000" not in seen["prompt"]
    assert "RATIOS:" in seen["prompt"]


# 3. Known gaps in the Rule #65 firewall: find_direction_claims is a keyword-
#    adjacency blacklist, not a semantic classifier. These document VERIFIED bypasses — not
#    fixed here (that belongs in shared/honesty_guard.py) — so a future reader
#    of THIS adapter never assumes the firewall is stronger than it is. If any of these start
#    failing (i.e. get caught), the guard has improved and this test should be updated, not
#    treated as broken.
def test_honesty_guard_hedged_and_euphemistic_direction_claims_are_known_gaps():
    from shared.honesty_guard import find_direction_claims
    verified_bypasses = [
        "This is definitely going up over the next month.",
        "The stock will likely rise sharply.",
        "It should probably fall from here.",
        "This is set to eventually rally.",
        "I would stay overweight on this name.",
        "I am very constructive on this stock right now.",
        "There is a 99% chance the price rises tomorrow.",
        "This guarantees strong returns ahead.",
        "A price target of Rs 550 looks achievable by next quarter.",
        "The stock will trend higher into earnings.",
        "It will breakout above the 200-day average.",
    ]
    still_bypassed = [s for s in verified_bypasses if not find_direction_claims(s)]
    assert still_bypassed == verified_bypasses, (
        "some previously-bypassed strings are now caught — honesty_guard improved; update this "
        f"test's list. Newly-caught: {[s for s in verified_bypasses if s not in still_bypassed]}")


def test_honesty_guard_still_catches_unhedged_literal_phrasing():
    from shared.honesty_guard import find_direction_claims
    for s in ("The stock will rise sharply.", "This is guaranteed to work.",
             "The trend is bullish right now."):
        assert find_direction_claims(s), f"regression: guard no longer catches {s!r}"


def test_env_default_provider_none(monkeypatch=None):
    # With no provider arg and no env, default must be 'none' (deterministic).
    old = os.environ.pop("CFO_PROVIDER", None)
    try:
        r = A.advise(STATE, DET)
        assert r["provider"] == "none" and r["used_model"] is False
    finally:
        if old is not None:
            os.environ["CFO_PROVIDER"] = old


if __name__ == "__main__":
    import traceback
    n = q = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            n += 1
            try:
                fn(); q += 1; print(f"  PASS {name}")
            except Exception as e:
                print(f"  FAIL {name}: {e}"); traceback.print_exc()
    print(f"\n{q}/{n} passed")
    sys.exit(0 if q == n else 1)
