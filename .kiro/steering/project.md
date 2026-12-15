# Audio Watermark Platform

Embeds and extracts watermarks in audio files. Monorepo with a Python backend (FastAPI API, Celery Worker, `watermark_core` library), Terraform infrastructure for AWS, and a Flutter mobile app. The spec that drove the migration is in `.kiro/specs/watermark-platform-modernisation/`. Decisions are recorded as ADRs in `docs/adr/`.

## Layout
- `backend/`: Python 3.15.
  - `watermark_core/` (the Core_Library): framework-free watermarking library (codec, compressor, capacity, formats, key derivation, `ss_v1*` embedder and extractor, `dwt_legacy.py`, `registry.py`, `profiles.py`, `robustness.py`, `errors.py`, `types.py`).
  - `api/`: FastAPI app (auth, rate limiting, uploads, capacity, Jobs, references, health, metrics).
  - `worker/`: Celery app and tasks (`run_embed`, `run_extract`, reaper).
  - `alembic/`, `alembic.ini`: database migrations.
  - `emulator/`: Local_Emulator image and Init_Service for local S3.
  - `tests/`: pytest and Hypothesis tests, fixtures in `tests/data/`.
  - `Dockerfile.api`, `Dockerfile.worker`, `docker-compose.yml`, `docker-compose.override.yml`, `docker-compose.ci.yml`, `.env.example`.
  - `pyproject.toml` (ruff and pytest), `.pylintrc`, `requirements-core.txt`, `requirements-api.txt`, `requirements-worker.txt`, `requirements-lint.txt`.
- `infra/`: Terraform (OpenTofu compatible). `modules/`, `stack/` (root module), `bootstrap/`, `envs/dev|staging|prod/`.
- `mobile/`: Flutter app (flavours `dev`, `staging`, `prod`). Generated API client in `mobile/lib/api/generated`.
- `docs/`: architecture, algorithm, capacity, threat model, `adr/`, `runbooks/`, and `openapi.yaml` (generated, never edit by hand).
- `scripts/`: `export_openapi.py`, `infra_test.py`.
- `Makefile`: root task runner. `CODEOWNERS` maps each top-level directory.
- CI: `.github/workflows/` (`backend.yml`, `infra.yml`, `mobile.yml`, `docs.yml`, `security.yml`, `publish-images.yml`, `release.yml`, `summary.yml`). Each workflow runs for its own top-level directory, and `summary` always reports.

## Python and virtualenv
- Use Python 3.15 for `backend/`. Always work inside a virtualenv, never the system interpreter.
- `backend/.venv` may have been created with an older Python. Recreate it on 3.15 if tests behave differently, and tell the user before deleting it.
- Create (Windows PowerShell):
  ```powershell
  cd backend
  py -3.15 -m venv .venv
  .\.venv\Scripts\Activate.ps1
  python -m pip install --upgrade pip
  pip install -r requirements-lint.txt
  ```
- Linux/macOS: `python3.15 -m venv .venv && source .venv/bin/activate`.
- If a command is run without activation, call the venv interpreter directly: `backend\.venv\Scripts\python.exe -m pytest`.
- `pyproject.toml` still sets ruff `target-version = "py312"`. Do not change it unless asked.
- `.venv`, `.venv-test`, `.venv315`, `.hypothesis/`, `.pytest_cache/` and `.ruff_cache/` are local artifacts. Never commit them.

## Run commands
Run from the repository root. `make` needs a Unix-like shell, so on Windows use WSL, Git Bash, or run the compose commands from the Makefile by hand.
```bash
make up                  # build and start postgres, redis, emulator, init, migrate, api, worker
make down                # stop the stack
make emulator-restart    # new emulator CA and credentials, recreates init, api and worker
make migrate             # alembic upgrade head in the migrate container
make test                # CI compose files, init, migrate, then pytest in backend/ (venv active)
make lint                # ruff format --check, ruff check, pylint
make schema              # write docs/openapi.yaml and regenerate the Flutter client
make deploy ENV=dev      # terraform apply for dev, staging or prod
make destroy ENV=dev     # prod removes compute only
make infra-test          # terraform fmt, validate and test, no AWS credentials needed
```
- `COMPOSE="podman compose"` switches the container engine. `TERRAFORM=tofu` switches to OpenTofu. `TF_APPLY_ARGS=-auto-approve` makes deploy non-interactive.
- Compose reads `backend/.env` when it exists, otherwise `backend/.env.example` (placeholders only).
- The Local_Emulator keeps its CA and credentials in `~/.aws/emulator/<port>` (default port 9297). The API and Worker read them from a read-only mount. It is published on `127.0.0.1` only.

