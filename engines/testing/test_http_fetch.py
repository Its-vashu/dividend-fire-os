"""
D2 — the HTTP READ boundary (`shared.http_fetch`). Fully OFFLINE and deterministic: the
session is monkeypatched, so no socket is opened and no sleep is actually taken.

What is pinned here is the contract the KPI feeds depend on:
  * never raises, returns None on ANY failure;
  * NO cache — a failure after a success returns None, never the earlier body;
  * a truncated/undecodable body is NOT returned as if it were the whole thing;
  * retries are bounded (<= MAX_RETRIES) with growing backoff, and a deliberate refusal
    (403/404) is never retried — hammering NSE hardens the block.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import pytest

from shared import http_fetch as hf


# ----------------------------------------------------------------- fakes (no network)
class _Resp:
    def __init__(self, status=200, body="", body_exc=None):
        self.status_code = status
        self._body = body
        self._body_exc = body_exc

    @property
    def text(self):
        if self._body_exc is not None:
            raise self._body_exc          # requests raises this on a truncated body
        return self._body


class _Session:
    """Replays a scripted list of responses/exceptions and records every call."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []                   # [(url, timeout, params)]
        self.closed = False
        self.headers = {}

    def get(self, url, timeout=None, params=None):
        self.calls.append((url, timeout, params))
        item = self.script.pop(0) if self.script else _Resp(200, "tail")
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


def _patch(monkeypatch, script):
    """Install a scripted session + a no-op sleep. Returns (session, sleeps)."""
    sess = _Session(script)
    seen_headers = {}

    def _open(headers):
        seen_headers.update(headers)
        sess.headers = dict(headers)
        return sess

    sleeps = []
    monkeypatch.setattr(hf, "_open_session", _open)
    monkeypatch.setattr(hf, "_sleep", lambda s: sleeps.append(s))
    return sess, sleeps


URL = "https://example.invalid/feed.txt"


# ----------------------------------------------------------------- happy path
def test_get_text_returns_full_body(monkeypatch):
    sess, sleeps = _patch(monkeypatch, [_Resp(200, "line1\nline2\n")])
    assert hf.get_text(URL, timeout=7, retries=1) == "line1\nline2\n"
    assert len(sess.calls) == 1
    assert sess.calls[0][1] == 7               # timeout is ALWAYS explicit
    assert sleeps == []                        # no backoff on a first-try success
    assert sess.closed is True                 # socket released


def test_headers_merge_caller_wins(monkeypatch):
    sess, _ = _patch(monkeypatch, [_Resp(200, "ok")])
    hf.get_text(URL, headers={"User-Agent": "portfoliosync/1.0", "Referer": "https://x/"})
    assert sess.headers["User-Agent"] == "portfoliosync/1.0"   # caller overrides default
    assert sess.headers["Referer"] == "https://x/"
    assert "Accept-Language" in sess.headers                   # default still applied


def test_params_are_passed_through(monkeypatch):
    sess, _ = _patch(monkeypatch, [_Resp(200, "ok")])
    hf.get_text(URL, params={"from": "01-01-2026"})
    assert sess.calls[0][2] == {"from": "01-01-2026"}


# ----------------------------------------------------------------- failure -> None
@pytest.mark.parametrize("script,label", [
    ([_Resp(404, "nope")], "404"),
    ([_Resp(403, "blocked")], "403"),
    ([_Resp(200, "")], "empty body"),
    ([RuntimeError("dns")], "transport error"),
])
def test_failures_return_none_and_never_raise(monkeypatch, script, label):
    _patch(monkeypatch, script * 3)
    assert hf.get_text(URL, retries=1) is None, label


def test_truncated_body_is_never_returned_partially(monkeypatch):
    """requests raises while decoding a truncated body -> that is NO DATA, not a prefix."""
    sess, _ = _patch(monkeypatch, [_Resp(200, "half", body_exc=OSError("incomplete read")),
                                   _Resp(200, "half", body_exc=OSError("incomplete read"))])
    assert hf.get_text(URL, retries=1) is None
    assert len(sess.calls) == 2                # a body error IS retried, but never used


def test_missing_requests_returns_none(monkeypatch):
    monkeypatch.setattr(hf, "_open_session", lambda headers: None)
    assert hf.get_text(URL) is None
    assert hf.get_json(URL) is None


