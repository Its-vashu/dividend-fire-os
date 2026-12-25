"""
CFO ADAPTER — the MODEL-AGNOSTIC skin over the deterministic CFO core (architecture 7.3).

CONTRACT:  advise(cfo_state, deterministic_text, provider=...) -> dict
  The SYSTEM carries the intelligence (cfo_core + canonical data); the LLM is a swappable
  reasoning layer. The same code works with a cloud model, a free/local model, or NO
  model at all.

PROVIDERS (env CFO_PROVIDER, default "none"):
  none      -> return the deterministic cfo_core text verbatim (NO AI; always works).
  local     -> a local model (e.g. Ollama). PRIVACY-OK ONLY because CFO_LOCAL_URL is now
               VERIFIED to resolve to this machine before any request is built (see
               _local_url_is_safe) — full cfo_state + deterministic_text go in the prompt.
  openai|gemini|anthropic|groq -> cloud. PRIVACY-GATED: refused unless CFO_ALLOW_CLOUD=1
                             (Rule #10 — financial data must not leave to a cloud model
                             without explicit opt-in). Falls back to deterministic if blocked.
                             The prompt sent is build_cloud_prompt()'s RATIO-ONLY anonymised
                             state — never the raw rupee amounts in cfo_state/deterministic_text.

TWO PRIVACY GATES:
  1. "local" is checked: _local_url_is_safe() must confirm CFO_LOCAL_URL resolves to
     127.0.0.1/localhost/::1 before any request is built; otherwise it fails loudly and falls
     back to the deterministic brief.
  2. Cloud providers get build_cloud_prompt()'s redacted output, never the raw cfo_state:
     ratios and counts only (e.g. "sip_pct_of_income": 0.25), never a rupee figure, never a
     stock symbol, never a date.

NON-NEGOTIABLE GUARANTEES:
  * Rule #65 firewall: EVERY model output is run through honesty_guard.find_direction_claims.
    If the model predicts a direction ("X will rise / upar jayega / guaranteed"), its output
    is REJECTED and we fall back to the deterministic brief. A model can never make this
    system emit a market-direction prediction. HONEST CAVEAT: this guard
    is a keyword-adjacency blacklist, not a semantic classifier. It catches unhedged,
    literal phrasing ("will rise") and misses almost any natural hedge ("will likely rise",
    "definitely going up", "stay overweight"). Treated here as a floor, not a guarantee.
    Known bypass strings are listed in engines/testing/test_cfo_adapter.py.
  * Rule #10 privacy: cloud providers blocked unless explicitly allowed; local providers
    blocked unless the URL genuinely resolves to this machine.
  * Graceful degrade: any failure/empty/blocked -> deterministic text. It NEVER dies, never
    shows an error page. Losing AI access loses eloquence, not function.

Pure-stdlib + injectable call_fn -> fully unit-testable with no network (CI default = none).
"""
from __future__ import annotations

import os
import sys
import urllib.parse

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from shared.honesty_guard import find_direction_claims

# NEVER use Gemini free-tier: Google trains on submitted content there and human reviewers may
# read it, with no India exemption (only EEA/UK/Switzerland are exempt) — verified directly
# against ai.google.dev/gemini-api/terms, 28-Aug-2026. "gemini" stays in CLOUD_PROVIDERS (the
# CFO_ALLOW_CLOUD gate must still cover it if ever configured) but must never be the default and
# should not be selected without re-reading that page for changes.
CLOUD_PROVIDERS = {"openai", "gemini", "anthropic", "groq"}
LOCAL_PROVIDERS = {"local"}
KNOWN_PROVIDERS = {"none"} | LOCAL_PROVIDERS | CLOUD_PROVIDERS

DEFAULT_LOCAL_URL = "http://127.0.0.1:11434/api/generate"
_LOCALHOST_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _local_url_is_safe(url: str) -> bool:
    """True only if *url* resolves to THIS machine.

    CFO_LOCAL_URL is user-configurable, so without this check nothing would verify that it
    actually points at localhost — a misconfigured or malicious value would silently POST the
    complete financial state (net worth, dividends, SIP, emergency fund) to an arbitrary host
    on every /cockpit render, with NO opt-in gate at all (unlike cloud, which needs
    CFO_ALLOW_CLOUD=1). "local" is only privacy-safe if the data provably never leaves the
    machine — this makes that provable rather than assumed."""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in _LOCALHOST_HOSTS


def _result(provider, text, used_model, reason, fell_back=False):
    return {
        "provider": provider,
        "used_model": bool(used_model),
        "fell_back": bool(fell_back),
        "text": text,
        "reason": reason,
        "honest": True,  # output is either deterministic or direction-claim-screened
    }


