# Pull Request

## Summary

<!-- What does this PR change, and why? One or two sentences. -->

## Type of change

- [ ] Bug fix
- [ ] New engine / feature
- [ ] Refactor / cleanup
- [ ] Documentation
- [ ] CI / tooling

## Checklist

- [ ] **Tests pass locally** — `python -m pytest app/tests -q` (with `AUTH_ENABLED=false`,
      `SCHEDULER_ENABLED=false`) plus any `engines/testing/test_*.py` suites I touched.
- [ ] **Engine registry updated** — if this PR adds or reclassifies an engine, it is
      registered in `shared/engine_registry.py`, wired into `autonomous_daily.yml` if
      `core`, has a test file, and that test is added to the explicit list in `ci.yml`
      (the registry-sync drift tests enforce this).
- [ ] **No personal data** — no holdings, credentials, tokens, emails, chat IDs, or any
      other personal/secret data in code, tests, fixtures, or docs.
- [ ] **No prediction claims** — no direction-forecast features or language
      (`shared/honesty_guard.py` bans them); any accuracy/measurement claim cites a real
      out-of-sample artifact file (e.g. `outputs/reports/*.json`).
- [ ] **Canonical KPIs respected** — no second writer for an existing KPI; new KPIs are
      registered in `shared/canonical.py` with exactly one canonical writer.
- [ ] **Docs updated** — README / CONTRIBUTING / relevant `docs/` pages reflect the change.

## Notes for reviewers

<!-- Anything non-obvious: trade-offs, follow-ups, artifacts to inspect. -->
