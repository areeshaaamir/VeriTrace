from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

import faiss
import numpy as np

from app.kb_05_embeddings import EMBEDDING_DIM


class IndexSyncError(RuntimeError):
    """Raised when FAISS vector count and metadata record count fall out of sync."""


@dataclass(frozen=True, slots=True)
class InsertResult:
    """Summary of an atomic vector + metadata insertion."""

    assigned_ids: list[int]
    inserted_count: int
    total_vectors: int
    total_metadata: int


@dataclass(frozen=True, slots=True)
class SearchHit:
    """Single nearest-neighbor search result resolved to its source metadata."""

    vector_id: int
    score: float
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validate_vectors(vectors: np.ndarray, expected_dim: int) -> np.ndarray:
    """Validate and coerce incoming embeddings to contiguous float32 (N, D)."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D embedding array, got shape {arr.shape}.")
    if arr.shape[1] != expected_dim:
        raise ValueError(
            f"Embedding dimension mismatch: expected {expected_dim}, got {arr.shape[1]}."
        )
    if not np.all(np.isfinite(arr)):
        raise ValueError("Embeddings contain NaN or infinite values.")
    return np.ascontiguousarray(arr, dtype=np.float32)


def _clone_and_validate_metadata(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate that every metadata record is a JSON-serializable mapping and deep-copy it."""
    cloned: list[dict[str, Any]] = []
    for idx, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError(f"Metadata record at index {idx} must be a dict.")
        try:
            serialized = json.dumps(record)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Metadata record at index {idx} is not JSON-serializable: {exc}") from exc
        cloned.append(json.loads(serialized))
    return cloned


def _persist_pair_atomically(
    index_path: Path,
    meta_path: Path,
    index: faiss.Index,
    metadata_bytes: bytes,
) -> None:
    """
    Stage both temp files first, then swap them into place. If the second swap
    fails, restore the previous index file so disk state stays strictly synced.
    """
    index_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_index: Path | None = None
    tmp_meta: Path | None = None
    prev_index_backup: bytes | None = None
    index_replaced = False

    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            delete=False,
            dir=index_path.parent,
            prefix=f".{index_path.name}.",
            suffix=".tmp",
        ) as f_idx:
            tmp_index = Path(f_idx.name)
        faiss.write_index(index, str(tmp_index))

        tmp_meta_path = _write_temp_bytes(meta_path, metadata_bytes)
        tmp_meta = tmp_meta_path

        if index_path.exists():
            prev_index_backup = index_path.read_bytes()

        os.replace(tmp_index, index_path)
        tmp_index = None
        index_replaced = True

        os.replace(tmp_meta, meta_path)
        tmp_meta = None
    except Exception:
        if index_replaced and prev_index_backup is not None:
            _atomic_write_bytes(index_path, prev_index_backup)
        elif index_replaced and index_path.exists():
            index_path.unlink(missing_ok=True)
        raise
    finally:
        if tmp_index is not None and tmp_index.exists():
            tmp_index.unlink(missing_ok=True)
        if tmp_meta is not None and tmp_meta.exists():
            tmp_meta.unlink(missing_ok=True)


def _write_temp_bytes(target_path: Path, payload: bytes) -> Path:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            delete=False,
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
        ) as tmp_file:
            tmp_path = Path(tmp_file.name)
            tmp_file.write(payload)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        return tmp_path
    except Exception:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_bytes(target_path: Path, payload: bytes) -> None:
    tmp_path = _write_temp_bytes(target_path, payload)
    try:
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


