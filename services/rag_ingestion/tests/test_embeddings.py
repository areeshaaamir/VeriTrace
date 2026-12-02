import numpy as np
import pytest

from app.kb_05_embeddings import (
    DEFAULT_MODEL_NAME,
    EMBEDDING_DIM,
    PassageEmbeddingEncoder,
    encode_passages,
    inner_product_similarity,
)


class _DummySentenceTransformer:
    """Deterministic test double simulating SentenceTransformer.encode."""

    def __init__(self, dim: int = EMBEDDING_DIM, return_dtype=np.float64) -> None:
        self.dim = dim
        self.return_dtype = return_dtype
        self.calls: list[list[str]] = []

    def encode(
        self,
        sentences: list[str],
        batch_size: int = 32,
        convert_to_numpy: bool = True,
        normalize_embeddings: bool = True,
        show_progress_bar: bool = False,
    ) -> np.ndarray:
        self.calls.append(list(sentences))
        rows = []
        for idx, text in enumerate(sentences):
            seed = sum(ord(ch) for ch in text) + idx
            rng = np.random.default_rng(seed)
            # Intentionally return unnormalized vectors with non-unit scale
            vec = rng.normal(loc=0.5, scale=3.0, size=self.dim).astype(self.return_dtype)
            rows.append(vec)
        return np.vstack(rows)


def test_kb05_generates_384d_float32_vectors_in_batches() -> None:
    dummy = _DummySentenceTransformer(dim=EMBEDDING_DIM, return_dtype=np.float64)
    encoder = PassageEmbeddingEncoder(
        model_name=DEFAULT_MODEL_NAME,
        batch_size=2,
        model=dummy,
    )
    passages = [
        "First article passage about image provenance.",
        "Second passage discussing EXIF metadata.",
        "Third passage covering perceptual hashing.",
        "Fourth passage on vector search.",
        "Fifth passage on cosine similarity.",
    ]

    embeddings = encoder.encode_passages(passages)

    assert embeddings.shape == (5, 384)
    assert embeddings.dtype == np.float32
    assert [len(call) for call in dummy.calls] == [2, 2, 1]


def test_kb05_vectors_are_l2_normalized_and_inner_product_equals_cosine() -> None:
    dummy = _DummySentenceTransformer(dim=EMBEDDING_DIM, return_dtype=np.float64)
    encoder = PassageEmbeddingEncoder(batch_size=3, model=dummy)
    passages = [
        "Verified newsroom photograph from 2024.",
        "Synthetic AI-generated image detected via frequency artifacts.",
        "Verified newsroom photograph from 2024 with caption.",
    ]

    embeddings = encode_passages(passages, batch_size=3, encoder=encoder)

    norms = np.linalg.norm(embeddings, axis=1)
    assert np.allclose(norms, 1.0, atol=1e-6)

    ip_matrix = inner_product_similarity(embeddings, embeddings)
    # Self-similarity on unit vectors must be 1.0
    assert np.allclose(np.diag(ip_matrix), 1.0, atol=1e-6)

    # Explicit cosine similarity check
    expected_cosine = np.zeros((3, 3), dtype=np.float32)
    for i in range(3):
        for j in range(3):
            expected_cosine[i, j] = np.dot(embeddings[i], embeddings[j]) / (
                np.linalg.norm(embeddings[i]) * np.linalg.norm(embeddings[j])
            )
    assert np.allclose(ip_matrix, expected_cosine, atol=1e-6)


def test_kb05_empty_passages_returns_empty_384d_float32() -> None:
    dummy = _DummySentenceTransformer()
    encoder = PassageEmbeddingEncoder(model=dummy)

    result = encoder.encode_passages([])

    assert result.shape == (0, 384)
    assert result.dtype == np.float32
    assert dummy.calls == []


def test_kb05_rejects_invalid_batch_size_and_blank_passages() -> None:
    with pytest.raises(ValueError):
        PassageEmbeddingEncoder(batch_size=0)

    encoder = PassageEmbeddingEncoder(model=_DummySentenceTransformer())

    with pytest.raises(ValueError):
        encoder.encode_passages(["valid passage", "   "])

    with pytest.raises(ValueError):
        encoder.encode_passages(["valid passage"], batch_size=-1)


def test_kb05_rejects_unexpected_embedding_dimension() -> None:
    wrong_dim_model = _DummySentenceTransformer(dim=128)
    encoder = PassageEmbeddingEncoder(model=wrong_dim_model)

    with pytest.raises(ValueError, match="384"):
        encoder.encode_passages(["Sample passage"])
