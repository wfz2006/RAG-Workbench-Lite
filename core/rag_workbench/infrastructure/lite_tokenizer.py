"""Pure-Python BERT WordPiece tokenizer for the portable lite edition.

It reproduces the behaviour of the ``tokenizer.json`` shipped with
BAAI/bge-small-zh-v1.5 (BertNormalizer + BertPreTokenizer + WordPiece +
``[CLS] ... [SEP]`` template) without the Rust ``tokenizers`` wheel, which
removes ~11 MB of native dependencies from the portable package.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from pathlib import Path

from .lite_unicode_tables import (
    CJK_RANGES,
    DROP_RANGES,
    SEPARATOR_RANGES,
    WHITESPACE_RANGES,
)

PAD_ID = 0
UNK_ID = 100
CLS_ID = 101
SEP_ID = 102
MAX_LENGTH = 512
MAX_INPUT_CHARS_PER_WORD = 100

# Added (special) tokens are matched on the raw text, before normalization.
_SPECIAL_TOKENS = {"[PAD]": 0, "[UNK]": 100, "[CLS]": 101, "[SEP]": 102, "[MASK]": 103}
_SPECIAL_RE = re.compile(
    "|".join(re.escape(token) for token in sorted(_SPECIAL_TOKENS, key=len, reverse=True))
)


def _range_membership(ranges: tuple[tuple[int, int], ...]):
    """Return a fast ``code -> bool`` membership test for inclusive ranges."""
    starts = [low for low, _ in ranges]

    def contains(code: int) -> bool:
        index = bisect_right(starts, code) - 1
        return index >= 0 and code <= ranges[index][1]

    return contains


# Exact tables measured against tokenizers 0.23.3 (BertNormalizer +
# BertPreTokenizer): whitespace is mapped to " " first, dropped code points are
# removed, remaining CJK code points get surrounding spaces, and the separator
# table isolates pre-tokenizer splits (it matches an older Unicode P* table, so
# it must not be recomputed from Python's unicodedata).
_is_whitespace = _range_membership(WHITESPACE_RANGES)
_is_dropped = _range_membership(DROP_RANGES)
_is_cjk = _range_membership(CJK_RANGES)
_is_separator = _range_membership(SEPARATOR_RANGES)


def _is_punctuation(char: str) -> bool:
    return _is_separator(ord(char))


def _normalize(text: str) -> str:
    """BertNormalizer(clean_text, handle_chinese_chars), no lowercasing/accents."""
    spaced: list[str] = []
    for char in text:
        code = ord(char)
        if _is_whitespace(code):
            spaced.append(" ")
        elif _is_dropped(code):
            continue
        elif _is_cjk(code):
            spaced.extend((" ", char, " "))
        else:
            spaced.append(char)
    return "".join(spaced)


def _pre_tokenize(text: str) -> list[str]:
    """BertPreTokenizer: split on whitespace (dropped) and punctuation (kept)."""
    words: list[str] = []
    buffer: list[str] = []
    for char in text:
        if char == " ":
            if buffer:
                words.append("".join(buffer))
                buffer = []
        elif _is_punctuation(char):
            if buffer:
                words.append("".join(buffer))
                buffer = []
            words.append(char)
        else:
            buffer.append(char)
    if buffer:
        words.append("".join(buffer))
    return words


class Encoding:
    __slots__ = ("ids", "attention_mask", "type_ids")

    def __init__(self, ids: list[int]):
        self.ids = ids
        self.attention_mask = [1] * len(ids)
        self.type_ids = [0] * len(ids)


class LiteTokenizer:
    def __init__(self, vocab_path: Path):
        vocab: dict[str, int] = {}
        with Path(vocab_path).open("r", encoding="utf-8") as stream:
            for index, line in enumerate(stream):
                token = line.rstrip("\n")
                if token:
                    vocab.setdefault(token, index)
        if not vocab:
            raise ValueError("empty vocabulary")
        self.vocab = vocab

    def _wordpiece_segment(self, word: str) -> list[int]:
        chars = list(word)
        ids: list[int] = []
        start = 0
        while start < len(chars):
            end = len(chars)
            found: int | None = None
            while start < end:
                piece = "".join(chars[start:end])
                if start:
                    piece = "##" + piece
                value = self.vocab.get(piece)
                if value is not None:
                    found = value
                    break
                end -= 1
            if found is None:
                return [UNK_ID]
            ids.append(found)
            start = end
        return ids

    def _wordpiece(self, word: str) -> list[int]:
        # Long unspaced tokens (DNA sequences, hashes, barcodes, URLs) used to collapse
        # entirely to a single [UNK]; slice them into MAX_INPUT_CHARS_PER_WORD windows
        # so subword semantics are preserved.
        if len(word) > MAX_INPUT_CHARS_PER_WORD:
            ids: list[int] = []
            for offset in range(0, len(word), MAX_INPUT_CHARS_PER_WORD):
                ids.extend(self._wordpiece(word[offset : offset + MAX_INPUT_CHARS_PER_WORD]))
            return ids
        ids = self._wordpiece_segment(word)
        if ids == [UNK_ID]:
            lowered = word.lower()
            if lowered != word:
                lowered_ids = self._wordpiece_segment(lowered)
                if lowered_ids != [UNK_ID]:
                    return lowered_ids
        return ids

    def _content_ids(self, text: str) -> list[int]:
        ids: list[int] = []
        position = 0
        for match in _SPECIAL_RE.finditer(text):
            if match.start() > position:
                ids.extend(self._plain_ids(text[position : match.start()]))
            ids.append(_SPECIAL_TOKENS[match.group()])
            position = match.end()
        if position < len(text):
            ids.extend(self._plain_ids(text[position:]))
        return ids

    def _plain_ids(self, text: str) -> list[int]:
        ids: list[int] = []
        for word in _pre_tokenize(_normalize(text)):
            ids.extend(self._wordpiece(word))
        return ids

    def encode(self, text: str, max_length: int = MAX_LENGTH) -> Encoding:
        content = self._content_ids(text or "")[: max(0, max_length - 2)]
        return Encoding([CLS_ID, *content, SEP_ID])

    def encode_batch(self, texts: list[str], max_length: int = MAX_LENGTH) -> list[Encoding]:
        encodings = [self.encode(text, max_length) for text in texts]
        width = max((len(item.ids) for item in encodings), default=0)
        for item in encodings:
            padding = width - len(item.ids)
            if padding:
                item.ids.extend([PAD_ID] * padding)
                item.attention_mask.extend([0] * padding)
                item.type_ids.extend([0] * padding)
        return encodings
