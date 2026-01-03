FROM almalinux:9-minimal

ENV PYTHON_VERSION=3.12

# Metadata
LABEL maintainer="Marijn"
LABEL description="Home Assistant Database Retention & Downsampling Tool"

COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /uvx /bin/

# Install python and set global
RUN uv python install ${PYTHON_VERSION}

# Working directory
WORKDIR /app

# Copy application code
COPY app/ ./app/
COPY main.py .
COPY pyproject.toml .

# Setup venv and install packages
RUN uv venv && \
  uv pip install -r pyproject.toml && \
  uv cache clean

# Create config directory
RUN mkdir -p /config

# Set permissions
RUN chmod +x main.py

# Ensure venv is used by default
ENV PATH="/app/.venv/bin:$PATH"

# Default command
CMD ["python", "main.py", "cleanup", "--config", "/config/retention_config.yaml"]
