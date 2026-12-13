"""Embedding interface, the local E5 model, and a deterministic fake for tests.

Everything that turns text into vectors goes through `Embedder`, so tests can swap in
`FakeEmbedder` and never download a model or touch the network.
"""

import hashlib
import math
import re
from typing import Protocol

from kb.config import EMBEDDING_DIM, EMBEDDING_MODEL, EMBEDDING_REVISION, embedder_kind


class Embedder(Protocol):
    name: str
    revision: str
    dim: int

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """Vectors for indexed text (chunks)."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Vector for a search query."""
        ...


class E5Embedder:
    """intfloat/multilingual-e5-small, run locally with sentence-transformers.

    E5 models are trained with the prefixes "query: " and "passage: "; leaving them out
    noticeably lowers retrieval quality. Vectors are L2-normalized, so cosine similarity is
    just the dot product.
    """

    def __init__(self, model: str = EMBEDDING_MODEL, revision: str = EMBEDDING_REVISION) -> None:
        from sentence_transformers import SentenceTransformer  # heavy import, only when used
        from transformers.utils import logging as hf_logging

        hf_logging.set_verbosity_error()
        hf_logging.disable_progress_bar()
        self.name = model
        self.revision = revision
        try:
            # Use the cached copy without contacting the Hub, so searches work offline.
            self._model = SentenceTransformer(
                model, revision=revision, device="cpu", local_files_only=True
            )
        except OSError:  # not cached yet: download this exact revision once
            self._model = SentenceTransformer(model, revision=revision, device="cpu")
        self.dim = self._model.get_embedding_dimension() or EMBEDDING_DIM

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False
        )
        return [[float(x) for x in vector] for vector in vectors]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return self._encode([f"passage: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([f"query: {text}"])[0]


class FakeEmbedder:
    """Deterministic bag-of-words vectors via the hashing trick. No model, no network.

    Each lowercase word adds 1 to a dimension chosen by a stable hash, then the vector is
    normalized. Texts that share words get similar vectors, which is enough to test the
    search pipeline end to end.
    """

    name = "fake-hashing-embedder"
    revision = "1"
    dim = EMBEDDING_DIM

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            bucket = int(hashlib.sha256(word.encode()).hexdigest(), 16) % self.dim
            vector[bucket] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def get_embedder(kind: str | None = None) -> Embedder:
    """Embedder named by `kind` or the KB_EMBEDDER environment variable."""
    kind = kind or embedder_kind()
    if kind == "e5":
        return E5Embedder()
    if kind == "fake":
        return FakeEmbedder()
    raise ValueError(f"unknown embedder {kind!r}; use 'e5' or 'fake'")


def to_pgvector(vector: list[float]) -> str:
    """pgvector text format '[0.1,0.2,...]', passed as a query parameter and cast to vector."""
    return "[" + ",".join(f"{x:.7f}" for x in vector) + "]"
