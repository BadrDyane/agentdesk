FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
RUN pip install --no-cache-dir -e ".[dev]"

# Pre-download tiktoken encoding at build time (runtime network may be flaky)
RUN for i in 1 2 3 4 5; do \
    python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" && break || sleep 10; \
    done

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]