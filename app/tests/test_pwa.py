"""
PWA guard (home-screen installability): manifest, icons, service worker.

FOUR THINGS LOCKED HERE:
  1. The manifest is served, is valid JSON, and carries the fields Android needs to install.
  2. The icon files on disk are real PNGs at the exact sizes the manifest claims.
  3. The service worker + registration script are served with the right content type.
  4. MOST IMPORTANT: the service worker's fetch handler, run for REAL under Node (not a
     regex on the source), never intercepts an HTML page route or an /api response — only
     GET requests under /static/. This app shows money numbers; a cache that served a stale
     portfolio page as if it were live would be worse than no PWA at all (Rule #1/#65).

All of this must be reachable WITHOUT a session (Android fetches manifest/icons/sw before
login), so the auth-gate tests here run with AUTH_ENABLED=True — the realistic case — not
the test-default AUTH_ENABLED=False, which would prove nothing about the gate.

Run:
    pytest app/tests/test_pwa.py -q
"""
import io
import json
import os
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from PIL import Image

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_STATIC = os.path.join(_ROOT, "app", "static")
_MANIFEST = os.path.join(_STATIC, "manifest.json")
_SW = os.path.join(_STATIC, "sw.js")
_REGISTER = os.path.join(_STATIC, "register-sw.js")
_ICONS_DIR = os.path.join(_STATIC, "icons")


@pytest.fixture
def client_no_auth():
    """The default posture other app tests use: auth disabled, so this alone cannot prove
    the assets are reachable pre-login — see client_authed below for that proof."""
    os.environ.setdefault("AUTH_ENABLED", "false")
    os.environ.setdefault("SCHEDULER_ENABLED", "false")
    import app.main as m
    return TestClient(m.app)


@pytest.fixture
def client_authed(monkeypatch):
    """AUTH_ENABLED forced True + a FRESH, unauthenticated client — the realistic case a
    phone is in when it fetches the manifest before the owner has ever logged in."""
    os.environ.setdefault("SCHEDULER_ENABLED", "false")
    import app.main as m
    monkeypatch.setattr(m, "AUTH_ENABLED", True)
    return TestClient(m.app)


# --------------------------------------------------------------- 1. the manifest

def test_manifest_file_is_valid_json_with_the_fields_android_needs():
    with open(_MANIFEST, encoding="utf-8") as f:
        m = json.load(f)
    assert m["name"] and m["short_name"]
    assert m["start_url"] == "/cockpit"
    assert m["display"] == "standalone"
    assert m["background_color"].startswith("#")
    assert m["theme_color"].startswith("#")
    sizes = {ic["sizes"] for ic in m["icons"]}
    assert "192x192" in sizes and "512x512" in sizes
    assert any(ic.get("purpose") == "maskable" for ic in m["icons"]), \
        "no maskable icon declared — Android will letterbox the 'any' icon on adaptive launchers"


def test_manifest_is_served_over_http(client_no_auth):
    r = client_no_auth.get("/static/manifest.json")
    assert r.status_code == 200
    body = r.json()
    assert body["short_name"] == "Dividend FIRE"


def test_manifest_is_reachable_with_no_session_even_when_auth_is_on(client_authed):
    """The actual requirement: Android fetches this BEFORE the owner has logged in."""
    r = client_authed.get("/static/manifest.json", follow_redirects=False)
    assert r.status_code == 200, f"manifest was gated behind login: {r.status_code}"


def test_a_real_page_route_DOES_redirect_to_login_when_unauthenticated(client_authed):
    """Contrast case: proves AUTH_ENABLED=True is actually gating something in this test,
    so the manifest/icon/sw 200s above are proof of a real exemption, not of a no-op gate."""
    r = client_authed.get("/cockpit", follow_redirects=False)
    assert r.status_code in (302, 303) and "/login" in r.headers.get("location", "")


def test_static_prefix_is_declared_public_in_the_auth_gate():
    """Structural guard: if a future edit removes '/static' from _PUBLIC_PREFIXES, every
    test above would still catch it — this just names the exact place to look first."""
    import app.main as m
    assert "/static" in m._PUBLIC_PREFIXES


