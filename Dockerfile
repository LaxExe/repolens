# One image for both processes: the web server (default CMD) and the indexing worker
# (`repolens worker`).
FROM python:3.12-slim

# git: cloning repositories. ca-certificates: HTTPS to GitHub and the model APIs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY evals ./evals
COPY README.md ./
RUN uv sync --frozen --no-dev

# Run as an unprivileged user; it only needs to write clones under WORK_DIR and eval results.
RUN useradd --create-home --uid 10001 repolens \
    && mkdir -p /tmp/repolens \
    && chown -R repolens /tmp/repolens /app/evals
USER repolens

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz')"

CMD ["uvicorn", "repolens.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
