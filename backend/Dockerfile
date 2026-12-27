# syntax=docker/dockerfile:1

FROM python:3.12-slim AS base

# uv resolves and installs far faster than pip, which matters on every redeploy.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependencies first: this layer is cached until pyproject.toml actually changes.
COPY pyproject.toml ./
RUN uv pip install --system --no-cache -r pyproject.toml

COPY app ./app
COPY cli.py ./
COPY data/profile.example.json ./data/profile.example.json

# profile.json, the resume PDFs and the SQLite file live here. Mount a volume over it,
# or everything is lost on the next deploy.
VOLUME ["/app/data"]

# Runs unprivileged: this process holds mail credentials and an API key.
RUN useradd --create-home --uid 10001 outbox \
    && mkdir -p /app/data/resumes \
    && chown -R outbox:outbox /app
USER outbox

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

# One worker on purpose: the reply poller runs in-process, so a second worker would
# poll every mailbox twice. See app/worker.py.
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