# --------------------------------------------------------------- 2. the icons

@pytest.mark.parametrize("fname,expected_px", [
    ("icon-192.png", 192),
    ("icon-512.png", 512),
    ("icon-maskable-512.png", 512),
])
def test_icon_exists_and_is_the_exact_size_it_claims(fname, expected_px):
    path = os.path.join(_ICONS_DIR, fname)
    assert os.path.isfile(path), f"missing icon {path}"
    with Image.open(path) as im:
        assert im.size == (expected_px, expected_px), f"{fname} is {im.size}, not {expected_px}sq"
        assert im.mode in ("RGBA", "RGB")
    assert os.path.getsize(path) > 200, f"{fname} looks empty/truncated"


def test_icons_referenced_by_the_manifest_all_exist_on_disk():
    with open(_MANIFEST, encoding="utf-8") as f:
        m = json.load(f)
    for ic in m["icons"]:
        rel = ic["src"].lstrip("/")
        assert rel.startswith("static/")
        assert os.path.isfile(os.path.join(_ROOT, "app", rel)), f"manifest points at missing {rel}"


def test_icons_serve_over_http(client_no_auth):
    r = client_no_auth.get("/static/icons/icon-512.png")
    assert r.status_code == 200
    assert r.headers.get("content-type", "").startswith("image/")
    assert len(r.content) > 200


# --------------------------------------------------------------- 3. service worker + registration served

def test_service_worker_is_served_with_a_javascript_content_type(client_no_auth):
    r = client_no_auth.get("/static/sw.js")
    assert r.status_code == 200
    ct = r.headers.get("content-type", "")
    assert "javascript" in ct, f"sw.js served as {ct!r} — browsers require a JS MIME type"


def test_service_worker_reachable_with_no_session(client_authed):
    r = client_authed.get("/static/sw.js", follow_redirects=False)
    assert r.status_code == 200


def test_register_script_is_served(client_no_auth):
    r = client_no_auth.get("/static/register-sw.js")
    assert r.status_code == 200
    assert "javascript" in r.headers.get("content-type", "")
    assert "serviceWorker" in r.text


# --------------------------------------------------------------- 4. base.html wiring

def test_base_html_links_the_manifest_and_registers_the_worker():
    body = open(os.path.join(_ROOT, "app", "templates", "base.html"), encoding="utf-8").read()
    assert 'rel="manifest" href="/static/manifest.json"' in body
    assert 'name="theme-color" content="#0f172a"' in body
    assert '/static/register-sw.js' in body
    # register-sw.js must be an external <script src=...>, never inlined — inlining it would
    # make registration depend on the CSP script-src policy, which may be tightened later.
    assert "navigator.serviceWorker.register" not in body, \
        "SW registration must live in the external register-sw.js, not inline in base.html"


# --------------------------------------------------------------- 5. THE service worker's real behaviour

