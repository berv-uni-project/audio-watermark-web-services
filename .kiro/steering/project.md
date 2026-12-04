# Audio Watermark Web Services

Backend that embeds and extracts watermarks in audio files. The repo is mid-migration from a legacy Django + Celery app to a new `backend/` package (FastAPI, SQLAlchemy, Alembic, Celery). Write new work in `backend/`. Touch the legacy code only for fixes.

## Layout
- `backend/`: new code, Python 3.15.
  - `watermark_core/`: watermarking library (`ss_v1*.py` spread-spectrum embedder, extractor and layout; `codec.py`, `compressor.py`, `formats.py`, `key_derivation.py`, `capacity.py`, `robustness.py`, `registry.py`, `profiles.py`, `errors.py`, `types.py`, `dwt_legacy.py`).
  - `api/`, `worker/`, `alembic/`: placeholders (`.gitkeep` only) until later tasks fill them in.
  - `tests/`: pytest and hypothesis tests. `tests/data/` holds fixtures.
  - `pyproject.toml` (ruff and pytest config), `.pylintrc`, `requirements-core.txt`, `requirements-api.txt`, `requirements-worker.txt`, `requirements-lint.txt`.
- `web_services/`, `audio_watermark_web_services/`, `manage.py`: legacy Django project.
  - `views.py`, `serializers.py`, `urls.py`, `models.py`: REST API (Django REST Framework).
  - `tasks.py`: Celery tasks.
  - `embedder.py`, `embedder_fix.py`, `read_image.py`: watermarking and image logic.
  - `test_embedder.py`, `tests.py`: tests.
- Root `requirements*.txt`: legacy dependencies. `requirements.txt` is the full set. The web, celery and lint files are subsets for each image.
- `infra/`, `mobile/`, `docs/`, `scripts/`: placeholders (`.gitkeep` only).
- `Makefile`: all targets (`up`, `down`, `test`, `lint`, `schema`, `migrate`, `deploy`) are stubs that only print a message. Do not rely on them.
- `.kiro/specs/watermark-platform-modernisation/`: the spec (design, tasks) that drives the migration.
- CI: `.github/workflows/` (`python.yml`, `docker.yml`, `security.yml`, `codeql-analysis.yml`) and `.gitlab-ci.yml`. Only the legacy code is covered by CI. `backend/` has no CI job yet.

## Python and virtualenv
- Use Python 3.15 for `backend/`. Always work inside a virtualenv, never the system interpreter.
- The existing `backend/.venv` was created with 3.14.2. Recreate it on 3.15 if tests behave differently, and tell the user before deleting it.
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
- `.venv`, `.venv-test`, `.hypothesis/`, `.pytest_cache/` and `.ruff_cache/` are local artifacts. Never commit them.

## Test and lint

### New backend (`backend/`)
Run from `backend/` with the venv active. Pytest config lives in `pyproject.toml` (`testpaths = tests`, `--strict-markers`, marker `slow` for long robustness tests).
```bash
python -m pytest                                        # everything
python -m pytest -m "not slow"                          # fast loop
python -m pytest tests/test_ss_v1_embedder.py           # one file
python -m pytest tests/test_ss_v1_embedder.py -k name   # one test
ruff check .
pylint watermark_core api worker
```
Ruff uses line length 100 and rules `E,F,W,I,B,UP,S` (`S101` allowed in tests). `.pylintrc` loads `pylint_pydantic` and `pylint_celery`. Property tests use hypothesis.

### Legacy Django (repo root)
Use a separate venv at the repo root with `requirements.txt` and `requirements-lint.txt` installed. System dependencies: ffmpeg, libsndfile, libpng. On Windows, use WSL or a container.
```bash
export CI_BUILD=1 DJANGO_SETTINGS_MODULE=audio_watermark_web_services.settings
python -m unittest web_services.test_embedder
SECRET_KEY=any-key-just-for-test python manage.py test      # GitHub Actions only
pylint web_services/read_image.py web_services/embedder.py
pylint --load-plugins pylint_django web_services/models.py
pylint --load-plugins pylint_django --load-plugins pylint_celery web_services/tasks.py
```
PowerShell: `$env:CI_BUILD="1"; $env:DJANGO_SETTINGS_MODULE="audio_watermark_web_services.settings"`.
CI versions differ: GitHub Actions 3.14, GitLab 3.10, Dockerfile 3.15.2. Match the CI version when reproducing a CI failure.

### Before finishing a change
Run the tests and linters for the part you touched (`backend/` or legacy) and report the results.

## Run the legacy stack
- `docker-compose build && docker-compose up`. Services: Postgres (host port 15432), Redis, RabbitMQ (5672, management 15672), `web` (gunicorn, port 8000) and `worker` (Celery, queue `default`).
- `run_web.sh` runs makemigrations, migrate and collectstatic, then starts gunicorn. `run_celery.sh` starts the worker.
- Firebase admin credentials are mounted at `/app/web_services/final-project.json`. The volume lines in `docker-compose.yml` are commented out. Never commit this file.
- The compose file does not start any `backend/` service yet.

## Conventions
- Dependabot bumps dependencies. Pin exact versions in `requirements*.txt` and `backend/requirements-*.txt`.
- Keep new code clean under ruff and pylint with the settings above.
- Do not hard-code credentials. The compose file's dev passwords are for local use only.
