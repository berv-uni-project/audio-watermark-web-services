# Handover: Task 7 (API, FastAPI)

Execution of task 7 was stopped by the user partway through.

## Done (marked completed in tasks.md)
- 7.1 TokenVerifier: backend/api/auth.py, tests/test_auth.py (adds cryptography==51.0.1)
- 7.2 Property 28: tests/test_auth_property.py
- 7.3 Property 29: tests/test_jwks_cache_property.py
- 7.4 Rate limiter: backend/api/ratelimit.py, tests/test_ratelimit.py
- 7.5 Property 35: tests/test_ratelimit_property.py
- 7.6 App factory, middleware, health, formats, metrics, OpenAPI export: api/app.py, api/metrics.py, scripts/export_openapi.py, docs/openapi.yaml, tests/test_app.py (adds redis==8.2.0, PyYAML==6.0.4, httpx==0.29.0 in requirements-lint.txt)
- 7.7 Property 36: tests/test_request_id_property.py

## Interrupted: 7.8 (reset to not_started)
The sub-agent was cancelled mid-run. Untracked, unverified partial files exist:
api/deps.py, api/errors.py, api/routes_capacity.py, api/routes_uploads.py, api/schemas.py, api/validation.py, tests/test_uploads_capacity.py. api/storage.py is also modified.
Next step: review these files, then finish 7.8. Run the full suite, ruff, pylint, and regenerate docs/openapi.yaml (`python scripts/export_openapi.py`) so the schema drift test passes. Do not assume the partial work is correct.

## Remaining
7.9-7.22 (property tests 9, 16, 19, 20, 22, 26, 27, 30, 23, 24, 18, 15; Job create/list/get 7.14; Reference_Mode 7.18). 7.9-7.13 and 7.21 depend on 7.8.

## Environment notes
- Use backend/.venv315 (Python 3.15.2). backend/.venv (3.14.2) lacks fastapi.
- pylint needs `-j 1` on 3.15 (dill pickling crash) and `PYTHONPATH=.` for tests.
- Ruff isort and pylint disagree on `api` import order (C0411); suppressed per file.
- Last full fast suite (after 7.6): 245 passed, 2 slow deselected.

## Open decisions and caveats
- Rate limiter fails open if Redis is down (logged and counted).
- Health probes and /metrics are rate limited / token-protected until task 15 adds exemptions.
- No DB driver pinned yet (readiness DB check fails on real Postgres); likely Alembic task.
- Client IP behind a load balancer needs uvicorn --proxy-headers plus trusted proxies.
- Unknown-kid JWKS refetch is unthrottled per Req 3.8; consider a minimum interval.
- Sub-agents could not record PBT status for non-PBT-flagged tasks; tasks.md was not edited by them.
- Parent task 7 remains queued/in progress.
