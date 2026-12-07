FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    # Whisper and Kokoro weights are downloaded here on first start (mounted volume).
    HF_HOME=/app/models/hf

WORKDIR /app

# Dependencies first, for layer caching. The speech group brings torch (CUDA 12.6
# wheels, which also run on CPU), faster-whisper and Kokoro: a large layer. The uv
# cache is a build cache mount so it stays out of the image; triton (~0.9 GB) is only
# used by torch.compile, which the app never calls.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv     uv sync --frozen --no-dev --group speech --no-install-project --no-install-package triton

COPY app ./app

RUN useradd --create-home --uid 1000 tutor && mkdir -p /app/data /app/models \
    && chown tutor /app/data /app/models
USER tutor

EXPOSE 8000
# Startup loads (and the first time downloads) the speech models.
HEALTHCHECK --interval=10s --timeout=3s --start-period=300s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
