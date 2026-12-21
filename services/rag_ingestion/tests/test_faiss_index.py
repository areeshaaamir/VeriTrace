import json
from pathlib import Path
import numpy as np
import pytest

from app.kb_05_embeddings import EMBEDDING_DIM
from app.kb_06_faiss_index import FaissVectorStore, IndexSyncError


def _unit_vectors(count: int, seed: int = 42, dim: int = EMBEDDING_DIM) -> np.ndarray:
    rng = np.random.default_rng(seed)
    raw = rng.normal(size=(count, dim)).astype(np.float32)
    norms = np.linalg.norm(raw, axis=1, keepdims=True)
    return raw / norms


def test_kb06_appends_vectors_and_metadata_synchronously_and_resolves_ids() -> None:
    store = FaissVectorStore(dimension=EMBEDDING_DIM)

    batch1_vecs = _unit_vectors(2, seed=1)
    batch1_meta = [
        {"source_url": "https://news.example/1", "headline": "Story 1", "publisher": "Wire A"},
        {"source_url": "https://news.example/2", "headline": "Story 2", "publisher": "Wire B"},
    ]
    res1 = store.add(batch1_vecs, batch1_meta)

    assert res1.assigned_ids == [0, 1]
    assert res1.inserted_count == 2
    assert res1.total_vectors == 2
    assert res1.total_metadata == 2
    assert store.is_synced is True

    # Mutating caller dict must not corrupt stored metadata
    batch1_meta[0]["headline"] = "MUTATED"
    assert store.get_metadata(0)["headline"] == "Story 1"

    batch2_vecs = _unit_vectors(1, seed=2)
    batch2_meta = [
        {"source_url": "https://news.example/3", "headline": "Story 3", "publisher": "Wire C"},
    ]
    res2 = store.add(batch2_vecs, batch2_meta)

    assert res2.assigned_ids == [2]
    assert store.vector_count == 3
    assert store.metadata_count == 3

    # Exact self-match should return vector ID 1 with cosine score ~1.0
    hits = store.search(batch1_vecs[1], top_k=2)
    assert hits[0].vector_id == 1
    assert np.isclose(hits[0].score, 1.0, atol=1e-5)
    assert hits[0].metadata["source_url"] == "https://news.example/2"


def test_kb06_persists_atomically_and_reloads_in_sync(tmp_path: Path) -> None:
    idx_path = tmp_path / "articles.faiss"
    meta_path = tmp_path / "articles.meta.json"

    store = FaissVectorStore(
        dimension=EMBEDDING_DIM,
        index_path=idx_path,
        metadata_path=meta_path,
    )
    vecs = _unit_vectors(3, seed=7)
    meta = [
        {"source_url": f"https://example.org/{i}", "headline": f"Article {i}"}
        for i in range(3)
    ]
    store.add(vecs, meta)

    reloaded = FaissVectorStore.load(idx_path, meta_path)
    assert reloaded.vector_count == 3
    assert reloaded.metadata_count == 3
    assert reloaded.is_synced is True
    assert reloaded.get_metadata(2)["headline"] == "Article 2"

    # Corrupt metadata count on disk -> load() must raise IndexSyncError
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    payload["records"].pop()
    meta_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(IndexSyncError):
        FaissVectorStore.load(idx_path, meta_path)


def test_kb06_rolls_back_index_and_metadata_on_persist_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idx_path = tmp_path / "rollback.faiss"
    meta_path = tmp_path / "rollback.meta.json"

    store = FaissVectorStore(
        dimension=EMBEDDING_DIM,
        index_path=idx_path,
        metadata_path=meta_path,
    )
    store.add(_unit_vectors(1, seed=10), [{"source_url": "https://ok.example/0"}])

    import app.kb_06_faiss_index as kb06_mod

    def fail_write(target_path: Path, payload: bytes) -> Path:
        raise OSError("simulated disk full")

    monkeypatch.setattr(kb06_mod, "_write_temp_bytes", fail_write)

    with pytest.raises(OSError, match="simulated disk full"):
        store.add(
            _unit_vectors(2, seed=11),
            [{"source_url": "https://fail.example/1"}, {"source_url": "https://fail.example/2"}],
        )

    assert store.vector_count == 1
    assert store.metadata_count == 1
    assert store.is_synced is True
    assert store.get_metadata(0)["source_url"] == "https://ok.example/0"

    # On-disk files must also remain strictly synchronized at count=1
    reloaded = FaissVectorStore.load(idx_path, meta_path)
    assert reloaded.vector_count == 1
    assert reloaded.metadata_count == 1
    assert reloaded.get_metadata(0)["source_url"] == "https://ok.example/0"


def test_kb06_rejects_invalid_inputs_without_mutating_store() -> None:
    store = FaissVectorStore(dimension=EMBEDDING_DIM)

    # Mismatched count
    with pytest.raises(ValueError, match="must match metadata count"):
        store.add(_unit_vectors(2, seed=1), [{"source_url": "only-one"}])

    # Wrong dimension
    with pytest.raises(ValueError, match="dimension mismatch"):
        store.add(_unit_vectors(1, seed=1, dim=128), [{"source_url": "bad-dim"}])

    # Non-finite vector values
    nan_vec = _unit_vectors(1, seed=1)
    nan_vec[0, 0] = np.nan
    with pytest.raises(ValueError, match="NaN or infinite"):
        store.add(nan_vec, [{"source_url": "bad-nan"}])

    # Non-JSON-serializable metadata
    with pytest.raises(ValueError, match="not JSON-serializable"):
        store.add(_unit_vectors(1, seed=1), [{"bad_obj": object()}])

    assert store.vector_count == 0
    assert store.metadata_count == 0
    assert store.is_synced is True
