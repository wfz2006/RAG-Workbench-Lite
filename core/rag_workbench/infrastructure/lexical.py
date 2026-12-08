import math
import re
from collections import Counter

_CJK = re.compile(r"[\u3400-\u9fff]+")
_ASCII = re.compile(r"c\+\+|==|!=|<=|>=|->|\+\+|--|[A-Za-z_][A-Za-z0-9_]*|\d+")
_COMPOUND = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|\d+\.\d+")
_IDENTIFIER_CODE = re.compile(
    r"(?<![A-Za-z0-9_])("
    r"[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)+"
    r"|[A-Za-z]{2,}\d+[A-Za-z0-9_]*"
    r"|[A-Za-z]+_[A-Za-z0-9_]{3,}"
    r")(?![A-Za-z0-9_])"
)
_GENERIC_VERSION_OR_UNIT = re.compile(
    r"^(?:v\d+(?:\.\d+)?|q[1-4]|h[1-2]|p\d{1,3}|utf-?\d+|iso-?\d+|sha-?\d+|gb\d+)$",
    re.I,
)


def exact_identifier_terms(text: str) -> list[str]:
    """Extract explicit alphanumeric/hyphenated identifiers (e.g. RPT-041, BMS1701A, RAG-Sequence)."""
    terms: list[str] = []
    seen: set[str] = set()
    for match in _IDENTIFIER_CODE.finditer(text or ""):
        raw = match.group(1)
        low = raw.casefold()
        if len(raw) < 4 or low in seen or _GENERIC_VERSION_OR_UNIT.fullmatch(raw):
            continue
        # Hyphenated words without digits are kept only if they carry uppercase/technical form
        # (e.g. RAG-Sequence, Self-RAG, BGE-M3) or multi-segment codes (CN-EXP-02).
        has_digit = any(ch.isdigit() for ch in raw)
        has_upper = any(ch.isupper() for ch in raw)
        if not has_digit and not (has_upper and "-" in raw):
            continue
        seen.add(low)
        terms.append(raw)
    return terms


_ENTITY_ASCII = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9]{2,})(?![A-Za-z0-9_])")
_COMMON_UPPER_WORDS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THAT", "THIS", "WHAT", "HOW", "WHY",
    "WHO", "WHEN", "WHERE", "WHICH", "ARE", "WAS", "WERE", "DOES", "DID",
    "PDF", "TXT", "DOCX", "HTML", "EPUB", "JSON", "HTTP", "HTTPS", "API", "SQL",
    "YES", "NOT", "ALL", "ANY", "ONE", "TWO", "NEW", "OLD", "MAX", "MIN", "AVG",
}


def entity_boost_terms(text: str) -> list[str]:
    """Extract distinctive CamelCase / ALL-CAPS technical names (e.g. GraphRAG, CLIP, LLaMA)."""
    terms: list[str] = []
    seen: set[str] = set()
    for match in _ENTITY_ASCII.finditer(text or ""):
        raw = match.group(1)
        upper = raw.upper()
        if upper in _COMMON_UPPER_WORDS or raw.casefold() in seen:
            continue
        is_all_caps = raw.isupper() and len(raw) >= 4
        is_camel = any(c.islower() for c in raw) and sum(c.isupper() for c in raw) >= 2
        if is_all_caps or is_camel:
            seen.add(raw.casefold())
            terms.append(raw)
    return terms


_EN_STOPWORDS = frozenset(
    {
        "a", "an", "the", "of", "in", "to", "for", "with", "on", "at", "by", "from", "as",
        "is", "are", "was", "were", "be", "been", "being", "do", "does", "did", "have",
        "has", "had", "that", "this", "these", "those", "it", "its", "and", "or", "but",
        "if", "then", "than", "what", "which", "who", "whom", "whose", "where", "when",
        "why", "how", "can", "could", "would", "should", "will", "shall", "may", "might",
        "into", "about", "over", "under", "between", "through", "during", "there", "here",
        "they", "them", "their", "he", "she", "his", "her", "we", "our", "you", "your",
    }
)
_CJK_STOPWORDS = frozenset(
    {
        # Pure grammatical particles / pronouns / interrogative chars
        "的", "了", "呢", "吗", "吧", "啊", "呀", "哦", "嘛", "罢", "么", "什", "怎",
        "哪", "谁", "啥", "请", "问", "把", "被", "将", "向", "往", "从", "自", "于",
        "以", "及", "和", "与", "或", "而", "且", "则", "乃", "之", "其", "所", "也",
        "都", "就", "才", "又", "还", "很", "挺", "蛮", "更", "最", "着", "过", "地",
        "得", "们", "这", "那", "个", "些", "每", "各", "某", "该", "此", "彼", "他",
        "她", "它", "我", "你", "您", "在", "是", "有", "为", "中", "里", "上", "下",
        # High-frequency interrogative / filler bigrams
        "什么", "怎么", "怎样", "哪些", "哪个", "多少", "多久", "为什么", "为何",
        "请问", "是否", "能否", "可以", "如何", "一下", "分别", "以及", "其中",
        "关于", "对于", "作为", "通过", "进行", "里面", "提到", "说明", "介绍",
        "总结", "概括", "的是", "中的", "上的", "下的", "里的", "是个",
    }
)
_BM25_STOPWORDS = _EN_STOPWORDS | _CJK_STOPWORDS


