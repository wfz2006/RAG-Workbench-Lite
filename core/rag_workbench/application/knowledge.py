import errno
import hashlib
import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
from filelock import FileLock, Timeout
from pydantic import ValidationError

from rag_workbench.application.query_features import (
    LIMITATION_CONTENT,
    LIMITATION_SECTION,
    METHOD_CONTENT,
    METHOD_SECTION,
    contains_quote,
    question_type,
    structure_intent,
)
from rag_workbench.application.retrieval_expansion import (
    coverage_focus,
    coverage_queries,
    expand_query,
    load_retrieval_expansions,
)
from rag_workbench.config import Settings
from rag_workbench.domain.chemistry import (
    compact_formula_text,
    contains_formula,
    contains_formula_compact,
    formula_boundary_pattern,
    formula_terms,
)
from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import Chunk, Document, ImportFailure, RetrievalResult
from rag_workbench.domain.ports import Embedder, Reranker, VectorArray
from rag_workbench.infrastructure.chunking import split_sections
from rag_workbench.infrastructure.lexical import (
    BM25Index,
    entity_boost_terms,
    exact_identifier_terms,
    reciprocal_rank_fusion,
)
from rag_workbench.infrastructure.parsing import (
    ALLOWED_EXTENSIONS,
    SUPPORTED_FORMATS_LABEL,
    parse_document,
    safe_display_name,
)
from rag_workbench.infrastructure.repository import Repository
from rag_workbench.infrastructure.vector_store import FaissStore, normalized

QUOTE_CONTEXT_LIMIT = 4
TABLE_NUMBER = re.compile(r"(?:table|tab\.?|tabelle|表)\s*0*(\d+)", re.IGNORECASE)


def _lexical_text(chunk: Chunk) -> str:
    parts = [chunk.section or "", chunk.caption or "", chunk.text]
    if chunk.table:
        parts.append(chunk.table[:20_000])
    return "\n".join(part for part in parts if part)


class _SnapshotAux:
    """Cached per-snapshot derived structures reused across queries without rebuilding."""

    __slots__ = (
        "chunks",
        "structure_aware",
        "lexical",
        "lexical_lower",
        "doc_names_lower",
        "chunk_indices",
        "chunks_by_document",
        "chunks_by_ordinal",
        "_compact_formula_texts",
    )

    def __init__(self, chunks: list[Chunk], structure_aware: bool):
        self.chunks = chunks
        self.structure_aware = structure_aware
        lexical_texts = [_lexical_text(chunk) if structure_aware else chunk.text for chunk in chunks]
        self.lexical = BM25Index(lexical_texts)
        self.lexical_lower = [text.casefold() for text in lexical_texts]
        self.doc_names_lower = [chunk.document_name.casefold() for chunk in chunks]
        chunk_indices: dict[str, int] = {}
        chunks_by_document: dict[str, list[Chunk]] = {}
        chunks_by_ordinal: dict[tuple[str, int], Chunk] = {}
        for index, chunk in enumerate(chunks):
            chunk_indices[chunk.id] = index
            chunks_by_document.setdefault(chunk.document_id, []).append(chunk)
            chunks_by_ordinal[(chunk.document_id, chunk.ordinal)] = chunk
        self.chunk_indices = chunk_indices
        self.chunks_by_document = chunks_by_document
        self.chunks_by_ordinal = chunks_by_ordinal
        self._compact_formula_texts: list[str] | None = None

    def compact_formula_texts(self) -> list[str]:
        if self._compact_formula_texts is None:
            self._compact_formula_texts = [
                compact_formula_text((chunk.table or chunk.text) + " " + (chunk.caption or ""))
                for chunk in self.chunks
            ]
        return self._compact_formula_texts


def _table_number(text: str) -> str | None:
    match = TABLE_NUMBER.search(text or "")
    return match.group(1) if match else None


logger = logging.getLogger(__name__)


