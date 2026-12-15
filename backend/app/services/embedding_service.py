"""
Embedding service — abstraction layer for text-to-vector conversion.

One model, sentence-transformers/all-MiniLM-L6-v2 (384 dimensions), from one of
two providers chosen by EMBEDDING_PROVIDER:

  local        the backend runs the model itself: ONNX via FastEmbed, no PyTorch.
               About 140 MB of RAM once loaded and a few milliseconds per text.
               Loaded once at startup (warm_up) with one thread to keep memory low.
  huggingface  Hugging Face's Inference API (needs HUGGINGFACE_API_TOKEN and credit).

Both give identical vectors (benchmark for BUG-013: cosine 1.000000), so
switching providers needs no re-embedding of stored ideas.
"""

import logging
from functools import lru_cache
from typing import Any

from huggingface_hub import InferenceClient

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmbeddingProvider(str):
    """Supported embedding providers (validated in app.core.config)."""
    LOCAL = "local"
    HUGGINGFACE = "huggingface"


_HF_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


@lru_cache(maxsize=1)
def get_huggingface_client() -> InferenceClient:
    """
    Create the Hugging Face client once and cache it.

    InferenceClient talks to the supported Hugging Face routed inference API,
    which avoids depending on the deprecated api-inference hostname directly.
    """
    if not settings.HUGGINGFACE_API_TOKEN:
        raise ValueError(
            "HUGGINGFACE_API_TOKEN is not set. "
            "Get a free token from https://huggingface.co/settings/tokens"
        )
    return InferenceClient(
        provider="hf-inference",
        api_key=settings.HUGGINGFACE_API_TOKEN,
        model=_HF_MODEL,
    )


@lru_cache(maxsize=1)
def get_local_model() -> Any:
    """Load the local ONNX model once and cache it.

    With EMBEDDING_MODEL_DIR set (the Docker image), the model was downloaded at
    build time and is only read from disk, so startup never depends on Hugging
    Face being reachable. FastEmbed is imported here so the huggingface provider
    never loads it.
    """
    from fastembed import TextEmbedding  # noqa: PLC0415

    model_dir = settings.EMBEDDING_MODEL_DIR or None
    model = TextEmbedding(
        _HF_MODEL,
        cache_dir=model_dir,
        threads=1,
        local_files_only=model_dir is not None,
    )
    logger.info("[embedding] local model loaded: %s", _HF_MODEL)
    return model


def warm_up() -> None:
    """Load the local model at startup, so the first save or search is not slowed
    down and a missing model fails the deploy instead of the first user request."""
    if settings.EMBEDDING_PROVIDER == EmbeddingProvider.LOCAL:
        get_local_model()


def generate_embedding(text: str) -> list[float]:
    """
    Convert text into a vector embedding with the configured provider.

    Returns a list of 384 plain Python floats representing the semantic meaning
    of the text (sentence-transformers/all-MiniLM-L6-v2).
    """
    if settings.EMBEDDING_PROVIDER == EmbeddingProvider.LOCAL:
        vector = next(iter(get_local_model().embed([text])))
        return [float(x) for x in vector]

    client = get_huggingface_client()
    embedding = client.feature_extraction(text, model=_HF_MODEL)
    return embedding.tolist() if hasattr(embedding, "tolist") else list(embedding)


def generate_query_embedding(text: str) -> list[float]:
    """
    Convert a search query into a vector embedding.

    Uses the same model as generate_embedding().
    """
    return generate_embedding(text)


def generate_idea_embedding(title: str, summary: str = "") -> list[float]:
    """
    Generate an embedding for a complete idea.

    Combines title and summary for richer semantic meaning. This is the embedding
    stored in MongoDB and later queried against during semantic search.
    """
    combined_text = f"{title}. {summary}".strip()
    return generate_embedding(combined_text)
