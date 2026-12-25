# Web App (`app/`)

> This file is intentionally a short stub. The web layer is documented in:
>
> - **[docs/API.md](API.md)** — the current route + JSON API reference
> - **[README.md](../README.md)** — Quick Start (install, environment, run)
> - **[docs/ARCHITECTURE.md](ARCHITECTURE.md)** — how the whole system runs

The dashboard is a FastAPI + HTMX server-rendered app, auth-gated and local-first
(paper-only by design — it never places trades). Start it with:

```bash
python -m uvicorn app.main:app --reload --port 8001
```

Open <http://localhost:8001> — `/` lands on `/cockpit` (Money Cockpit).
Liveness check: `GET /api/health`. Manual engine trigger (paper-only):
`POST /api/run/{job}`.

An earlier version of this file documented V1.0-era routes (e.g. `/today`) that no
longer exist in `app/routes.py`. See `docs/API.md` for the current inventory
(~28 HTML pages plus the JSON API).
