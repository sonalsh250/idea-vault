"""Embedding providers (app/services/embedding_service.py).

BUG-013: Hugging Face's API ran out of free credit, so the backend can run the
same all-MiniLM-L6-v2 model itself (ONNX, via FastEmbed). A benchmark showed
identical vectors (cosine 1.000000), so stored ideas need no re-embedding.
The model is faked here: tests never download or load it.
"""

import sys
import types

import numpy as np
import pytest

from app.core.config import settings
from app.services import embedding_service


class _FakeTextEmbedding:
    """Stands in for fastembed.TextEmbedding and records how it was built."""

    instances: list["_FakeTextEmbedding"] = []

    def __init__(self, model_name: str, **kwargs):
        self.model_name = model_name
        self.kwargs = kwargs
        self.calls: list[list[str]] = []
        _FakeTextEmbedding.instances.append(self)

    def embed(self, texts):
        self.calls.append(list(texts))
        for _ in texts:
            yield np.full(384, 0.05, dtype=np.float32)


@pytest.fixture
def local_model(monkeypatch):
    """Use the local provider with a fake fastembed package."""
    _FakeTextEmbedding.instances = []
    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=_FakeTextEmbedding))
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "local")
    monkeypatch.setattr(settings, "EMBEDDING_MODEL_DIR", "")
    embedding_service.get_local_model.cache_clear()
    yield _FakeTextEmbedding
    embedding_service.get_local_model.cache_clear()


def _no_hugging_face():
    raise AssertionError("Hugging Face must not be called when EMBEDDING_PROVIDER=local")


# ── Local provider ───────────────────────────────────────────────────────────
def test_local_provider_returns_384_plain_floats(local_model, monkeypatch):
    monkeypatch.setattr(embedding_service, "get_huggingface_client", _no_hugging_face)
    vector = embedding_service.generate_embedding("Build a habit tracker")
    assert len(vector) == 384
    assert all(type(x) is float for x in vector)  # JSON/BSON-safe, not numpy floats
    assert local_model.instances[0].calls == [["Build a habit tracker"]]


def test_local_model_is_the_same_model_hugging_face_served(local_model):
    embedding_service.generate_embedding("x")
    assert local_model.instances[0].model_name == "sentence-transformers/all-MiniLM-L6-v2"


def test_local_model_loads_once_and_uses_one_thread(local_model):
    for text in ("first", "second", "third"):
        embedding_service.generate_embedding(text)
    assert len(local_model.instances) == 1
    assert local_model.instances[0].kwargs["threads"] == 1  # keeps memory low on 512 MB


def test_model_built_into_the_image_is_never_downloaded(local_model, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_MODEL_DIR", "/opt/models")
    embedding_service.generate_embedding("x")
    kwargs = local_model.instances[0].kwargs
    assert kwargs["cache_dir"] == "/opt/models"
    assert kwargs["local_files_only"] is True


def test_without_a_model_dir_the_model_may_be_downloaded(local_model):
    # Local development: FastEmbed downloads the model to its default cache.
    embedding_service.generate_embedding("x")
    kwargs = local_model.instances[0].kwargs
    assert kwargs["cache_dir"] is None
    assert kwargs["local_files_only"] is False


def test_warm_up_loads_the_local_model_at_startup(local_model):
    embedding_service.warm_up()
    assert len(local_model.instances) == 1


def test_warm_up_does_nothing_for_hugging_face(local_model, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "huggingface")
    embedding_service.warm_up()
    assert local_model.instances == []


# ── Hugging Face provider (still available) ──────────────────────────────────
def test_hugging_face_provider_still_uses_the_api(local_model, monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "huggingface")

    class _Client:
        def feature_extraction(self, text, model):
            assert model == "sentence-transformers/all-MiniLM-L6-v2"
            return np.full(384, 0.1, dtype=np.float32)

    monkeypatch.setattr(embedding_service, "get_huggingface_client", lambda: _Client())
    vector = embedding_service.generate_embedding("x")
    assert len(vector) == 384
    assert local_model.instances == []  # the local model is never loaded
