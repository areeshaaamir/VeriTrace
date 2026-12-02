from __future__ import annotations

from collections.abc import Sequence
from typing import Any
import numpy as np


DEFAULT_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384
DEFAULT_BATCH_SIZE = 32


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """L2-normalize a 2D float32 embedding matrix along axis=1."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D embedding array, got shape {arr.shape}.")

    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe_norms = np.where(norms == 0.0, 1.0, norms)
    return (arr / safe_norms).astype(np.float32, copy=False)


class PassageEmbeddingEncoder:
    """
    Encodes article passages into L2-normalized 384-dimensional float32 embeddings
    using `sentence-transformers/all-MiniLM-L6-v2`.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        batch_size: int = DEFAULT_BATCH_SIZE,
        device: str | None = None,
        model: Any | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be a positive integer.")

        self.model_name = model_name
        self.batch_size = batch_size
        self.device = device
        self._model = model

    def _get_model(self) -> Any:
        """Lazily load SentenceTransformer so module import stays lightweight."""
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    def encode_passages(
        self,
        passages: Sequence[str],
        batch_size: int | None = None,
    ) -> np.ndarray:
        """
        Encode a sequence of article passages in batches into an L2-normalized
        float32 NumPy array of shape `(len(passages), 384)`.
        """
        effective_batch_size = self.batch_size if batch_size is None else batch_size
        if effective_batch_size <= 0:
            raise ValueError("batch_size must be a positive integer.")

        if len(passages) == 0:
            return np.empty((0, EMBEDDING_DIM), dtype=np.float32)

        cleaned_passages: list[str] = []
        for idx, passage in enumerate(passages):
            if not isinstance(passage, str) or not passage.strip():
                raise ValueError(f"Passage at index {idx} must be a non-empty string.")
            cleaned_passages.append(passage)

        model = self._get_model()
        batch_outputs: list[np.ndarray] = []

        for start in range(0, len(cleaned_passages), effective_batch_size):
            batch = cleaned_passages[start : start + effective_batch_size]
            encoded = model.encode(
                batch,
                batch_size=effective_batch_size,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            arr = np.asarray(encoded, dtype=np.float32)
            if arr.ndim == 1:
                arr = arr.reshape(1, -1)
            if arr.shape != (len(batch), EMBEDDING_DIM):
                raise ValueError(
                    f"Expected batch embedding shape {(len(batch), EMBEDDING_DIM)}, "
                    f"got {arr.shape}."
                )
            batch_outputs.append(_l2_normalize(arr))

        return np.vstack(batch_outputs).astype(np.float32, copy=False)


def encode_passages(
    passages: Sequence[str],
    batch_size: int = DEFAULT_BATCH_SIZE,
    model_name: str = DEFAULT_MODEL_NAME,
    encoder: PassageEmbeddingEncoder | None = None,
) -> np.ndarray:
    """
    Convenience helper to encode article passages into L2-normalized 384-d
    float32 embeddings.
    """
    active_encoder = encoder or PassageEmbeddingEncoder(
        model_name=model_name,
        batch_size=batch_size,
    )
    return active_encoder.encode_passages(passages, batch_size=batch_size)


def inner_product_similarity(embeddings_a: np.ndarray, embeddings_b: np.ndarray) -> np.ndarray:
    """
    Compute pairwise inner product between two L2-normalized embedding matrices.
    Because vectors have unit L2 norm, inner product equals cosine similarity.
    """
    a = np.asarray(embeddings_a, dtype=np.float32)
    b = np.asarray(embeddings_b, dtype=np.float32)
    return a @ b.T