_HARNESS = r"""
// Generated at test time — loads the REAL sw.js under Node and dispatches synthetic
// fetch events at it, recording whether respondWith()/cache.put() were ever invoked for
// each URL. This proves runtime behaviour, not just source-code shape.
const fs = require('fs');
const SW_PATH = process.argv[2];

const listeners = {};
globalThis.self = {
  addEventListener: (type, cb) => { listeners[type] = cb; },
  skipWaiting: () => {},
  clients: { claim: () => {} },
  location: { origin: 'http://127.0.0.1:8001' },
};

let putCalls = [];
const fakeCache = {
  put: (req, res) => { putCalls.push(typeof req === 'string' ? req : req.url); return Promise.resolve(); },
  match: () => Promise.resolve(undefined),
};
globalThis.caches = {
  open: () => Promise.resolve(fakeCache),
  keys: () => Promise.resolve([]),
  delete: () => Promise.resolve(true),
};
globalThis.fetch = (req) => Promise.resolve({
  ok: true, status: 200, clone: () => ({ _cloned: true }),
});

eval(fs.readFileSync(SW_PATH, 'utf8'));

async function dispatch(url, method) {
  let respondWithCalled = false;
  let respondWithPromise = null;
  listeners['fetch']({
    request: { url, method: method || 'GET' },
    respondWith: (p) => { respondWithCalled = true; respondWithPromise = p; },
  });
  if (respondWithPromise) { try { await respondWithPromise; } catch (e) {} }
  return respondWithCalled;
}

const cases = [
  ['http://127.0.0.1:8001/cockpit', 'GET'],
  ['http://127.0.0.1:8001/portfolio', 'GET'],
  ['http://127.0.0.1:8001/api/holdings', 'GET'],
  ['http://127.0.0.1:8001/api/networth', 'POST'],
  ['http://127.0.0.1:8001/static/app.css', 'GET'],
  ['http://127.0.0.1:8001/static/vendor/htmx-1.9.12.min.js', 'GET'],
  ['http://127.0.0.1:8001/static/icons/icon-512.png', 'GET'],
  ['http://127.0.0.1:8001/static/manifest.json', 'GET'],
  ['http://127.0.0.1:8001/static/sw.js', 'GET'],
  ['http://127.0.0.1:8001/static/app.css', 'POST'],
  ['https://evil.example/static/app.css', 'GET'],
];

(async () => {
  const out = [];
  for (const [url, method] of cases) {
    putCalls = [];
    const called = await dispatch(url, method);
    out.push({ url, method, respondWithCalled: called, cachedAfter: putCalls.slice() });
  }
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def sw_fetch_results(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("node not available on this machine — cannot execute sw.js for real")
    tmp = tmp_path_factory.mktemp("sw_harness")
    harness_path = tmp / "harness.js"
    harness_path.write_text(_HARNESS, encoding="utf-8")
    proc = subprocess.run(
        ["node", str(harness_path), _SW],
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 0, f"sw.js harness crashed:\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    rows = json.loads(proc.stdout)
    return {(r["url"], r["method"]): r for r in rows}


@pytest.mark.parametrize("url,method", [
    ("http://127.0.0.1:8001/cockpit", "GET"),
    ("http://127.0.0.1:8001/portfolio", "GET"),
])
def test_sw_never_intercepts_a_page_route(sw_fetch_results, url, method):
    row = sw_fetch_results[(url, method)]
    assert row["respondWithCalled"] is False, \
        f"service worker intercepted a PAGE route {url} — it could serve a stale money page"
    assert row["cachedAfter"] == []


@pytest.mark.parametrize("url,method", [
    ("http://127.0.0.1:8001/api/holdings", "GET"),
    ("http://127.0.0.1:8001/api/networth", "POST"),
])
def test_sw_never_intercepts_an_api_response(sw_fetch_results, url, method):
    row = sw_fetch_results[(url, method)]
    assert row["respondWithCalled"] is False, \
        f"service worker intercepted an API route {url} — it could serve a stale rupee figure"
    assert row["cachedAfter"] == []


def test_sw_never_caches_the_manifest_or_itself(sw_fetch_results):
    for url in ("http://127.0.0.1:8001/static/manifest.json", "http://127.0.0.1:8001/static/sw.js"):
        row = sw_fetch_results[(url, "GET")]
        assert row["respondWithCalled"] is False, f"{url} should bypass the SW cache entirely"


def test_sw_never_intercepts_cross_origin_or_non_get(sw_fetch_results):
    row = sw_fetch_results[("https://evil.example/static/app.css", "GET")]
    assert row["respondWithCalled"] is False, "cross-origin request must never be intercepted"
    row = sw_fetch_results[("http://127.0.0.1:8001/static/app.css", "POST")]
    assert row["respondWithCalled"] is False, "a POST must never be served from cache"


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8001/static/app.css",
    "http://127.0.0.1:8001/static/vendor/htmx-1.9.12.min.js",
    "http://127.0.0.1:8001/static/icons/icon-512.png",
])
def test_sw_DOES_cache_genuine_static_assets(sw_fetch_results, url):
    """The positive case: proves the guard isn't so broad it disables caching entirely."""
    row = sw_fetch_results[(url, "GET")]
    assert row["respondWithCalled"] is True, f"expected the SW to handle static asset {url}"
    assert row["cachedAfter"] == [url], f"static asset was not cached: {row}"
