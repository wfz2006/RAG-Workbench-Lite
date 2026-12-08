"""Immutable, checksummed vector generations backed by NumPy.

The portable lite edition stores normalized float32 vectors in a plain binary
file instead of a FAISS index, which removes a ~66 MB native dependency while
keeping the same public API (`FaissStore`) and the same on-disk layout
(`manifest.json` + `index.faiss`) used by the full edition.
"""

import hashlib
import json
import os
import re
import threading
import uuid
from pathlib import Path

import numpy as np

from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import Chunk
from rag_workbench.domain.ports import VectorArray


def digest_chunks(chunks: list[Chunk]) -> str:
    return hashlib.sha256("\n".join(c.model_dump_json() for c in chunks).encode()).hexdigest()


def normalized(vectors: VectorArray, rows: int | None = None) -> VectorArray:
    values = np.array(vectors, dtype=np.float32, order="C", copy=True)
    if (
        values.ndim != 2
        or values.shape[1] < 1
        or not np.isfinite(values).all()
        or (rows is not None and values.shape[0] != rows)
    ):
        raise AppError("invalid_vectors", "向量形状或数值无效，请检查 Embedding Provider。")
    if values.shape[0]:
        norms = np.linalg.norm(values, axis=1)
        if np.any(norms < 1e-12):
            raise AppError("invalid_vectors", "Embedding 返回零向量，无法构建余弦索引。")
        values /= norms.reshape(-1, 1)
    return values


class NumpyIndex:
    """Minimal stand-in for ``faiss.IndexFlatIP`` over normalized vectors."""

    __slots__ = ("values",)

    def __init__(self, values: np.ndarray):
        self.values = np.ascontiguousarray(values, dtype=np.float32)

    @property
    def d(self) -> int:
        return int(self.values.shape[1]) if self.values.ndim == 2 else 0

    @property
    def ntotal(self) -> int:
        return int(self.values.shape[0]) if self.values.ndim == 2 else 0

    def reconstruct(self, key: int) -> np.ndarray:
        """Return one vector as shape ``(d,)``, mirroring ``faiss.IndexFlat.reconstruct``."""
        if key < 0 or key >= self.ntotal:
            raise IndexError("vector index out of range")
        return np.array(self.values[key], dtype=np.float32, copy=True)

    def reconstruct_n(self, start: int, n: int) -> np.ndarray:
        """Return ``n`` vectors from ``start``; the second argument is a count, as in FAISS."""
        if start < 0 or n < 0 or start + n > self.ntotal:
            raise IndexError("vector range out of range")
        return np.array(self.values[start : start + n], dtype=np.float32, copy=True)