## Test and lint
Run from `backend/` with the venv active. Pytest config is in `pyproject.toml` (`testpaths = tests`, `--strict-markers`, marker `slow` for long robustness tests).
```bash
python -m pytest                                        # everything
python -m pytest -m "not slow"                          # what CI runs
python -m pytest tests/test_ss_v1_embedder.py -k name   # one file, one test
python -m watermark_core.robustness --smoke --json robustness-smoke.json   # Robustness_Suite smoke
ruff format --check .
ruff check .
pylint watermark_core api worker
alembic upgrade head && alembic check                   # needs DATABASE_URL, empty PostgreSQL in CI
python ../scripts/export_openapi.py --check             # fails when docs/openapi.yaml is stale
```
- Some tests need PostgreSQL, Redis and the initialised Local_Emulator. `make test` starts them. Without them, run `python -m pytest -m "not slow"` and report which tests were skipped or failed for lack of services.
- Ruff: line length 100, rules `E,F,W,I,B,UP,S` (`S101` allowed in tests). `.pylintrc` loads `pylint_pydantic` and `pylint_celery`. Property tests use Hypothesis, at least 100 examples, with a comment `Feature: watermark-platform-modernisation, Property N: ...`.
- Repo check: `python -m pytest tests/test_removed_technologies.py` fails when a removed technology is named outside `docs/adr/`.
- Infra (from the repository root): `terraform fmt -check -recursive infra`, `terraform -chdir=infra/stack init -backend=false && terraform -chdir=infra/stack validate`, or `make infra-test`.
- Mobile (from `mobile/`): `dart format --output=none --set-exit-if-changed .`, `flutter analyze --fatal-infos --fatal-warnings`, `flutter test`, `flutter build apk --debug --flavor dev`.
- Docs: Markdown link check (lychee) in `docs.yml`.

### Before finishing a change
Run the tests and linters for the part you touched (`backend/`, `infra/`, `mobile/`, or `docs/`) and report the results. Run `make schema` when the API contract changes and commit `docs/openapi.yaml` and the generated client.

## Conventions
- Core_Library import rule: `watermark_core` must not import FastAPI, Pydantic, SQLAlchemy, Celery, or boto3. `api/` and `worker/` may import `watermark_core`, never the reverse. Only `api/storage.py` imports boto3. `tests/test_core_structure.py` enforces this.
- Celery tasks and their call sites carry only `job_id` and `owner_id`. Never pass tokens, Watermark_Keys, or storage paths as task arguments. `tests/test_task_arguments.py` enforces this.
- Never log or return a Watermark_Key, token, or password.
- Pin exact versions in `backend/requirements-*.txt`, Docker base image tags, and GitHub Actions (full commit SHA with the tag in a trailing comment). Dependabot bumps them. The Local_Emulator package is the one exception and is installed unpinned.
- Keep new code clean under ruff and pylint with the settings above.
- No credentials in code, configuration, compose files, or docs. Secrets come from the environment or Secrets Manager. `.env`, `.env.*` (except `.env.example`), `.aws/`, `emulator-state/` and `*.pem` stay ignored. The CI values in `backend.yml` are throwaway placeholders.
- Do not edit `docs/openapi.yaml` or `mobile/lib/api/generated` by hand.
- Redis is the only broker and result backend. Auth is Auth0 through configuration-driven JWT verification. See `docs/adr/` for the reasons behind the stack.
