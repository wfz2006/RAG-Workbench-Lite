from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path
from typing import Any

import numpy as np

from rag_workbench.config import Settings
from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import Chunk
from rag_workbench.domain.ports import VectorArray
from rag_workbench.infrastructure.lite_tokenizer import LiteTokenizer


class LiteEmbedder:
    """BGE-small-zh-v1.5 ONNX embedder used by the portable lite edition.

    The model is a quantized ONNX export of BAAI/bge-small-zh-v1.5.  It keeps
    the same 512-dimension output as the full model while avoiding torch and
    sentence-transformers at runtime.
    """

    def __init__(self, settings: Settings, model_dir: Path | None = None):
        self.settings = settings
        self.model_dir = Path(model_dir or settings.model_cache)
        self._lock = threading.RLock()
        self._session: Any = None
        self._tokenizer: Any = None
        self._signature_cache: tuple[tuple, str] | None = None

    #: 512-token model window minus the [CLS] and [SEP] the template adds.
    max_content_tokens = 510

    @property
    def signature(self) -> str:
        files = [self.model_dir / name for name in ("config.json", "vocab.txt", "model_quantized.onnx")]
        for path in files:
            if not path.is_file():
                raise AppError("embedding_unavailable", f"缺少轻量嵌入模型文件：{path.name}")
        stamp = tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in files)
        if self._signature_cache is not None and self._signature_cache[0] == stamp:
            return self._signature_cache[1]
        digest = hashlib.sha256()
        for path in files:
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
        digest.update(b"lite-onnx-v3|cls|512|pure-python-wordpiece-casefold-long")
        value = digest.hexdigest()
        self._signature_cache = (stamp, value)
        return value

    def _load(self) -> tuple[Any, Any]:
        with self._lock:
            if self._session is not None:
                return self._session, self._tokenizer
            try:
                import onnxruntime as ort
            except ImportError as exc:  # pragma: no cover - packaging guard
                raise AppError("embedding_unavailable", "轻量嵌入运行库未安装。") from exc
            model = self.model_dir / "model_quantized.onnx"
            vocab_path = self.model_dir / "vocab.txt"
            if not model.is_file() or not vocab_path.is_file():
                raise AppError("embedding_unavailable", "轻量嵌入模型文件不完整。")
            tokenizer = LiteTokenizer(vocab_path)
            options = ort.SessionOptions()
            options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 4)))
            session = ort.InferenceSession(
                str(model), sess_options=options, providers=["CPUExecutionProvider"]
            )
            self._session, self._tokenizer = session, tokenizer
            return session, tokenizer

    def _encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 512), dtype=np.float32)
        session, tokenizer = self._load()
        encodings = tokenizer.encode_batch(texts)
        input_ids = np.asarray([e.ids for e in encodings], dtype=np.int64)
        attention = np.asarray([e.attention_mask for e in encodings], dtype=np.int64)
        types = np.asarray([e.type_ids for e in encodings], dtype=np.int64)
        outputs = session.run(
            ["last_hidden_state"],
            {"input_ids": input_ids, "attention_mask": attention, "token_type_ids": types},
        )
        hidden = np.asarray(outputs[0], dtype=np.float32)
        # BGE models use the CLS token as the sentence embedding.
        vectors = hidden[:, 0, :]
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (vectors / norms).astype(np.float32)

    def encode_documents(self, texts: list[str]) -> VectorArray:
        vectors: list[np.ndarray] = []
        batch = 16
        for start in range(0, len(texts), batch):
            vectors.append(self._encode(texts[start : start + batch]))
        if not vectors:
            return np.empty((0, 512), dtype=np.float32)
        return np.vstack(vectors)

    def encode_query(self, text: str) -> VectorArray:
        # Cover the whole query with token-safe windows; never silently drop its suffix.
        prefix = self.settings.query_instruction
        text = text.strip()
        spans = self._token_spans(text, prefix)
        vectors = self._encode([prefix + text[a:b] for a, b in spans])
        return np.mean(vectors, axis=0, keepdims=True, dtype=np.float32)

    def _token_spans(self, text: str, prefix: str = "") -> list[tuple[int, int]]:
        """Longest character windows whose tokens fit the model, with a small overlap."""
        _session, tokenizer = self._load()
        limit = self.max_content_tokens

        def fits(end: int, start: int) -> bool:
            return len(tokenizer._content_ids(prefix + text[start:end])) <= limit

        if fits(len(text), 0):
            return [(0, len(text))]
        spans: list[tuple[int, int]] = []
        start = 0
        while start < len(text):
            low, high = start + 1, len(text)
            if not fits(low, start):
                raise AppError(
                    "embedding_input_too_long",
                    "检索指令或单个字符超过模型上限，请检查模型配置。",
                )
            while low < high:
                middle = (low + high + 1) // 2
                if fits(middle, start):
                    low = middle
                else:
                    high = middle - 1
            spans.append((start, low))
            if low == len(text):
                break
            start = low - min(self.settings.chunk_overlap, (low - start) // 4)
        return spans

    def fit_chunks(self, chunks: list[Chunk]) -> list[Chunk]:
        fitted: list[Chunk] = []
        for chunk in chunks:
            for start, end in self._token_spans(chunk.text):
                update: dict[str, Any] = {"ordinal": len(fitted)}
                if start != 0 or end != len(chunk.text):
                    update.update(
                        text=chunk.text[start:end],
                        start=chunk.start + start,
                        end=chunk.start + end,
                        id=hashlib.sha256(
                            f"{chunk.id}:{start}:{end}:onnx-v1".encode()
                        ).hexdigest(),
                    )
                fitted.append(chunk.model_copy(update=update))
        return fitted