def build_prompt(cfo_state: dict, deterministic_text: str) -> str:
    """The FULL-DETAIL prompt — real rupee amounts, the real deterministic brief text.

    LOCAL-ONLY. This must never be sent to a cloud provider (use build_cloud_prompt for those)
    — it is safe only because _local_url_is_safe() has already confirmed the request stays on
    this machine. It hard-instructs the model to NEVER predict price/direction (Rule #65); the
    honesty_guard is the backstop if it ignores this — but the instruction reduces rejections.
    """
    return (
        "You are a careful personal CFO for a small Indian retail investor (goal: Rs 25,000/"
        "month dividend income). Advise ONLY on cashflow, allocation, emergency fund, SIP, "
        "tax timing and discipline. You MUST NOT predict any stock's price or direction, use "
        "words like 'will rise/fall/rally/guaranteed/bullish/bearish', or imply market timing "
        "(it is banned and your output will be rejected). Be concrete and brief.\n\n"
        f"STRUCTURED STATE:\n{cfo_state}\n\n"
        f"DETERMINISTIC BASELINE BRIEF (improve its wording, keep its facts):\n{deterministic_text}\n"
    )


def _safe_ratio(numerator, denominator):
    """PURE. n/d rounded to 4dp, or None if either value is missing/non-numeric or d is 0 —
    never fabricates a ratio from absent data (Rule #30)."""
    try:
        n, d = float(numerator), float(denominator)
    except (TypeError, ValueError):
        return None
    return round(n / d, 4) if d else None


def anonymize_cfo_state(cfo_state: dict) -> dict:
    """Strip every rupee amount out of cfo_state, replacing money with RATIOS and plain counts.

    Without it, setting CFO_ALLOW_CLOUD=1 would ship the owner's full financial state to a
    vendor. This is the redaction layer. No net worth, no dividend/SIP/emergency
    rupee figures, no stock symbols (cfo_state never carried any — the flags are portfolio-level
    aggregates) and no dates — only what FRACTION of what, so a cloud vendor can see the shape
    of the situation without ever learning how much money this specific person has. Pure: same
    input always produces the same output, no network, no side effects.
    """
    s = cfo_state or {}
    em = s.get("emergency") or {}
    opp = s.get("opportunity") or {}
    return {
        "goal_progress_pct": s.get("goal_progress_pct"),
        "emergency_funded_pct": _safe_ratio(em.get("current"), em.get("floor")),
        "emergency_ok": em.get("ok"),
        "opportunity_filled_pct": _safe_ratio(opp.get("balance"), opp.get("target")),
        "investable_cash_pct_of_networth": _safe_ratio(s.get("investable_cash"), s.get("net_worth")),
        "sip_pct_of_income": _safe_ratio(s.get("monthly_sip"), s.get("income_latest")),
        "dividend_yield_on_networth_pct": _safe_ratio(s.get("annual_dividend"), s.get("net_worth")),
        "cut_radar_danger_count": s.get("cut_radar_danger", 0),
        "cut_radar_count": s.get("cut_radar", 0),
        "review_trim_count": s.get("review_trim", 0),
        "gate_met": bool(s.get("gate_met", False)),
        "deploy_allowed": bool(s.get("deploy_allowed", False)),
    }


def build_cloud_prompt(cfo_state: dict) -> str:
    """The prompt sent to a CLOUD provider — RATIOS AND COUNTS ONLY.

    Deliberately does NOT reuse build_prompt() or pass deterministic_text (which spells out
    real rupee amounts, e.g. "Emergency fund Rs 12000/30000"). No currency amount, no stock
    symbol, no date, no identifying detail reaches a cloud model through this path — only the
    anonymised ratios from anonymize_cfo_state(). This is the exact string that leaves the
    machine when a cloud provider is configured and CFO_ALLOW_CLOUD=1.
    """
    anon = anonymize_cfo_state(cfo_state)
    return (
        "You are a careful personal finance assistant. You are given ONLY ratios and counts — "
        "no currency amounts, no stock names, no dates, nothing that identifies who this is. "
        "Advise ONLY on cashflow discipline, allocation priority, and emergency-fund/SIP "
        "sequencing, in general terms appropriate to these ratios. You MUST NOT predict any "
        "price or market direction, use words like 'will rise/fall/rally/guaranteed/bullish/"
        "bearish', or imply market timing (it is banned and your output will be rejected). "
        "Be concrete and brief, in plain English.\n\n"
        f"RATIOS:\n{anon}\n"
    )