def tokenize(text: str) -> list[str]:
    """Character unigrams/bigrams for Chinese, plus ASCII identifiers, codes, and numbers."""
    text = text.lower()
    tokens: list[str] = []
    for run in _CJK.findall(text):
        tokens.extend(run)
        tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    tokens.extend(_ASCII.findall(text))
    tokens.extend(_COMPOUND.findall(text))
    return tokens


def _query_terms(query: str) -> set[str]:
    """Tokenize a query while dropping pure bilingual stopwords (with lossless fallback)."""
    raw = set(tokenize(query))
    if not raw:
        return raw
    filtered = raw - _BM25_STOPWORDS
    return filtered or raw


class BM25Index:
    """Inverted-index BM25 with precomputed normalized TF weights and bilingual stopword filtering."""

    def __init__(self, texts: list[str], *, k1: float = 1.5, b: float = 0.75):
        self._size = len(texts)
        self._k1, self._b = k1, b
        self._postings: dict[str, list[tuple[int, float]]] = {}
        self._idf: dict[str, float] = {}
        if not texts:
            self._average_length = 0.0
            return
        doc_counters: list[Counter[str]] = [Counter(tokenize(text)) for text in texts]
        lengths = [sum(counter.values()) for counter in doc_counters]
        self._average_length = sum(lengths) / self._size if self._size else 0.0
        avg_len = max(self._average_length, 1e-9)
        k1_plus_1 = k1 + 1.0
        postings = self._postings
        for doc_idx, (counter, length) in enumerate(zip(doc_counters, lengths, strict=True)):
            length_norm = k1 * (1.0 - b + b * length / avg_len)
            for term, freq in counter.items():
                tf_weight = freq * k1_plus_1 / (freq + length_norm)
                bucket = postings.get(term)
                if bucket is None:
                    postings[term] = [(doc_idx, tf_weight)]
                else:
                    bucket.append((doc_idx, tf_weight))
        n_docs = self._size
        self._idf = {
            term: math.log(1.0 + (n_docs - len(plist) + 0.5) / (len(plist) + 0.5))
            for term, plist in postings.items()
        }

    def scores(self, query: str) -> list[float]:
        terms = _query_terms(query)
        if not terms or not self._size:
            return [0.0] * self._size
        result = [0.0] * self._size
        postings = self._postings
        idfs = self._idf
        for term in terms:
            plist = postings.get(term)
            if not plist:
                continue
            idf = idfs[term]
            for doc_idx, tf_weight in plist:
                result[doc_idx] += idf * tf_weight
        return result

    def coverage(self, query: str) -> list[float]:
        terms = _query_terms(query)
        if not terms or not self._size:
            return [0.0] * self._size
        counts = [0] * self._size
        postings = self._postings
        for term in terms:
            plist = postings.get(term)
            if not plist:
                continue
            for doc_idx, _ in plist:
                counts[doc_idx] += 1
        inv_total = 1.0 / len(terms)
        return [count * inv_total for count in counts]

    def coverage_any(self, queries: list[str]) -> list[float]:
        """OR between complete equivalent queries, AND-style coverage within each query."""
        if not self._size:
            return []
        term_groups = [_query_terms(query) for query in queries]
        term_groups = [group for group in term_groups if group]
        if not term_groups:
            return [0.0] * self._size
        best = [0.0] * self._size
        postings = self._postings
        for group in term_groups:
            touched: dict[int, int] = {}
            for term in group:
                plist = postings.get(term)
                if not plist:
                    continue
                for doc_idx, _ in plist:
                    touched[doc_idx] = touched.get(doc_idx, 0) + 1
            inv_total = 1.0 / len(group)
            for doc_idx, hit_count in touched.items():
                cov = hit_count * inv_total
                if cov > best[doc_idx]:
                    best[doc_idx] = cov
        return best


def reciprocal_rank_fusion(
    rankings: list[list[int]], *, k: int = 60, weights: list[float] | None = None
) -> list[int]:
    scores: dict[int, float] = {}
    for position, ranking in enumerate(rankings):
        weight = weights[position] if weights and position < len(weights) else 1.0
        for rank, index in enumerate(ranking, 1):
            scores[index] = scores.get(index, 0.0) + weight / (k + rank)
    return sorted(scores, key=lambda index: (-scores[index], index))