class FaissStore:
    """Kept under the historical name so KnowledgeService needs no changes."""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self._cache = None
        self._cache_lock = threading.RLock()

    def prepare(self, chunks: list[Chunk], vectors: VectorArray, signature: str) -> dict:
        values = normalized(vectors, len(chunks))
        generation = uuid.uuid4().hex
        directory = self.root / generation
        directory.mkdir()
        index_bytes = values.tobytes(order="C")
        manifest = {
            "version": 2,
            "signature": signature,
            "dimension": int(values.shape[1]),
            "count": int(values.shape[0]),
            "chunk_ids": [c.id for c in chunks],
            "chunks_sha256": digest_chunks(chunks),
            "index_sha256": hashlib.sha256(index_bytes).hexdigest(),
        }
        self._durable_write(directory / "index.faiss", index_bytes)
        payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode()
        self._durable_write(directory / "manifest.json", payload)
        return {
            "generation": generation,
            "signature": signature,
            "count": len(chunks),
            "manifest_sha256": hashlib.sha256(payload).hexdigest(),
        }

    @staticmethod
    def _durable_write(path: Path, data: bytes) -> None:
        temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def load(self, active: dict, chunks: list[Chunk], signature: str) -> NumpyIndex:
        try:
            generation = active["generation"]
            if not re.fullmatch(r"[0-9a-f]{32}", generation):
                raise ValueError("invalid generation")
            directory = self.root / generation
            stamp = tuple(
                (p.stat().st_mtime_ns, p.stat().st_size, p.stat().st_ctime_ns)
                for p in [directory / "manifest.json", directory / "index.faiss"]
            )
            key = (json.dumps(active, sort_keys=True), signature, stamp)
            with self._cache_lock:
                if self._cache is not None and self._cache[0] == key and self._cache[1] is chunks:
                    return self._cache[2]
            payload = (directory / "manifest.json").read_bytes()
            if hashlib.sha256(payload).hexdigest() != active["manifest_sha256"]:
                raise ValueError("manifest checksum mismatch")
            manifest = json.loads(payload)
            if active["signature"] != signature or manifest["signature"] != signature:
                raise AppError("index_incompatible", "索引与模型或分块设置不兼容，请重新索引。")
            if (
                manifest["version"] != 2
                or manifest["chunk_ids"] != [c.id for c in chunks]
                or manifest["chunks_sha256"] != digest_chunks(chunks)
                or active["count"] != len(chunks)
            ):
                raise ValueError("metadata mismatch")
            data = (directory / "index.faiss").read_bytes()
            if hashlib.sha256(data).hexdigest() != manifest["index_sha256"]:
                raise ValueError("index checksum mismatch")
            dimension, count = int(manifest["dimension"]), int(manifest["count"])
            if dimension < 1 or count != len(chunks) or len(data) != dimension * count * 4:
                raise ValueError("index dimension or size mismatch")
            values = np.frombuffer(data, dtype=np.float32).reshape(count, dimension)
            if not np.isfinite(values).all():
                raise ValueError("index contains non-finite values")
            index = NumpyIndex(values)
            with self._cache_lock:
                self._cache = (key, chunks, index)
            return index
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "index_corrupt", "索引缺失、损坏或与元数据不一致，请重新建立索引。"
            ) from exc

    def search(
        self,
        active: dict,
        chunks: list[Chunk],
        signature: str,
        query: VectorArray,
        top_k: int,
    ) -> list[tuple[Chunk, float]]:
        index = self.load(active, chunks, signature)
        return self.search_loaded(index, chunks, query, top_k)

    def without_documents(
        self, active: dict, chunks: list[Chunk], document_ids: set[str]
    ) -> tuple[list[Chunk], dict]:
        """Rebuild a filtered snapshot excluding multiple documents in a single index write."""
        signature = active.get("signature", "")
        index = self.load(active, chunks, signature)
        positions = [i for i, chunk in enumerate(chunks) if chunk.document_id not in document_ids]
        kept = [chunks[i] for i in positions]
        vectors = index.reconstruct_n(0, index.ntotal)[positions]
        return kept, self.prepare(kept, vectors, signature)

    def without_document(
        self, active: dict, chunks: list[Chunk], document_id: str
    ) -> tuple[list[Chunk], dict]:
        """Rebuild a filtered snapshot from validated vectors, without raw files/model loading."""
        return self.without_documents(active, chunks, {document_id})

    @staticmethod
    def search_loaded(
        index: NumpyIndex, chunks: list[Chunk], query: VectorArray, top_k: int
    ) -> list[tuple[Chunk, float]]:
        """Search a snapshot already validated by load, without validating it a second time."""
        values = normalized(query, 1)
        if values.shape[1] != index.d:
            raise AppError("dimension_mismatch", "查询向量维度与索引不一致，请检查模型并重新索引。")
        limit = min(top_k, len(chunks))
        if limit <= 0 or index.ntotal == 0:
            return []
        scores = index.values @ values[0]
        # Stable sort keeps the original chunk order for equal scores.
        order = np.argsort(-scores, kind="stable")[:limit]
        return [
            (chunks[int(position)], float(np.clip(scores[int(position)], -1, 1)))
            for position in order
        ]
