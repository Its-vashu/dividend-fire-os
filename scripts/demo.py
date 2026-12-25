"""
Start the dashboard with made-up data:

    python scripts/demo.py            (or: make demo)

The demo runs in its own temporary folder: the code is copied there, made-up money files are
written there and the engines run there. Your own holdings.json, outputs/ and settings are not
read or changed, and the folder is removed when you stop the demo with Ctrl+C.

It needs no internet. Prices and dividends come from the invented companies in demo/market.py.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"

CODE = ("app", "engines", "shared", "scripts", "demo", "alembic", "alembic.ini",
        ".github/workflows/autonomous_daily.yml")

# Measured research results that ship with the project. Some pages show them.
RESULTS = ("dip_clusterrobust", "dip_hold_oos", "dip_steelman", "forward_test_verdict",
           "oneday_pop_probe", "walkforward_results")

# Only these pass from your shell to the demo, so a real token or database address set there is
# never used by it.
KEEP_ENV = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
            "COMSPEC", "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "LD_LIBRARY_PATH",
            "DYLD_LIBRARY_PATH")


def prepare(folder: Path) -> None:
    """Copy the code into `folder` and write the made-up money files next to it."""
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "testing", "tests", "*.db", ".app_secrets.json")
    for name in CODE:
        source, target = ROOT / name, folder / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=skip)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, target)
    # The price coverage check asks for real tickers, which the made-up market does not have.
    workflow = folder / ".github/workflows/autonomous_daily.yml"
    lines = workflow.read_text(encoding="utf-8").splitlines(keepends=True)
    workflow.write_text("".join(x for x in lines if "data_coverage_monitor" not in x), encoding="utf-8")

    reports = folder / "outputs" / "reports"
    reports.mkdir(parents=True)
    for name in RESULTS:
        shutil.copy(ROOT / "outputs" / "reports" / f"{name}.json", reports)
    sys.path.insert(0, str(folder / "demo"))
    try:
        import stores
    except ModuleNotFoundError as e:
        raise SystemExit(f"{e}. Install the packages first: "
                         "pip install -r requirements-web.txt -r requirements.txt") from e
    finally:
        sys.path.remove(str(folder / "demo"))
    stores.write_all(folder)


def environment(folder: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
    # A proxy that does not exist: the demo looks the same with and without internet.
    env.update({k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")})
    env.update({
        "PYTHONPATH": str(folder / "demo"),     # the offline yfinance stand-in is found first
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "DEMO_MODE": "true",
        "AUTH_ENABLED": "false",                # made-up data, reachable from this computer only
        "SCHEDULER_ENABLED": "false",
    })
    return env


def fill(folder: Path, env: dict) -> dict:
    """Run the engines once, in the project's own order, so that the pages have data."""
    # The dividend check in that order compares with the growth report of the run before it.
    # A first run has none, so the report is made up front.
    for script in ("dividend_roadmap_tracker", "dividend_growth"):
        subprocess.run([sys.executable, f"engines/scanning/{script}.py"], cwd=folder, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    code = ("import json; from engines.orchestration import rebuild_after_edit as r; "
            "out = r.rebuild('demo', with_mobile_sync=False); "
            "print(json.dumps({'failed': [s['id'] for s in out['steps'] if s['status'] != 'ok'],"
            " 'ok': out['counts']['ok']}))")
    done = subprocess.run([sys.executable, "-c", code], cwd=folder, env=env,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise SystemExit(f"The demo data could not be built:\n{done.stderr[-2000:]}")
    subprocess.run([sys.executable, "engines/allocation/tax_checklist.py"], cwd=folder, env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return json.loads(done.stdout.strip().splitlines()[-1])


def free_port(first: int) -> int:
    for port in range(first, first + 50):
        with socket.socket() as s:
            if s.connect_ex((HOST, port)) != 0:
                return port
    raise SystemExit(f"No free port between {first} and {first + 49}.")


def wait_until_up(url: str, server: subprocess.Popen, seconds: int = 60) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end and server.poll() is None:
        try:
            with urllib.request.urlopen(url, timeout=5):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the dashboard with made-up data.")
    parser.add_argument("--port", type=int, default=8001, help="first port to try (default 8001)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))     # clean up on a plain kill too
    with tempfile.TemporaryDirectory(prefix="dividend-demo-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp).resolve()
        print("Preparing the demo with made-up data. This takes less than a minute ...", flush=True)
        prepare(folder)
        env = environment(folder)
        result = fill(folder, env)
        if result["failed"]:
            print("These parts have no demo data:", ", ".join(result["failed"]))

        port = free_port(args.port)
        url = f"http://{HOST}:{port}"
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", HOST,
                                   "--port", str(port), "--log-level", "warning"], cwd=folder, env=env)
        try:
            if not wait_until_up(url + "/api/health", server):
                print("The dashboard did not start. See the messages above.")
                return 1
            print(f"\nDemo is ready: {url}\nThe companies, prices and portfolio are made up. "
                  "Press Ctrl+C to stop.", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            return server.wait()
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nDemo stopped.")
