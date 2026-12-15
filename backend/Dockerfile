FROM python:3.12-slim

WORKDIR /app

# libmagic1 is required by python-magic for MIME-type validation of uploaded files.
# Installed before pip so it is available when the package is imported at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libmagic1 \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies first (cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Local embedding model for EMBEDDING_PROVIDER=local (BUG-013), downloaded at build
# time so the running backend only reads it from disk (~90 MB). Outside /app so the
# compose files' code mount does not hide it. Builds behind a network that blocks
# Hugging Face skip it with --build-arg EMBEDDING_MODEL_PREFETCH=false (the compose
# files do); those must then use EMBEDDING_PROVIDER=huggingface.
ARG EMBEDDING_MODEL_PREFETCH=true
ENV EMBEDDING_MODEL_DIR=/opt/models
RUN if [ "$EMBEDDING_MODEL_PREFETCH" = "true" ]; then \
      python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/all-MiniLM-L6-v2', cache_dir='/opt/models')"; \
    fi

# Copy application code
COPY . .

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