# ----------------------------------------------------------------- retry policy
def test_transient_error_then_success(monkeypatch):
    sess, sleeps = _patch(monkeypatch, [TimeoutError("t"), _Resp(200, "recovered")])
    assert hf.get_text(URL, retries=1) == "recovered"
    assert len(sess.calls) == 2
    assert len(sleeps) == 1 and sleeps[0] >= hf.BACKOFF_BASE     # backed off before retry


def test_retry_5xx_but_not_4xx(monkeypatch):
    sess, _ = _patch(monkeypatch, [_Resp(503, "busy"), _Resp(200, "later")])
    assert hf.get_text(URL, retries=1) == "later"
    assert len(sess.calls) == 2

    sess2, _ = _patch(monkeypatch, [_Resp(403, "blocked"), _Resp(200, "never reached")])
    assert hf.get_text(URL, retries=2) is None
    assert len(sess2.calls) == 1               # a refusal is NOT hammered (IP-block risk)


def test_retries_are_clamped_to_max(monkeypatch):
    sess, sleeps = _patch(monkeypatch, [RuntimeError("x")] * 20)
    assert hf.get_text(URL, retries=99) is None
    assert len(sess.calls) == hf.MAX_RETRIES + 1      # hard cap, ignores the caller's 99
    assert len(sleeps) == hf.MAX_RETRIES


def test_retries_zero_means_one_attempt(monkeypatch):
    sess, sleeps = _patch(monkeypatch, [RuntimeError("x")] * 3)
    assert hf.get_text(URL, retries=0) is None
    assert len(sess.calls) == 1 and sleeps == []


def test_backoff_grows_and_is_jittered(monkeypatch):
    sess, sleeps = _patch(monkeypatch, [RuntimeError("x")] * 5)
    hf.get_text(URL, retries=2)
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]
    for i, s in enumerate(sleeps, start=1):
        base = hf.BACKOFF_BASE * (2 ** (i - 1))
        assert base <= s <= base + hf.BACKOFF_JITTER


# ----------------------------------------------------------------- cookie warm-up (NSE)
def test_warmup_urls_run_first_and_their_failure_is_ignored(monkeypatch):
    sess, _ = _patch(monkeypatch, [RuntimeError("warmup down"), _Resp(200, "{}")])
    assert hf.get_text(URL, warmup_urls=("https://home.invalid/",)) == "{}"
    assert sess.calls[0][0] == "https://home.invalid/"
    assert sess.calls[1][0] == URL


# ----------------------------------------------------------------- no cache, ever
def test_no_cache_a_failure_after_a_success_returns_none(monkeypatch):
    _patch(monkeypatch, [_Resp(200, "fresh")])
    assert hf.get_text(URL, retries=0) == "fresh"
    _patch(monkeypatch, [_Resp(500, "down")])
    assert hf.get_text(URL, retries=0) is None      # never replays the earlier body


# ----------------------------------------------------------------- get_json
def test_get_json_parses(monkeypatch):
    _patch(monkeypatch, [_Resp(200, '[{"category":"FII","netValue":-4566.03}]')])
    data = hf.get_json(URL, retries=0)
    assert data == [{"category": "FII", "netValue": -4566.03}]


def test_get_json_bad_body_is_none(monkeypatch):
    _patch(monkeypatch, [_Resp(200, "<html>Access Denied</html>")])
    assert hf.get_json(URL, retries=0) is None


def test_get_json_rejects_non_finite_constants(monkeypatch):
    """NaN/Infinity are not valid JSON; the A1 write gate rejects them, so does this."""
    for body in ('{"net": NaN}', '{"net": Infinity}', '{"net": -Infinity}'):
        _patch(monkeypatch, [_Resp(200, body)])
        assert hf.get_json(URL, retries=0) is None


def test_get_json_sets_json_accept_but_caller_still_wins(monkeypatch):
    sess, _ = _patch(monkeypatch, [_Resp(200, "{}")])
    hf.get_json(URL, retries=0)
    assert sess.headers["Accept"] == hf.JSON_ACCEPT["Accept"]

    sess2, _ = _patch(monkeypatch, [_Resp(200, "{}")])
    hf.get_json(URL, retries=0, headers={"Accept": "text/csv"})
    assert sess2.headers["Accept"] == "text/csv"
