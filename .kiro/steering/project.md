# Audio Watermark Web Services

Django + Celery backend that embeds and extracts watermarks in audio files. Docker Compose runs the full stack.

## Layout
- `audio_watermark_web_services/`: Django project (`settings.py`, `urls.py`, `wsgi.py`, `celeryconf.py`).
- `web_services/`: main app.
  - `views.py`, `serializers.py`, `urls.py`, `models.py`: REST API (Django REST Framework).
  - `tasks.py`: Celery tasks.
  - `embedder.py`, `embedder_fix.py`, `read_image.py`: watermarking and image logic.
  - `test_embedder.py`, `tests.py`: tests.
- `sample/`: sample audio and data.
- `requirements*.txt`: `requirements.txt` is the full set. The web, celery and lint files are subsets for each image.

## Run
- Stack: `docker-compose build && docker-compose up`. Services: Postgres, Redis, RabbitMQ, `web` (gunicorn, port 8000) and `worker` (Celery, queue `default`).
- `run_web.sh` runs makemigrations, migrate and collectstatic, then starts gunicorn. `run_celery.sh` starts the worker.
- Firebase admin credentials are mounted at `/app/web_services/final-project.json`. Never commit this file.

## Test and lint (mirrors `.gitlab-ci.yml`)
```bash
python3 -m unittest web_services.test_embedder
pylint web_services/read_image.py web_services/embedder.py
pylint --load-plugins pylint_django web_services/models.py
pylint --load-plugins pylint_django --load-plugins pylint_celery web_services/tasks.py
```
System dependencies: ffmpeg, libsndfile, libpng.

## Conventions
- Dependabot bumps dependencies. Pin exact versions in `requirements*.txt`.
- Keep the new code pylint-clean under the settings above.
- Do not hard-code credentials. The compose file's dev passwords are for local use only.