class KnowledgeService:
    def __init__(
        self,
        settings: Settings,
        embedder: Embedder,
        *,
        reranker: Reranker | None = None,
    ):
        self.settings, self.embedder = settings, embedder
        self.reranker = reranker
        self.expansions = load_retrieval_expansions(settings.retrieval_expansions_path)
        self.root = settings.data_dir.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for folder in ("originals", "trash"):
            (self.root / folder).mkdir(exist_ok=True)
        self.lock = FileLock(self.root / "knowledge.lock", timeout=300)
        self._cache_lock = threading.RLock()
        self._snapshot_cache = None
        self._lexical_cache = None
        self._mention_cache = None
        self._language_cache = None
        with self._locked():
            self.repo = Repository(self.root / "metadata.sqlite3")
            self.store = FaissStore(self.root / "indexes")

    @contextmanager
    def _locked(self):
        try:
            with self.lock:
                yield
        except Timeout as exc:
            raise AppError("knowledge_busy", "知识库正在更新，等待超时，请稍后重试。") from exc

    def _aux(self, chunks: list[Chunk], structure_aware: bool) -> _SnapshotAux:
        with self._cache_lock:
            cached = self._lexical_cache
            if (
                cached is not None
                and cached.chunks is chunks
                and cached.structure_aware == structure_aware
            ):
                return cached
        aux = _SnapshotAux(chunks, structure_aware)
        with self._cache_lock:
            self._lexical_cache = aux
        return aux

    def _mention_patterns(
        self, chunks: list[Chunk], catalog: dict[str, Document]
    ) -> list[tuple[Document, list[re.Pattern[str]]]]:
        with self._cache_lock:
            cached = self._mention_cache
            if cached is not None and cached[0] is chunks:
                return cached[1]
        indexed_ids = {chunk.document_id for chunk in chunks}
        compiled: list[tuple[Document, list[re.Pattern[str]]]] = []
        for doc in catalog.values():
            if doc.status != "ready" or doc.id not in indexed_ids:
                continue
            patterns: list[re.Pattern[str]] = []
            name = doc.name.strip()
            if name:
                prefix = r"(?<![A-Za-z0-9_])" if name[0].isascii() and name[0].isalnum() else ""
                suffix = r"(?![A-Za-z0-9_])" if name[-1].isascii() and name[-1].isalnum() else ""
                patterns.append(re.compile(prefix + re.escape(name) + suffix, re.IGNORECASE))
            stem = Path(name).stem.strip()
            if stem and stem.casefold() != name.casefold():
                if len(stem) >= 3:
                    prefix = r"(?<![A-Za-z0-9_])" if stem[0].isascii() and stem[0].isalnum() else ""
                    suffix = r"(?![A-Za-z0-9_])" if stem[-1].isascii() and stem[-1].isalnum() else ""
                    patterns.append(re.compile(prefix + re.escape(stem) + suffix, re.IGNORECASE))
                    parts = [part for part in re.split(r"[-_\s·]+", stem) if part]
                    joined_len = sum(len(part) for part in parts)
                    if len(parts) >= 2 and joined_len >= 5 and (not stem.isascii() or joined_len >= 6):
                        patterns.append(
                            re.compile(
                                prefix + r"[-_\s·]*".join(re.escape(part) for part in parts) + suffix,
                                re.IGNORECASE,
                            )
                        )
                elif len(stem) >= 2:
                    patterns.append(
                        re.compile(
                            r"[《“\"‘'`]" + re.escape(stem) + r"[》”\"’'`]",
                            re.IGNORECASE,
                        )
                    )
            if patterns:
                compiled.append((doc, patterns))
        with self._cache_lock:
            self._mention_cache = (chunks, compiled)
        return compiled

    def _snapshot(self) -> tuple[list[Chunk], Any, dict[str, Document]]:
        epoch = self.repo.get_state("knowledge_epoch")
        with self._cache_lock:
            if self._snapshot_cache is not None and self._snapshot_cache[0] == epoch:
                return self._snapshot_cache[1], self._snapshot_cache[2], self._snapshot_cache[3]
        snap_epoch, chunks, active, docs = self.repo.read_snapshot()
        catalog = {d.id: d for d in docs}
        with self._cache_lock:
            self._snapshot_cache = (snap_epoch, chunks, active, catalog)
            self._source_catalog = catalog
        return chunks, active, catalog

    def has_english_content(self) -> bool:
        chunks, _, _ = self._snapshot()
        with self._cache_lock:
            if self._language_cache is not None and self._language_cache[0] is chunks:
                return self._language_cache[1]
        english = 0
        for chunk in chunks:
            text = chunk.text
            cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
            latin = len(re.findall(r"[A-Za-z]", text))
            if latin >= 60 and latin > cjk * 2:
                english += 1
                if english >= 5:
                    break
        result = english >= 5
        with self._cache_lock:
            self._language_cache = (chunks, result)
        return result

    @property
    def signature(self) -> str:
        payload = {
            "embedding": self.embedder.signature,
            "size": self.settings.chunk_size,
            "overlap": self.settings.chunk_overlap,
            "chunking_version": 4,
            "pdf_parser": self.settings.pdf_parser,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def _build_limits(self) -> dict[str, int]:
        return {
            "max_upload_mb": self.settings.max_upload_mb,
            "max_text_chars": self.settings.max_text_chars,
            "max_pdf_pages": self.settings.max_pdf_pages,
        }

    def _raw_path(self, document: Document) -> Path:
        if (
            not re.fullmatch(r"[0-9a-f]{64}", document.id)
            or document.extension not in ALLOWED_EXTENSIONS
        ):
            raise AppError("invalid_document", "文档标识无效，请检查元数据。")
        return self.root / "originals" / f"{document.id}{document.extension}"

    def ingest(self, name: str, data: bytes) -> Document:
        document = self.ingest_many([(name, data)])[0]
        if document.status == "failed":
            raise AppError(
                document.error_code or "document_failed",
                document.error or "文档索引失败，请修复后重试。",
            )
        return document

    def ingest_many(self, uploads: list[tuple[str, bytes]]) -> list[Document | ImportFailure]:
        """Isolate rejected uploads, then publish valid files together in one snapshot."""
        try:
            with self._locked():
                catalog = {d.id: d for d in self.repo.documents()}
                selected, staged, pre_parsed = [], {}, {}
                for position, (raw_name, data) in enumerate(uploads, 1):
                    name = f"文件 {position}"
                    try:
                        name = safe_display_name(raw_name)
                        extension = Path(name).suffix.lower()
                        if extension not in ALLOWED_EXTENSIONS:
                            raise AppError(
                                "unsupported_type", f"仅支持 {SUPPORTED_FORMATS_LABEL}。"
                            )
                        if not data or len(data) > self.settings.max_upload_mb * 1024 * 1024:
                            raise AppError("invalid_upload", "上传文件为空或超过大小限制。")
                        identity = hashlib.sha256(data).hexdigest()
                        if identity in staged:
                            selected.append(identity)
                            continue
                        existing = catalog.get(identity)
                        if (
                            existing is not None
                            and existing.status == "ready"
                            and self._raw_matches(existing, data)
                        ):
                            selected.append(identity)
                            continue
                        pre_parsed[identity] = parse_document(name, data, self.settings)
                    except AppError as exc:
                        selected.append(
                            ImportFailure(name=name, error=str(exc), error_code=exc.code)
                        )
                        continue
                    selected.append(identity)
                    document = catalog.get(identity) or Document(
                        id=identity, name=name, extension=extension, size=len(data)
                    )
                    staged[identity] = (
                        document.model_copy(
                            update={"status": "pending", "error": None, "error_code": None}
                        ),
                        data,
                    )
                if (
                    not staged
                    and not any(d.status == "pending" for d in catalog.values())
                    and not self._active_requires_rebuild()
                ):
                    return [catalog[item] if isinstance(item, str) else item for item in selected]
                for identity, (document, data) in staged.items():
                    self.store._durable_write(self._raw_path(document), data)
                    catalog[identity] = document
                    self.repo.save_document(document)
                try:
                    self._rebuild(list(catalog.values()), pre_parsed=pre_parsed)
                except Exception:
                    for document, _ in staged.values():
                        self.repo.save_document(
                            document.model_copy(
                                update={
                                    "status": "pending",
                                    "error": (
                                        "本次索引发布已中止；文档保留待重试。修复索引更新错误后，"
                                        "再次导入或重建会自动处理。"
                                    ),
                                    "error_code": "index_update_aborted",
                                }
                            )
                        )
                    raise
                published = {d.id: d for d in self.repo.documents()}
                return [published[item] if isinstance(item, str) else item for item in selected]
        except AppError:
            raise
        except OSError as exc:
            raise AppError("ingest_failed", self._storage_error_message(exc)) from exc
        except Exception as exc:
            raise AppError(
                "ingest_failed", "文档导入失败，原活动索引未被替换，请检查磁盘后重试。"
            ) from exc

    @staticmethod
    def _storage_error_message(exc: OSError) -> str:
        """Name the real filesystem cause instead of blaming disk health generically."""
        filename = str(getattr(exc, "filename", "") or "")
        if os.name == "nt" and len(filename) >= 260:
            return (
                "文档导入失败：文件路径超过 Windows 260 字符限制。"
                "请把数据目录或 TEMP/TMP/TMPDIR 放到更短的路径（例如 D:\\temp-rag-pytest）后重试。"
            )
        if exc.errno == errno.ENAMETOOLONG or (
            os.name == "nt" and getattr(exc, "winerror", None) in {3, 206}
        ):
            return (
                "文档导入失败：文件路径超过 Windows 260 字符限制。"
                "请把数据目录或 TEMP/TMP/TMPDIR 放到更短的路径（例如 D:\\temp-rag-pytest）后重试。"
            )
        if isinstance(exc, FileNotFoundError):
            return (
                "文档导入失败：写入路径不存在，可能被外部清理或同名目录替换，请重试；"
                "原活动索引未被替换。"
            )
        if isinstance(exc, PermissionError):
            return "文档导入失败：数据目录没有写入权限，或有其他程序占用文件；原活动索引未被替换。"
        if exc.errno == errno.ENOSPC:
            return "文档导入失败：磁盘空间不足，请清理后重试；原活动索引未被替换。"
        return (
            "文档导入失败：写入本地数据目录时出错，请检查磁盘空间与权限后重试；原活动索引未被替换。"
        )

    def _raw_matches(self, document: Document, data: bytes) -> bool:
        try:
            return self._raw_path(document).read_bytes() == data
        except OSError:
            return False

    def _active_requires_rebuild(self) -> bool:
        chunks = self.repo.chunks()
        if not chunks:
            return False
        active = self.repo.get_state("active")
        if not active:
            return True
        try:
            self.store.load(active, chunks, self.signature)
        except AppError as exc:
            # A settings-only mismatch is resolved by the explicit rebuild action.
            return exc.code != "index_incompatible"
        return False

    def _reusable_snapshot(self) -> dict[str, tuple[list[Chunk], VectorArray]]:
        chunks = self.repo.chunks()
        active = self.repo.get_state("active")
        if not chunks or not active or active.get("signature") != self.signature:
            return {}
        if active.get("limits") != self._build_limits():
            return {}
        try:
            index = self.store.load(active, chunks, self.signature)
            vectors = index.reconstruct_n(0, index.ntotal)
        except AppError:
            return {}
        positions: dict[str, list[int]] = {}
        for position, chunk in enumerate(chunks):
            positions.setdefault(chunk.document_id, []).append(position)
        return {
            document_id: ([chunks[i] for i in indexes], vectors[indexes])
            for document_id, indexes in positions.items()
        }

    def _rebuild(
        self,
        documents: list[Document],
        *,
        retry_failed: bool = False,
        pre_parsed: dict[str, list] | None = None,
    ) -> None:
        chunks, arrays, catalog = [], [], []
        reusable = self._reusable_snapshot()
        for document in documents:
            if document.status == "failed" and not retry_failed:
                catalog.append(document)
                continue
            try:
                reused = reusable.get(document.id)
                if document.status == "ready" and reused and reused[0]:
                    try:
                        data = self._raw_path(document).read_bytes()
                    except OSError as exc:
                        raise AppError(
                            "original_missing", "原始文件无法读取，请恢复原件后重试。"
                        ) from exc
                    if hashlib.sha256(data).hexdigest() != document.id:
                        raise AppError("original_corrupt", "原始文件哈希不匹配，请恢复正确原件后重建。")
                    chunks.extend(reused[0])
                    arrays.append(reused[1])
                    catalog.append(
                        document.model_copy(
                            update={"status": "ready", "error": None, "error_code": None}
                        )
                    )
                    continue
                sections = (pre_parsed or {}).get(document.id)
                if sections is None:
                    try:
                        data = self._raw_path(document).read_bytes()
                    except OSError as exc:
                        raise AppError(
                            "original_missing", "原始文件无法读取，请恢复原件后重试。"
                        ) from exc
                    if hashlib.sha256(data).hexdigest() != document.id:
                        raise AppError("original_corrupt", "原始文件哈希不匹配，请恢复正确原件后重建。")
                    sections = parse_document(document.name, data, self.settings)
                engine = next((section.parser for section in sections if section.parser), None)
                current = split_sections(
                    document.id,
                    document.name,
                    sections,
                    self.settings.chunk_size,
                    self.settings.chunk_overlap,
                )
                fit = getattr(self.embedder, "fit_chunks", None)
                if fit:
                    current = fit(current)
                vectors = self.embedder.encode_documents([c.text for c in current])
                chunks.extend(current)
                arrays.append(vectors)
                catalog.append(
                    document.model_copy(
                        update={
                            "status": "ready",
                            "error": None,
                            "error_code": None,
                            "parse_engine": engine,
                        }
                    )
                )
            except AppError as exc:
                if document.status == "ready" or exc.code in {
                    "embedding_unavailable",
                    "invalid_vectors",
                }:
                    raise
                catalog.append(
                    document.model_copy(
                        update={"status": "failed", "error": str(exc), "error_code": exc.code}
                    )
                )
        vectors = np.concatenate(arrays) if arrays else np.empty((0, 1), dtype=np.float32)
        active = self.store.prepare(chunks, vectors, self.signature)
        active["limits"] = self._build_limits()
        self.repo.publish(catalog, chunks, active)
        with self._cache_lock:
            self._snapshot_cache = None
            self._lexical_cache = None
            self._mention_cache = None
        self._auto_prune_indexes()

    def rebuild(self) -> None:
        try:
            with self._locked():
                self._rebuild(self.repo.documents(), retry_failed=True)
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "rebuild_failed", "重建失败，原活动版本保留，请检查原件与磁盘空间。"
            ) from exc

    def delete_many(self, document_ids: list[str]) -> list[str]:
        """Delete multiple documents in one atomic index publish with rollback safety."""
        target_ids = list(dict.fromkeys(doc_id.strip() for doc_id in document_ids if doc_id.strip()))
        if not target_ids:
            raise AppError("invalid_document", "请至少选择一篇要删除的文档。")
        target_set = set(target_ids)
        try:
            with self._locked():
                documents = self.repo.documents()
                targets = [d for d in documents if d.id in target_set]
                if not targets:
                    raise AppError("not_found", "所选文档不存在或已删除。")
                found_ids = {d.id for d in targets}
                chunks = self.repo.chunks()
                any_indexed = any(c.document_id in found_ids for c in chunks)
                active = self.repo.get_state("active") or {}
                if any_indexed:
                    kept, updated = self.store.without_documents(active, chunks, found_ids)
                    updated["limits"] = active.get("limits")
                    self.repo.publish(
                        [d for d in documents if d.id not in found_ids], kept, updated
                    )
                else:
                    for doc in targets:
                        self.repo.delete_unindexed_document(doc.id)
                with self._cache_lock:
                    self._snapshot_cache = None
                    self._lexical_cache = None
                    self._mention_cache = None
                archived: list[Document] = []
                try:
                    for doc in targets:
                        self._archive_original(doc)
                        archived.append(doc)
                except Exception as exc:
                    for done in reversed(archived):
                        trash_file = self.root / "trash" / f"{done.id}{done.extension}"
                        if trash_file.exists():
                            try:
                                trash_file.replace(self._raw_path(done))
                            except OSError:
                                logger.warning("batch delete rollback failed to restore original")
                        (self.root / "trash" / f"{done.id}.json").unlink(missing_ok=True)
                    if any_indexed:
                        self.repo.publish(documents, chunks, active)
                    else:
                        for doc in targets:
                            self.repo.save_document(doc)
                    with self._cache_lock:
                        self._snapshot_cache = None
                        self._lexical_cache = None
                        self._mention_cache = None
                    raise AppError(
                        "delete_failed",
                        "批量删除未完成，文档已保留；请确认回收目录可写且原件未被占用后重试。",
                    ) from exc
                if any_indexed:
                    self._auto_prune_indexes()
                return [doc.id for doc in targets]
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "delete_failed", "批量删除未能完整完成，请刷新列表检查；原件仍保留。"
            ) from exc

    def delete(self, document_id: str) -> None:
        try:
            with self._locked():
                documents = self.repo.documents()
                document = next((d for d in documents if d.id == document_id), None)
                if not document:
                    raise AppError("not_found", "文档不存在或已删除。")
                chunks = self.repo.chunks()
                indexed = any(c.document_id == document_id for c in chunks)
                active = self.repo.get_state("active") or {}
                if indexed:
                    kept, updated = self.store.without_document(active, chunks, document_id)
                    updated["limits"] = active.get("limits")
                    self.repo.publish([d for d in documents if d.id != document_id], kept, updated)
                else:
                    self.repo.delete_unindexed_document(document_id)
                with self._cache_lock:
                    self._snapshot_cache = None
                    self._lexical_cache = None
                    self._mention_cache = None
                try:
                    self._archive_original(document)
                except Exception as exc:
                    self._rollback_delete(document, documents, chunks, active, indexed)
                    raise AppError(
                        "delete_failed",
                        "删除未完成，文档已保留；请确认回收目录可写且原件未被占用后重试。",
                    ) from exc
                if indexed:
                    self._auto_prune_indexes()
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                "delete_failed", "删除未能完整完成，请刷新列表检查；原件仍保留。"
            ) from exc

    def _rollback_delete(
        self,
        document: Document,
        documents: list[Document],
        chunks: list[Chunk],
        active: dict,
        indexed: bool,
    ) -> None:
        try:
            if indexed:
                self.repo.publish(documents, chunks, active)
            else:
                self.repo.save_document(document)
        except Exception as exc:
            raise AppError(
                "delete_failed",
                "删除未完成且状态回滚失败；请刷新列表并检查数据库、索引与原件。",
            ) from exc
        finally:
            # Metadata is written before the move; a failed move leaves it behind.
            (self.root / "trash" / f"{document.id}.json").unlink(missing_ok=True)
            with self._cache_lock:
                self._snapshot_cache = None
                self._lexical_cache = None
                self._mention_cache = None
            self._auto_prune_indexes()

    def _archive_original(self, document: Document) -> None:
        target = self.root / "trash" / f"{document.id}{document.extension}"
        metadata = self.root / "trash" / f"{document.id}.json"
        self.store._durable_write(metadata, document.model_dump_json().encode())
        path = self._raw_path(document)
        if path.exists():
            path.replace(target)

    def restore(self, document_id: str) -> Document:
        try:
            return self._restore(document_id)
        except AppError:
            raise
        except FileNotFoundError as exc:
            raise AppError(
                "original_missing", "回收原件或元数据已丢失，无法恢复；请重新上传原件。"
            ) from exc
        except ValidationError as exc:
            raise AppError(
                "trash_corrupt", "回收元数据损坏，无法恢复；请检查备份或重新上传。"
            ) from exc
        except Exception as exc:
            raise AppError(
                "restore_failed", "恢复未能完成，请检查回收目录权限与磁盘后重试。"
            ) from exc

    def _restore(self, document_id: str) -> Document:
        if not re.fullmatch(r"[0-9a-f]{64}", document_id):
            raise AppError("invalid_document", "请提供完整的文档 SHA-256 ID。")
        with self._locked():
            path = self.root / "trash" / f"{document_id}.json"
            if not path.exists():
                raise AppError("not_found", "回收目录没有此文档。")
            document = Document.model_validate_json(path.read_bytes())
            self._raw_path(document)  # Validate metadata before using its extension.
            data = (self.root / "trash" / f"{document_id}{document.extension}").read_bytes()
            if hashlib.sha256(data).hexdigest() != document_id or document.id != document_id:
                raise AppError("original_corrupt", "回收原件与文档 ID 不符。")
            documents = self.repo.documents()
            if any(d.id == document_id for d in documents):
                raise AppError("document_exists", "文档已在目录中；请先检查其状态，未重复恢复。")
            chunks = self.repo.chunks()
            active = self.repo.get_state("active")
            old_vectors = None
            if chunks:
                if not active:
                    raise AppError("index_corrupt", "活动索引缺失，请先修复索引。")
                index = self.store.load(active, chunks, self.signature)
                old_vectors = index.reconstruct_n(0, index.ntotal)
            elif active:
                self.store.load(active, chunks, active.get("signature", ""))
            sections = parse_document(document.name, data, self.settings)
            current = split_sections(
                document.id,
                document.name,
                sections,
                self.settings.chunk_size,
                self.settings.chunk_overlap,
            )
            if fit := getattr(self.embedder, "fit_chunks", None):
                current = fit(current)
            vectors = self.embedder.encode_documents([c.text for c in current])
            if old_vectors is not None:
                if old_vectors.shape[1] != vectors.shape[1]:
                    raise AppError("dimension_mismatch", "恢复向量与活动索引维度不兼容。")
                vectors = np.concatenate([old_vectors, vectors])
            updated = self.store.prepare(chunks + current, vectors, self.signature)
            updated["limits"] = active.get("limits") if active else self._build_limits()
            engine = next((section.parser for section in sections if section.parser), None)
            restored = document.model_copy(
                update={
                    "status": "ready",
                    "error": None,
                    "error_code": None,
                    "parse_engine": engine,
                }
            )
            raw_path = self._raw_path(document)
            existed = raw_path.exists()
            if existed and raw_path.read_bytes() != data:
                raise AppError("original_corrupt", "目标原件已存在且内容不同，未覆盖。")
            if not existed:
                self.store._durable_write(raw_path, data)
            try:
                self.repo.publish(documents + [restored], chunks + current, updated)
            except Exception:
                if not existed:
                    raw_path.unlink(missing_ok=True)
                raise
            with self._cache_lock:
                self._snapshot_cache = None
                self._lexical_cache = None
                self._mention_cache = None
            self._auto_prune_indexes()
            archive = self.root / "trash" / "restored" / updated["generation"]
            raw = self.root / "trash" / f"{document_id}{document.extension}"
            try:
                archive.mkdir(parents=True, exist_ok=True)
                path.replace(archive / path.name)
                raw.replace(archive / raw.name)
            except OSError:
                # The restored document is already committed; a stale trash copy is harmless.
                logger.warning("restore cleanup failed; trash copy retained")
            return restored

    def list_documents(self) -> list[Document]:
        _, _, catalog = self._snapshot()
        return list(catalog.values())

    def assign_sources(self, metadata: dict[str, tuple[str, int]]) -> None:
        """Trusted metadata connects split source pages, independently of document instructions."""
        with self._locked():
            updates = []
            for document in self.repo.documents():
                if document.id in metadata:
                    group, page = metadata[document.id]
                    updates.append(
                        Document.model_validate(
                            {**document.model_dump(), "source_group": group, "source_page": page}
                        )
                    )
            for document in updates:
                self.repo.save_document(document)
            with self._cache_lock:
                self._snapshot_cache = None
                self._mention_cache = None

    def _auto_prune_indexes(self, keep: int = 2) -> None:
        """Retain active + 1 previous generation so readers stay safe while preventing disk bloat."""
        try:
            self._prune_indexes_unlocked(keep=keep, apply=True)
        except Exception:  # noqa: BLE001 - best-effort cleanup after commit
            logger.warning("auto prune_indexes skipped due to filesystem lock or error")

    def _prune_indexes_unlocked(self, keep: int = 2, *, apply: bool = False) -> list[str]:
        import shutil

        if keep < 1:
            raise AppError("invalid_retention", "至少保留一个索引版本。")
        active = self.repo.get_state("active") or {}
        if self.store.root.is_symlink() or self.store.root.is_junction():
            raise AppError("unsafe_index_path", "不能通过链接目录清理历史索引。")
        root = self.store.root.resolve()
        directories = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        old = []
        protected = {active["generation"]} if active.get("generation") else set()
        for directory in directories:
            if (
                not re.fullmatch(r"[0-9a-f]{32}", directory.name)
                or directory.is_symlink()
                or directory.is_junction()
                or not directory.is_dir()
                or directory.resolve().parent != root
                or {p.name for p in directory.iterdir()} != {"manifest.json", "index.faiss"}
            ):
                continue
            if directory.name in protected:
                continue
            if len(protected) < keep:
                protected.add(directory.name)
                continue
            old.append(directory.name)
            if apply:
                shutil.rmtree(directory.resolve())
        return old

    def prune_indexes(self, keep: int = 2, *, apply: bool = False) -> list[str]:
        with self._locked():
            return self._prune_indexes_unlocked(keep=keep, apply=apply)

    def _spoiler_allowed(self, chunk: Chunk) -> bool:
        limit = self.settings.spoiler_max_page
        if limit is None:
            return True
        page = chunk.page
        if page is None:
            pages = [int(value) for value in re.findall(r"〔p(\d{4,6})〕", chunk.text)]
            page = max(pages) if pages else None
        return page is None or page <= limit

    def _rerank(self, question: str, results: list[RetrievalResult]) -> list[RetrievalResult]:
        if not self.reranker or not self.settings.reranker_model.strip() or len(results) < 2:
            return results
        try:
            scores = self.reranker.score(
                question,
                [_lexical_text(item.chunk)[:4000] for item in results],
            )
        except Exception as exc:
            raise AppError(
                "reranker_failed",
                f"重排模型不可用：{type(exc).__name__}: {str(exc)[:300]}",
            ) from exc
        if len(scores) != len(results):
            raise AppError("reranker_invalid", "重排器返回的分数数量与候选不一致。")
        order = sorted(range(len(results)), key=lambda index: (-scores[index], index))
        return [results[index] for index in order]

    def _structure_ranking(
        self,
        question: str,
        chunks: list[Chunk],
        lexical_scores: list[float],
        pool: int,
        *,
        compact_texts: list[str] | None = None,
        dense_scores: Any = None,
    ) -> tuple[list[int], float]:
        intent = structure_intent(question)
        formulas = formula_terms(question)
        if intent == "general" and not formulas:
            return [], 0.0
        table_number = _table_number(question) if intent == "table" else None
        formula_matchers = [
            (formula.casefold(), formula_boundary_pattern(formula)) for formula in formulas
        ]
        if formula_matchers and compact_texts is None:
            compact_texts = [
                compact_formula_text((chunk.table or chunk.text) + " " + (chunk.caption or ""))
                for chunk in chunks
            ]
        candidates: list[tuple[int, float]] = []
        for index, chunk in enumerate(chunks):
            section = chunk.section or ""
            score = lexical_scores[index]
            if formula_matchers:
                compact = compact_texts[index]
                formula_hits = sum(
                    contains_formula_compact(compact, fl, fp) for fl, fp in formula_matchers
                )
            else:
                formula_hits = 0
            if intent == "general":
                if not formula_hits:
                    continue
                score += 2.5 * formula_hits
                if dense_scores is not None:
                    score += 3.0 * float(dense_scores[index])
                candidates.append((index, score))
                continue
            if intent == "table":
                if chunk.kind != "table":
                    continue
                score += 1.0
                if table_number and table_number in {
                    _table_number(chunk.caption or ""),
                    _table_number(chunk.text[:300]),
                }:
                    score += 2.0
                if re.search(r"table|表", section, re.IGNORECASE):
                    score += 0.1
            elif intent == "figure":
                if chunk.kind != "figure":
                    continue
                score += 1.0
            elif intent == "method":
                if not (METHOD_SECTION.search(section) or METHOD_CONTENT.search(chunk.text[:2000])):
                    continue
                score += 3.0 if METHOD_SECTION.search(section) else 0.3
            elif intent == "limitation":
                if not (
                    LIMITATION_SECTION.search(section)
                    or LIMITATION_CONTENT.search(chunk.text[:2000])
                ):
                    continue
                score += 2.0 if LIMITATION_SECTION.search(section) else 0.3
            score += 2.0 * formula_hits
            if dense_scores is not None:
                score += 2.0 * float(dense_scores[index])
            candidates.append((index, score))
        candidates.sort(key=lambda item: (-item[1], item[0]))
        weight = 0.5 if intent in {"table", "figure"} else 0.6
        if formulas:
            weight = max(weight, 0.8)
        return [index for index, _ in candidates[:pool]], weight

    @staticmethod
    def _exact_identifier_ranking(
        identifiers: list[str],
        chunks: list[Chunk],
        lexical_scores: list[float],
        pool: int,
        *,
        dense_scores: Any = None,
        lower_bodies: list[str] | None = None,
        doc_names_lower: list[str] | None = None,
    ) -> tuple[list[int], set[int], float]:
        if not identifiers:
            return [], set(), 0.0
        term_patterns = [
            (
                term.casefold(),
                re.compile(rf"(?<![a-z0-9_]){re.escape(term.casefold())}(?![a-z0-9_])"),
                re.compile(rf"(?<![a-z0-9]){re.escape(term.casefold())}(?![a-z0-9])"),
            )
            for term in identifiers
        ]
        if lower_bodies is None:
            lower_bodies = [_lexical_text(chunk).casefold() for chunk in chunks]
        if doc_names_lower is None:
            doc_names_lower = [chunk.document_name.casefold() for chunk in chunks]
        raw_hits: list[tuple[int, int, int]] = []
        body_matched: set[int] = set()
        for index in range(len(chunks)):
            body = lower_bodies[index]
            dname = doc_names_lower[index]
            body_hits = sum(1 for low, body_pat, _ in term_patterns if low in body and body_pat.search(body))
            name_hits = sum(1 for low, _, name_pat in term_patterns if low in dname and name_pat.search(dname))
            if body_hits:
                body_matched.add(index)
            if body_hits or name_hits:
                raw_hits.append((body_hits, name_hits, index))
        if not raw_hits:
            return [], body_matched, 0.0
        hit_count = len(body_matched)
        max_lex = max((lexical_scores[idx] for _, _, idx in raw_hits), default=0.0)
        inv_lex = (1.0 / max_lex) if max_lex > 0 else 0.0
        # For document-wide entities (e.g. CLIP / LLaMA / GraphRAG matching dozens or hundreds
        # of chunks in one paper), pure semantic dense similarity must rank chunks within the
        # target document so TF repetition of the entity name does not drown relevant passages.
        if dense_scores is not None and hit_count > 20:
            scored = [
                (
                    1,
                    min(body_hits + name_hits, len(identifiers)),
                    float(dense_scores[idx]),
                    idx,
                )
                for body_hits, name_hits, idx in raw_hits
            ]
        elif dense_scores is not None:
            scored = [
                (
                    body_hits,
                    name_hits,
                    0.55 * float(dense_scores[idx]) + 0.45 * (lexical_scores[idx] * inv_lex),
                    idx,
                )
                for body_hits, name_hits, idx in raw_hits
            ]
        else:
            scored = [
                (body_hits, name_hits, lexical_scores[idx], idx)
                for body_hits, name_hits, idx in raw_hits
            ]
        scored.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
        weight = 1.6 if hit_count > 40 else (1.7 if hit_count > 20 else 1.8)
        return [item[3] for item in scored[:pool]], body_matched, weight

    def _validate_scoped_documents(
        self, document_ids: list[str], catalog: dict[str, Document] | None = None
    ) -> list[Document]:
        source_catalog = catalog if catalog is not None else self._source_catalog
        target_ids = list(dict.fromkeys(doc_id.strip() for doc_id in document_ids if doc_id.strip()))
        if not target_ids:
            raise AppError("invalid_document", "请至少选择一个有效的文档。")
        docs: list[Document] = []
        for doc_id in target_ids:
            doc = source_catalog.get(doc_id)
            if doc is None:
                raise AppError("document_not_found", "指定的文档不存在或已删除。")
            if doc.status != "ready":
                raise AppError("document_not_ready", "指定的文档尚未建立索引，无法阅读。")
            docs.append(doc)
        return docs

    def resolve_mentioned_documents(self, question: str) -> list[Document]:
        if not question or not question.strip():
            return []
        chunks, _, catalog = self._snapshot()
        compiled = self._mention_patterns(chunks, catalog)
        if not compiled:
            return []

        matches: list[tuple[int, int, int, Document]] = []
        for doc, patterns in compiled:
            for pattern in patterns:
                for hit in pattern.finditer(question):
                    start, end = hit.span()
                    matches.append((start, end, end - start, doc))

        if not matches:
            return []

        # Prefer longer matches when spans partially overlap; keep exact-span ties.
        matches.sort(key=lambda item: (-item[2], item[0], item[3].id))
        occupied: list[tuple[int, int]] = []
        chosen: list[tuple[int, Document]] = []
        for start, end, _, doc in matches:
            if any(start < oe and end > os for os, oe in occupied if (start, end) != (os, oe)):
                continue
            occupied.append((start, end))
            chosen.append((start, doc))

        chosen.sort(key=lambda item: (item[0], item[1].id))
        ordered: list[Document] = []
        seen: set[str] = set()
        for _, doc in chosen:
            if doc.id in seen:
                continue
            seen.add(doc.id)
            ordered.append(doc)
        return ordered

    def document_chunks(
        self, document_ids: list[str], *, question: str | None = None
    ) -> tuple[list[Document], list[RetrievalResult]]:
        chunks, active, catalog = self._snapshot()
        docs = self._validate_scoped_documents(document_ids, catalog)
        doc_order = {doc.id: idx for idx, doc in enumerate(docs)}
        aux = self._aux(chunks, self.settings.structure_aware_retrieval)
        chunk_indices = aux.chunk_indices
        scoped_chunks = [
            chunk
            for chunk in chunks
            if chunk.document_id in doc_order and self._spoiler_allowed(chunk)
        ]
        scoped_chunks.sort(key=lambda chunk: (doc_order[chunk.document_id], chunk.ordinal))
        if not scoped_chunks:
            return docs, []

        query_text = (question or "").strip()
        if query_text and active:
            vector_index = self.store.load(active, chunks, self.signature)
            expanded = expand_query(query_text, self.expansions)
            query = normalized(self.embedder.encode_query(expanded.text), 1)
            query_formulas = formula_terms(query_text)
            global_indices = [chunk_indices[chunk.id] for chunk in scoped_chunks]
            dense_scores = np.clip(vector_index.values[global_indices] @ query[0], -1, 1)
            structure_aware = self.settings.structure_aware_retrieval
            lexical_texts = [
                _lexical_text(chunk) if structure_aware else chunk.text
                for chunk in scoped_chunks
            ]
            lexical = BM25Index(lexical_texts)
            lexical_scores = lexical.scores(expanded.text)
            coverage = lexical.coverage_any(
                coverage_queries(coverage_focus(query_text, query_text), self.expansions)
            )
            results = [
                RetrievalResult(
                    chunk=chunk,
                    score=float(dense_scores[pos]),
                    passed_threshold=float(dense_scores[pos])
                    >= self.settings.similarity_threshold,
                    lexical_score=lexical_scores[pos],
                    original_page=catalog[chunk.document_id].source_page,
                    lexical_passed=(
                        lexical_scores[pos] > 0
                        and coverage[pos] >= self.settings.lexical_min_coverage
                    )
                    or (
                        lexical_scores[pos] > 0
                        and any(
                            contains_formula(_lexical_text(chunk), formula)
                            for formula in query_formulas
                        )
                    ),
                    scoped_read=True,
                )
                for pos, chunk in enumerate(scoped_chunks)
            ]
            return docs, results

        results = [
            RetrievalResult(
                chunk=chunk,
                score=1.0,
                passed_threshold=True,
                original_page=catalog[chunk.document_id].source_page,
                scoped_read=True,
            )
            for chunk in scoped_chunks
        ]
        return docs, results

    def retrieve(
        self,
        question: str,
        *,
        coverage_question: str | None = None,
        document_ids: list[str] | None = None,
        top_k: int | None = None,
    ) -> list[RetrievalResult]:
        if not question.strip():
            raise AppError("invalid_question", "问题不能为空。")
        chunks, active, catalog = self._snapshot()
        target_set: set[str] | None = None
        if document_ids is not None:
            docs = self._validate_scoped_documents(document_ids, catalog)
            target_set = {doc.id for doc in docs}
        if not chunks:
            if active:
                self.store.load(active, chunks, active.get("signature", ""))
            return []
        if not active:
            raise AppError("index_corrupt", "文本块存在但活动索引缺失，请重新索引。")
        vector_index = self.store.load(active, chunks, self.signature)
        expanded = expand_query(question, self.expansions)
        query_formulas = formula_terms(question)
        formula_lows = {f.casefold() for f in query_formulas}
        query_identifiers = list(
            dict.fromkeys(
                [
                    term
                    for term in exact_identifier_terms(question)
                    if term.casefold() not in formula_lows
                ]
                + [
                    term
                    for term in entity_boost_terms(question)
                    if term.casefold() not in formula_lows
                ]
            )
        )
        query = normalized(self.embedder.encode_query(expanded.text), 1)
        window = self.settings.retrieval_context_window
        effective_top_k = top_k if top_k is not None else self.settings.top_k
        pool = max(effective_top_k, self.settings.retrieval_candidate_pool)
        fusion_pool = max(pool, 400)
        structure_aware = self.settings.structure_aware_retrieval
        aux = self._aux(chunks, structure_aware)
        chunk_indices = aux.chunk_indices
        exact_body_hits: set[int] = set()
        all_dense: np.ndarray | None = None

        if target_set is None:
            if query.shape[1] != vector_index.d:
                raise AppError("dimension_mismatch", "查询向量维度与索引不一致，请检查模型并重新索引。")
            all_dense = np.clip(vector_index.values @ query[0], -1, 1)
            limit = min(fusion_pool, len(chunks))
            order = np.argsort(-all_dense, kind="stable")[:limit]
            dense_ranking = [int(pos) for pos in order]
            dense_scores = {chunks[idx].id: float(all_dense[idx]) for idx in dense_ranking}
            lexical = aux.lexical
            lexical_scores = lexical.scores(expanded.text)
            coverage = lexical.coverage_any(
                coverage_queries(
                    coverage_focus(coverage_question or question, question), self.expansions
                )
            )
            lexical_ranking = sorted(
                (index for index, score in enumerate(lexical_scores) if score > 0),
                key=lambda index: (-lexical_scores[index], index),
            )[:fusion_pool]
            rankings = [dense_ranking[:fusion_pool]]
            ranking_weights = [1.0]
            if lexical_ranking:
                rankings.append(lexical_ranking)
                ranking_weights.append(1.0)
            if query_identifiers:
                exact_ranking, exact_body_hits, exact_weight = self._exact_identifier_ranking(
                    query_identifiers,
                    chunks,
                    lexical_scores,
                    pool,
                    dense_scores=all_dense,
                    lower_bodies=aux.lexical_lower,
                    doc_names_lower=aux.doc_names_lower,
                )
                if exact_ranking:
                    rankings.append(exact_ranking)
                    ranking_weights.append(exact_weight)
            if lexical_ranking:
                max_lex = lexical_scores[lexical_ranking[0]]
                ref_lex = (
                    lexical_scores[lexical_ranking[min(9, len(lexical_ranking) - 1)]]
                    if len(lexical_ranking) >= 4
                    else 0.0
                )
                # Score-aware rescue: when top BM25 hits stand sharply above background
                # (e.g. distinctive proper nouns or rare codes), prevent two mediocre
                # rankings from drowning an overwhelming lexical #1. If explicit
                # identifiers matched chunks, restrict standout boost to those matches so
                # generic-word docs cannot hijack a cross-lingual entity query.
                if max_lex >= 18.0 and (ref_lex == 0.0 or max_lex >= 1.75 * ref_lex):
                    standout = [
                        idx
                        for idx in lexical_ranking[:10]
                        if lexical_scores[idx] >= max(18.0, 0.65 * max_lex)
                        and (not exact_body_hits or idx in exact_body_hits)
                    ]
                    if standout:
                        rankings.append(standout)
                        ranking_weights.append(1.3)
            if structure_aware:
                structure_ranking, structure_weight = self._structure_ranking(
                    question,
                    chunks,
                    lexical_scores,
                    pool,
                    compact_texts=aux.compact_formula_texts() if query_formulas else None,
                    dense_scores=all_dense,
                )
                if len(structure_ranking) >= 3:
                    rankings.append(structure_ranking)
                    ranking_weights.append(structure_weight)
        else:
            scoped_positions = [
                index for index, chunk in enumerate(chunks) if chunk.document_id in target_set
            ]
            if not scoped_positions:
                return []
            scoped_chunks = [chunks[index] for index in scoped_positions]
            scoped_vectors = vector_index.values[scoped_positions]
            scoped_scores = np.clip(scoped_vectors @ query[0], -1, 1)
            limit = min(fusion_pool, len(scoped_chunks))
            order = np.argsort(-scoped_scores, kind="stable")[:limit]
            dense_scores = {}
            dense_ranking = []
            for pos in order:
                local_idx = int(pos)
                global_idx = scoped_positions[local_idx]
                score = float(scoped_scores[local_idx])
                dense_scores[chunks[global_idx].id] = score
                dense_ranking.append(global_idx)
            scoped_lexical_texts = [
                _lexical_text(chunk) if structure_aware else chunk.text
                for chunk in scoped_chunks
            ]
            scoped_lexical = BM25Index(scoped_lexical_texts)
            scoped_lexical_scores = scoped_lexical.scores(expanded.text)
            scoped_coverage = scoped_lexical.coverage_any(
                coverage_queries(
                    coverage_focus(coverage_question or question, question), self.expansions
                )
            )
            lexical_scores = [0.0] * len(chunks)
            coverage = [0.0] * len(chunks)
            for local_idx, global_idx in enumerate(scoped_positions):
                lexical_scores[global_idx] = scoped_lexical_scores[local_idx]
                coverage[global_idx] = scoped_coverage[local_idx]
            lexical_ranking = sorted(
                (
                    scoped_positions[local_idx]
                    for local_idx, score in enumerate(scoped_lexical_scores)
                    if score > 0
                ),
                key=lambda index: (-lexical_scores[index], index),
            )[:fusion_pool]
            rankings = [dense_ranking[:fusion_pool]]
            ranking_weights = [1.0]
            if lexical_ranking:
                rankings.append(lexical_ranking)
                ranking_weights.append(1.0)
            if query_identifiers:
                exact_local, exact_local_body, exact_weight = self._exact_identifier_ranking(
                    query_identifiers,
                    scoped_chunks,
                    scoped_lexical_scores,
                    pool,
                    dense_scores=scoped_scores,
                    lower_bodies=[aux.lexical_lower[idx] for idx in scoped_positions],
                    doc_names_lower=[aux.doc_names_lower[idx] for idx in scoped_positions],
                )
                if exact_local:
                    rankings.append([scoped_positions[local_idx] for local_idx in exact_local])
                    ranking_weights.append(exact_weight)
                    exact_body_hits = {scoped_positions[local_idx] for local_idx in exact_local_body}
            if lexical_ranking:
                max_lex = lexical_scores[lexical_ranking[0]]
                ref_lex = (
                    lexical_scores[lexical_ranking[min(9, len(lexical_ranking) - 1)]]
                    if len(lexical_ranking) >= 4
                    else 0.0
                )
                if max_lex >= 18.0 and (ref_lex == 0.0 or max_lex >= 1.75 * ref_lex):
                    standout = [
                        idx
                        for idx in lexical_ranking[:10]
                        if lexical_scores[idx] >= max(18.0, 0.65 * max_lex)
                        and (not exact_body_hits or idx in exact_body_hits)
                    ]
                    if standout:
                        rankings.append(standout)
                        ranking_weights.append(1.3)
            if structure_aware:
                struct_local, structure_weight = self._structure_ranking(
                    question,
                    scoped_chunks,
                    scoped_lexical_scores,
                    pool,
                    compact_texts=(
                        [aux.compact_formula_texts()[idx] for idx in scoped_positions]
                        if query_formulas
                        else None
                    ),
                    dense_scores=scoped_scores,
                )
                if len(struct_local) >= 3:
                    rankings.append([scoped_positions[local_idx] for local_idx in struct_local])
                    ranking_weights.append(structure_weight)

        fused = [
            index
            for index in reciprocal_rank_fusion(
                rankings,
                weights=ranking_weights,
            )
            if self._spoiler_allowed(chunks[index])
        ]
        # Keep whole-library top-k diverse so a single long paper or compiled book
        # cannot monopolize all slots while still giving the lead document solid depth.
        if target_set is None and effective_top_k >= 3:
            max_per_doc = max(2, (effective_top_k + 1) // 2)
            diverse: list[int] = []
            deferred: list[int] = []
            doc_counts: dict[str, int] = {}
            seen_sigs: set[str] = set()
            for index in fused:
                chunk = chunks[index]
                sig = re.sub(r"\s+", "", chunk.text)[:120]
                if sig and sig in seen_sigs:
                    deferred.append(index)
                    continue
                if doc_counts.get(chunk.document_id, 0) < max_per_doc:
                    diverse.append(index)
                    doc_counts[chunk.document_id] = doc_counts.get(chunk.document_id, 0) + 1
                    if sig:
                        seen_sigs.add(sig)
                    if len(diverse) >= effective_top_k:
                        break
                else:
                    deferred.append(index)
            if len(diverse) < effective_top_k:
                for index in deferred:
                    if index not in diverse:
                        diverse.append(index)
                        if len(diverse) >= effective_top_k:
                            break
            chosen_indices = diverse[:effective_top_k]
        else:
            chosen_indices = fused[:effective_top_k]
        chunks_by_document = aux.chunks_by_document
        chunks_by_ordinal = aux.chunks_by_ordinal

        def dense_score(chunk: Chunk) -> float:
            score = dense_scores.get(chunk.id)
            if score is None:
                idx = chunk_indices[chunk.id]
                if all_dense is not None:
                    score = float(all_dense[idx])
                else:
                    vector = vector_index.reconstruct(int(idx))
                    score = float(np.clip(np.dot(vector, query[0]), -1, 1))
                dense_scores[chunk.id] = score
            return score

        primary = [
            RetrievalResult(
                chunk=chunks[index],
                score=dense_score(chunks[index]),
                passed_threshold=(
                    dense_score(chunks[index]) >= self.settings.similarity_threshold
                ),
                lexical_score=lexical_scores[index],
                original_page=catalog[chunks[index].document_id].source_page,
                lexical_passed=(
                    lexical_scores[index] > 0
                    and coverage[index] >= self.settings.lexical_min_coverage
                )
                or (index in exact_body_hits and lexical_scores[index] > 0)
                or (
                    lexical_scores[index] > 0
                    and any(
                        contains_formula(_lexical_text(chunks[index]), formula)
                        for formula in query_formulas
                    )
                ),
            )
            for index in chosen_indices
        ]
        primary = self._rerank(question, primary)
        if not window:
            return primary
        selected = {item.chunk.id: item for item in primary}
        neighborhoods = []
        context_limit = len(primary) + 20
        if question_type(coverage_question or question) == "quote":
            seeds = {}
            for seed in primary:
                if seed.eligible:
                    seeds.setdefault(seed.chunk.document_id, seed)
            quote_candidates = [
                (chunk, dense_score(chunk), seeds[document_id])
                for document_id in seeds
                for chunk in chunks_by_document.get(document_id, [])
                if contains_quote(chunk.text)
                and self._spoiler_allowed(chunk)
                and (chunk.id not in selected or not selected[chunk.id].eligible)
            ]
            quote_candidates.sort(key=lambda item: (-item[1], item[0].id))
            for chunk, score, seed in quote_candidates[:QUOTE_CONTEXT_LIMIT]:
                if chunk.id in selected:
                    selected[chunk.id].context_for = seed.chunk.id
                    continue
                index = chunk_indices[chunk.id]
                selected[chunk.id] = RetrievalResult(
                    chunk=chunk,
                    score=score,
                    passed_threshold=score >= self.settings.similarity_threshold,
                    context_for=seed.chunk.id,
                    original_page=catalog[chunk.document_id].source_page,
                    lexical_score=lexical_scores[index],
                    lexical_passed=lexical_scores[index] > 0
                    and coverage[index] >= self.settings.lexical_min_coverage,
                )
        for seed in [item for item in primary if item.eligible]:
            neighbors = []
            for distance in range(1, window + 1):
                for ordinal in (seed.chunk.ordinal - distance, seed.chunk.ordinal + distance):
                    neighbor = chunks_by_ordinal.get((seed.chunk.document_id, ordinal))
                    if (
                        neighbor is not None
                        and neighbor.id != seed.chunk.id
                        and self._spoiler_allowed(neighbor)
                    ):
                        neighbors.append((neighbor, dense_score(neighbor)))
            source = catalog[seed.chunk.document_id]
            if source.source_group is not None and source.source_page is not None:
                adjacent = sorted(
                    (
                        d
                        for d in catalog.values()
                        if d.source_group == source.source_group
                        and d.source_page is not None
                        and 0 < abs(d.source_page - source.source_page) <= window
                        and (target_set is None or d.id in target_set)
                    ),
                    key=lambda d: (
                        abs(d.source_page - source.source_page),
                        d.source_page,
                        d.id,
                    ),
                )
                for other in adjacent:
                    page_chunks = [
                        chunk
                        for chunk in chunks_by_document.get(other.id, [])
                        if self._spoiler_allowed(chunk)
                    ]
                    if page_chunks:
                        # One adjoining boundary, never an entire adjacent page document.
                        boundary = max if other.source_page < source.source_page else min
                        chunk = boundary(page_chunks, key=lambda item: item.ordinal)
                        neighbors.append((chunk, dense_score(chunk)))
            neighbors.sort(key=lambda pair: -pair[1])
            outside = []
            for chunk, score in neighbors:
                if chunk.id in selected:
                    if not selected[chunk.id].eligible:
                        selected[chunk.id].context_for = seed.chunk.id
                else:
                    outside.append((chunk, score))
            neighborhoods.append((seed, iter(outside)))
        # Diagnostic primary candidates do not consume the separate 20-neighbor budget.
        while neighborhoods and len(selected) < context_limit:
            remaining = []
            for seed, neighbors in neighborhoods:
                for chunk, score in neighbors:
                    if chunk.id in selected:
                        if not selected[chunk.id].eligible:
                            selected[chunk.id].context_for = seed.chunk.id
                        continue
                    source = catalog[chunk.document_id]
                    selected[chunk.id] = RetrievalResult(
                        chunk=chunk,
                        score=score,
                        passed_threshold=score >= self.settings.similarity_threshold,
                        context_for=seed.chunk.id,
                        original_page=source.source_page,
                        lexical_score=lexical_scores[chunk_indices[chunk.id]],
                        lexical_passed=(
                            lexical_scores[chunk_indices[chunk.id]] > 0
                            and coverage[chunk_indices[chunk.id]]
                            >= self.settings.lexical_min_coverage
                        ),
                    )
                    remaining.append((seed, neighbors))
                    break
                if len(selected) >= context_limit:
                    break
            neighborhoods = remaining
        return list(selected.values())

    def stats(self) -> dict[str, Any]:
        chunks, active, catalog = self._snapshot()
        documents = list(catalog.values())
        status = "ready" if chunks else "empty"
        error = None
        if chunks or active:
            try:
                signature = self.signature if chunks else active.get("signature", "")
                self.store.load(active or {}, chunks, signature)
            except AppError as exc:
                status = "incompatible" if exc.code == "index_incompatible" else "corrupt"
                error = str(exc)
        return {
            "documents": len(documents),
            "chunks": len(chunks),
            "index_status": status,
            "embedding_model": self.settings.embedding_model,
            "error": error,
            "failed_documents": sum(d.status == "failed" for d in documents),
        }