class FaissVectorStore:
    """
    Synchronized FAISS `IndexFlatIP` vector store paired with article metadata.

    Because KB-05 embeddings are L2-normalized float32 vectors, inner product
    scores directly correspond to cosine similarity. Every insertion updates the
    FAISS index and metadata store atomically (with rollback on error) so
    `vector_count == metadata_count` always holds.
    """

    def __init__(
        self,
        dimension: int = EMBEDDING_DIM,
        index_path: str | Path | None = None,
        metadata_path: str | Path | None = None,
    ) -> None:
        if dimension <= 0:
            raise ValueError("dimension must be a positive integer.")
        if (index_path is None) != (metadata_path is None):
            raise ValueError("index_path and metadata_path must both be provided or both omitted.")

        self.dimension = dimension
        self.index_path = Path(index_path) if index_path is not None else None
        self.metadata_path = Path(metadata_path) if metadata_path is not None else None

        self._lock = threading.RLock()
        self._index: faiss.IndexFlatIP = faiss.IndexFlatIP(dimension)
        self._metadata: list[dict[str, Any]] = []

    @property
    def vector_count(self) -> int:
        with self._lock:
            return int(self._index.ntotal)

    @property
    def metadata_count(self) -> int:
        with self._lock:
            return len(self._metadata)

    @property
    def is_synced(self) -> bool:
        with self._lock:
            return int(self._index.ntotal) == len(self._metadata)

    def assert_synced(self) -> None:
        """Raise `IndexSyncError` if FAISS vector count diverges from metadata count."""
        with self._lock:
            ntotal = int(self._index.ntotal)
            meta_len = len(self._metadata)
            if ntotal != meta_len:
                raise IndexSyncError(
                    f"Vector/metadata count mismatch: index has {ntotal}, metadata has {meta_len}."
                )

    def _persist_locked(self) -> None:
        """Atomically persist both FAISS index and JSON metadata when paths are configured."""
        if self.index_path is None or self.metadata_path is None:
            return

        payload = {
            "dimension": self.dimension,
            "count": len(self._metadata),
            "records": self._metadata,
        }
        metadata_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

        _persist_pair_atomically(self.index_path, self.metadata_path, self._index, metadata_bytes)

    def _rollback_locked(self, prev_ntotal: int, prev_metadata: list[dict[str, Any]]) -> None:
        """Restore FAISS index and metadata state after a failed insertion or persist."""
        current_ntotal = int(self._index.ntotal)
        if current_ntotal > prev_ntotal:
            selector = faiss.IDSelectorRange(prev_ntotal, current_ntotal)
            self._index.remove_ids(selector)
        self._metadata = prev_metadata

    def add(
        self,
        vectors: np.ndarray,
        metadata: Sequence[dict[str, Any]],
    ) -> InsertResult:
        """
        Atomically append dense float32 vectors and their matching metadata records.

        Validates dimensions, finiteness, record count, and JSON serializability
        before mutating state, and rolls back on any error during insertion or
        disk persistence.
        """
        arr = _validate_vectors(vectors, self.dimension)
        if arr.shape[0] != len(metadata):
            raise ValueError(
                f"Vector count ({arr.shape[0]}) must match metadata count ({len(metadata)})."
            )

        cloned_metadata = _clone_and_validate_metadata(metadata)

        with self._lock:
            self.assert_synced()

            if arr.shape[0] == 0:
                return InsertResult(
                    assigned_ids=[],
                    inserted_count=0,
                    total_vectors=int(self._index.ntotal),
                    total_metadata=len(self._metadata),
                )

            prev_ntotal = int(self._index.ntotal)
            prev_metadata = list(self._metadata)

            try:
                self._index.add(arr)
                self._metadata.extend(cloned_metadata)
                self.assert_synced()
                self._persist_locked()
            except Exception:
                self._rollback_locked(prev_ntotal, prev_metadata)
                raise

            assigned_ids = list(range(prev_ntotal, int(self._index.ntotal)))
            return InsertResult(
                assigned_ids=assigned_ids,
                inserted_count=len(assigned_ids),
                total_vectors=int(self._index.ntotal),
                total_metadata=len(self._metadata),
            )

    def get_metadata(self, vector_id: int) -> dict[str, Any]:
        """Resolve a FAISS integer vector ID to a copy of its source article metadata."""
        with self._lock:
            self.assert_synced()
            if vector_id < 0 or vector_id >= len(self._metadata):
                raise IndexError(f"Vector ID {vector_id} out of range (size={len(self._metadata)}).")
            return json.loads(json.dumps(self._metadata[vector_id]))

    def search(self, query_vector: np.ndarray, top_k: int = 5) -> list[SearchHit]:
        """Search nearest neighbors by inner product and resolve IDs to metadata."""
        if top_k <= 0:
            raise ValueError("top_k must be a positive integer.")

        query = _validate_vectors(query_vector, self.dimension)
        if query.shape[0] != 1:
            raise ValueError(f"Expected a single query vector, got {query.shape[0]}.")

        with self._lock:
            self.assert_synced()
            if self._index.ntotal == 0:
                return []

            k = min(top_k, int(self._index.ntotal))
            scores, ids = self._index.search(query, k)

            hits: list[SearchHit] = []
            for score, vec_id in zip(scores[0], ids[0]):
                if vec_id < 0:
                    continue
                hits.append(
                    SearchHit(
                        vector_id=int(vec_id),
                        score=float(score),
                        metadata=json.loads(json.dumps(self._metadata[int(vec_id)])),
                    )
                )
            return hits

    def save(self) -> None:
        """Persist the current FAISS index and metadata records atomically to disk."""
        with self._lock:
            if self.index_path is None or self.metadata_path is None:
                raise ValueError("index_path and metadata_path must be configured to save.")
            self.assert_synced()
            self._persist_locked()

    @classmethod
    def load(
        cls,
        index_path: str | Path,
        metadata_path: str | Path,
    ) -> FaissVectorStore:
        """Load a persisted FAISS index and metadata store, enforcing strict count sync."""
        idx_path = Path(index_path)
        meta_path = Path(metadata_path)

        loaded_index = faiss.read_index(str(idx_path))
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        records = payload.get("records")
        if not isinstance(records, list):
            raise IndexSyncError("Metadata file is missing a valid 'records' list.")

        if int(loaded_index.ntotal) != len(records):
            raise IndexSyncError(
                f"Persisted vector/metadata count mismatch: index has {loaded_index.ntotal}, "
                f"metadata has {len(records)}."
            )

        store = cls(
            dimension=int(loaded_index.d),
            index_path=idx_path,
            metadata_path=meta_path,
        )
        store._index = loaded_index
        store._metadata = _clone_and_validate_metadata(records)
        store.assert_synced()
        return store
