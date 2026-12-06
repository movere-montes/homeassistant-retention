FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

# Metadata
LABEL maintainer="Marijn"
LABEL description="Home Assistant Database Retention & Downsampling Tool"

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Install dependencies first for layer caching
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Copy application code and install project
COPY app/ ./app/
COPY main.py .

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev && \
    mkdir -p /config

ENV PATH="/app/.venv/bin:$PATH"

CMD ["python", "main.py", "cleanup", "--config", "/config/retention_config.yaml"]
