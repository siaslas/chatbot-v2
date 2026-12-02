"""Optional semantic layer. The core runs without it; plug one in for meaning-based matching."""
from __future__ import annotations

from typing import Protocol


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return L2-normalized vectors, one per text."""


class SentenceTransformerEmbedder:
    """all-MiniLM-L6-v2 (same model as v1). Needs `pip install sentence-transformers`."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        from sentence_transformers import SentenceTransformer  # lazy import

        self._model = SentenceTransformer(model_name)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._model.encode(texts, normalize_embeddings=True).tolist()