def _default_call(provider: str, prompt: str) -> str:
    """Real provider dispatch. Raises if the provider/client/key is unavailable, so the
    adapter falls back to deterministic. NO fabricated output — if we can't truly reach a
    model, we don't pretend to. (Network code intentionally minimal; default path is 'none'.)
    By the time this runs, advise() has already verified the local URL is this machine, or the
    cloud opt-in + ratio-only prompt — this function only does the actual I/O."""
    if provider == "local":
        # Local model via Ollama HTTP. host is re-validated here too (defence in depth) even
        # though advise() already checked it — this function must never trust its caller alone.
        import json
        import urllib.request
        host = os.getenv("CFO_LOCAL_URL", DEFAULT_LOCAL_URL)
        if not _local_url_is_safe(host):
            raise RuntimeError(f"CFO_LOCAL_URL {host!r} is not this machine — refusing")
        model = os.getenv("CFO_LOCAL_MODEL", "llama3")
        body = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
        req = urllib.request.Request(host, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:  # localhost only, verified above
            return json.loads(r.read().decode()).get("response", "")
    if provider == "groq":
        # Groq's OpenAI-compatible chat-completions endpoint (console.groq.com/docs).
        # Verified 28-Aug-2026 against Groq's own Services Agreement + "Your Data in GroqCloud"
        # page: no training on submitted data, no default retention beyond a ~30-day
        # error/abuse-investigation window. Requires the user's OWN key (GROQ_API_KEY) — never
        # bundled.
        import json
        import urllib.request
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise RuntimeError("GROQ_API_KEY not set")
        model = os.getenv("CFO_GROQ_MODEL", "llama-3.1-8b-instant")
        body = json.dumps({"model": model, "temperature": 0.2,
                           "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions", data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        return ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    # openai/gemini/anthropic: require the user's own SDK + key. We do not bundle keys, and
    # per ai.google.dev/gemini-api/terms (checked 28-Aug-2026), Gemini's FREE tier
    # trains on submitted content with no India exemption — never wire that path as a default.
    raise RuntimeError(f"provider '{provider}' not configured in this environment")


def advise(cfo_state: dict, deterministic_text: str, provider: str = None,
           allow_cloud: bool = None, call_fn=None) -> dict:
    """Return a CFO advice dict. Falls back to the deterministic brief on any problem."""
    provider = (provider or os.getenv("CFO_PROVIDER", "none") or "none").lower().strip()
    if provider not in KNOWN_PROVIDERS:
        return _result("none", deterministic_text, False,
                       f"unknown provider '{provider}' — using deterministic CFO core", fell_back=True)

    # No-AI path (default) — the durable core.
    if provider == "none":
        return _result("none", deterministic_text, False, "deterministic CFO core (no AI)")

    # Rule #10 privacy gate for cloud providers.
    if allow_cloud is None:
        allow_cloud = os.getenv("CFO_ALLOW_CLOUD") == "1"
    if provider in CLOUD_PROVIDERS and not allow_cloud:
        return _result("none", deterministic_text, False,
                       f"cloud provider '{provider}' BLOCKED (Rule #10) — financial data stays "
                       f"local; set CFO_ALLOW_CLOUD=1 to opt in. Using deterministic.",
                       fell_back=True)

    # Rule #10 privacy gate for the 'local' provider: CFO_LOCAL_URL must genuinely be this
    # machine, checked BEFORE any prompt is built or any call attempted — not attempt-then-
    # catch (see module docstring).
    if provider == "local":
        local_url = os.getenv("CFO_LOCAL_URL", DEFAULT_LOCAL_URL)
        if not _local_url_is_safe(local_url):
            return _result("none", deterministic_text, False,
                           f"local provider BLOCKED (Rule #10) — CFO_LOCAL_URL {local_url!r} "
                           "does not resolve to this machine; refusing to send financial data "
                           "off-host. Using deterministic.", fell_back=True)

    # Cloud providers get the RATIO-ONLY prompt (no rupee amounts leave the machine); local
    # gets the full-detail prompt, safe only because the URL gate above just confirmed it
    # never leaves this machine.
    prompt = build_cloud_prompt(cfo_state) if provider in CLOUD_PROVIDERS \
        else build_prompt(cfo_state, deterministic_text)
    fn = call_fn or _default_call
    try:
        raw = fn(provider, prompt)
    except Exception as e:  # any failure -> deterministic
        return _result("none", deterministic_text, False,
                       f"{provider} call failed ({type(e).__name__}) — using deterministic", fell_back=True)

    if not raw or not str(raw).strip():
        return _result("none", deterministic_text, False,
                       f"{provider} returned empty — using deterministic", fell_back=True)

    raw = str(raw).strip()
    # Rule #65 firewall — reject any model output that predicts direction.
    hits = find_direction_claims(raw)
    if hits:
        return _result("none", deterministic_text, False,
                       f"{provider} output REJECTED (Rule #65 direction claim: {hits[:1]}) — "
                       "using deterministic", fell_back=True)

    return _result(provider, raw, True,
                   f"{provider} reasoning over CFO state (honesty-guarded, privacy-respected)")


if __name__ == "__main__":
    # Demo: default provider 'none' returns the deterministic brief.
    import sys
    _ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    from engines.advisor.cfo_core import build, deterministic_text as _dt
    cfo = build(write=False)
    res = advise(cfo["cfo_state"], _dt(cfo))
    print(f"provider={res['provider']} used_model={res['used_model']} fell_back={res['fell_back']}")
    print(res["reason"])
    print("-" * 60)
    print(res["text"][:600])
