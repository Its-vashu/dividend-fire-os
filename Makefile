# Developer convenience targets. On Windows, run under Git Bash / any
# sh-compatible make (the recipes use POSIX env-var syntax).

.PHONY: install install-dev demo run test smoke docker-build docker-up

# Web stack first (pinned), then engine deps — same order as the Dockerfile.
install:
	pip install -r requirements-web.txt
	pip install -r requirements.txt

install-dev: install
	pip install -r requirements-dev.txt

# Dashboard with made-up data, in its own temporary folder. Needs no internet and no own files.
demo:
	python scripts/demo.py

# Local dashboard on the repo's usual port (see app/config.py).
run:
	uvicorn app.main:app --port 8001

# AUTH_ENABLED=false is for headless test runs only (app/config.py fail-safe:
# auth defaults ON everywhere else). Explicit paths override pytest.ini's
# bare-run testpaths scope.
test:
	AUTH_ENABLED=false pytest engines/testing app/tests

# Fast import-time sanity check: the app module boots without a server.
smoke:
	python -c "import app.main"

docker-build:
	docker build -t dividend-fire-os .

docker-up:
	docker compose up --build
