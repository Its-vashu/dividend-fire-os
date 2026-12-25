"""
Security/offline invariant guard (Production hardening): the dashboard must make
NO external front-end call — especially the PRE-AUTH login page, where a password
is typed. Front-end libs are vendored under app/static/vendor/ and served locally.

Regression this locks:
  - a CDN <script> must never (re)appear in login.html or base.html
  - the vendored assets must exist and actually serve over the /static mount

Network-free: only reads template source + serves local static files via TestClient.
"""
import os
import sys
import pathlib

from fastapi.testclient import TestClient

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_TPL = pathlib.Path(_ROOT) / "app" / "templates"
_VENDOR = pathlib.Path(_ROOT) / "app" / "static" / "vendor"

# Any host that would make the browser phone out. login.html is served before auth,
# so an external script there is a supply-chain surface on the password page itself.
_FORBIDDEN_HOSTS = ("cdn.tailwindcss.com", "unpkg.com", "cdn.jsdelivr.net",
                    "cdnjs.cloudflare.com", "ajax.googleapis.com", "//fonts.googleapis.com")

_VENDORED_FILES = ("tailwindcss-play.js", "htmx-1.9.12.min.js")


def _src(name):
    return (_TPL / name).read_text(encoding="utf-8")


def test_login_page_has_no_external_cdn():
    body = _src("login.html")
    for host in _FORBIDDEN_HOSTS:
        assert host not in body, f"login.html must not reference external host {host}"
    assert "/static/vendor/tailwindcss-play.js" in body


def test_base_template_has_no_external_cdn():
    body = _src("base.html")
    for host in _FORBIDDEN_HOSTS:
        assert host not in body, f"base.html must not reference external host {host}"
    assert "/static/vendor/tailwindcss-play.js" in body
    assert "/static/vendor/htmx-1.9.12.min.js" in body


def test_vendored_assets_exist_on_disk():
    for f in _VENDORED_FILES:
        p = _VENDOR / f
        assert p.is_file(), f"missing vendored asset {p}"
        assert p.stat().st_size > 20_000, f"{f} looks truncated ({p.stat().st_size}B)"


def test_vendored_assets_serve_locally():
    os.environ.setdefault("AUTH_ENABLED", "false")
    os.environ.setdefault("SCHEDULER_ENABLED", "false")
    import app.main as m
    c = TestClient(m.app)
    for f in _VENDORED_FILES:
        r = c.get(f"/static/vendor/{f}")
        assert r.status_code == 200, (f, r.status_code)
        assert "javascript" in r.headers.get("content-type", ""), (f, r.headers.get("content-type"))
