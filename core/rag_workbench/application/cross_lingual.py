"""Bilingual query expansion for paper retrieval over mixed-language corpora."""

import re

from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import RetrievalResult
from rag_workbench.domain.ports import ChatProvider

CJK = re.compile(r"[\u4e00-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")
TRANSLATE_SYSTEM = """Translate the user question into concise, accurate English for document retrieval.
Preserve proper nouns, titles, document codes, chemical formulas, units, numbers, sample IDs and technical terms.
Do not answer the question. Output only one English translation, with no quotes or explanation."""


class QueryTranslator:
    def __init__(self, provider: ChatProvider, *, max_cache: int = 128):
        self.provider = provider
        self.max_cache = max_cache
        self._cache: dict[str, str] = {}
        self._failures: set[str] = set()

    def to_english(self, question: str) -> str | None:
        if not CJK.search(question):
            return None
        if question in self._cache:
            return self._cache[question]
        if question in self._failures:
            return None
        try:
            text = self.provider.complete(TRANSLATE_SYSTEM, question)
        except AppError:
            self._failures.add(question)
            return None
        translation = text.strip().strip('"“”').splitlines()[0].strip() if text.strip() else ""
        if (
            not translation
            or translation == question
            or len(translation) > 2000
            or not LATIN.search(translation)
        ):
            self._failures.add(question)
            return None
        if len(self._cache) >= self.max_cache:
            self._cache.pop(next(iter(self._cache)))
        self._cache[question] = translation
        return translation

    def clear(self) -> None:
        self._cache.clear()
        self._failures.clear()


def merge_bilingual(
    primary: list[RetrievalResult],
    secondary: list[RetrievalResult],
    *,
    per_side: int = 3,
    limit: int = 8,
) -> list[RetrievalResult]:
    """Keep both languages visible to the evidence judge instead of RRF-diluting one side."""
    merged: list[RetrievalResult] = []
    seen: set[str] = set()
    for result in list(primary[:per_side]) + list(secondary[:per_side]):
        if result.chunk.id in seen:
            continue
        seen.add(result.chunk.id)
        merged.append(result)
    return merged[:limit]
