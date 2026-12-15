# Init_Service image (Requirements 18.11, 18.25). Build context: backend/emulator/init/
#
#   docker build -t watermark-init backend/emulator/init
#
# One-shot container. It exits 0 when the bucket, the lifecycle rule and the x-amz-expiration
# check are in place, and non-zero (naming the failed step on stderr) otherwise.
ARG PYTHON_IMAGE=python:3.15.2-slim-bookworm
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --requirement requirements.txt

COPY init_service.py .

USER 10001:10001
ENTRYPOINT ["python", "/app/init_service.py"]
