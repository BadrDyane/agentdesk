# === DEVELOPMENT TARGET ===
FROM python:3.11-slim AS dev

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

# Pre-download tiktoken encoding (network may be flaky at runtime)
RUN for i in 1 2 3 4 5; do \
    python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" && break || sleep 10; \
    done

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]


# === PRODUCTION TARGET ===
FROM python:3.11-slim AS prod

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir ".[dev]" && pip cache purge

# Pre-download tiktoken encoding
RUN for i in 1 2 3 4 5; do \
    python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" && break || sleep 10; \
    done

# Remove build tools to slim the image
RUN apt-get purge -y build-essential && apt-get autoremove -y

COPY . .

# Non-root user for production
RUN useradd -m -s /bin/bash appuser
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]