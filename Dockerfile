# syntax=docker/dockerfile:1
# Pinned base images. Build tools stay in the builder stage only.
FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY requirements.txt ./
RUN pip install --no-cache-dir --retries 3 --timeout 60 --prefix=/install -r requirements.txt

FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c AS final

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

RUN groupadd --system --gid 10001 vacua \
    && useradd --system --uid 10001 --gid vacua --no-create-home --shell /usr/sbin/nologin vacua

WORKDIR /app
COPY --from=builder /install /usr/local
COPY --chown=vacua:vacua app ./app
COPY --chown=vacua:vacua scripts/store_backup_lib.py ./scripts/store_backup_lib.py

USER vacua
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port $PORT"]
