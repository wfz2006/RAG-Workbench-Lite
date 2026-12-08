import hashlib
import re

from rag_workbench.domain.models import Chunk, Section

PAGE_MARKER = re.compile(r"〔p(\d{4,6})〕")


def split_sections(
    document_id: str,
    name: str,
    sections: list[Section],
    size: int,
    overlap: int,
) -> list[Chunk]:
    """Deterministic character windows, preserving page and exact cleaned-text offsets."""
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("需要 size > overlap >= 0")
    chunks: list[Chunk] = []
    for section_index, section in enumerate(sections):
        markers = [
            (match.start(), int(match.group(1))) for match in PAGE_MARKER.finditer(section.text)
        ]
        if section.kind != "text":
            if section.text.strip():
                chunks.append(
                    _chunk(
                        document_id,
                        name,
                        section,
                        section.text,
                        len(chunks),
                        0,
                        len(section.text),
                        section.page,
                        section_index,
                    )
                )
            continue
        start = 0
        while start < len(section.text):
            end = min(start + size, len(section.text))
            if end < len(section.text):
                boundaries = list(
                    re.finditer(r"\n|[。！？；]", section.text[start + size // 2 : end])
                )
                if boundaries:
                    end = start + size // 2 + boundaries[-1].end()
            text = section.text[start:end]
            if text.strip():
                page = section.page
                if page is None and markers:
                    page = max((value for offset, value in markers if offset < end), default=None)
                chunks.append(
                    _chunk(
                        document_id,
                        name,
                        section,
                        text,
                        len(chunks),
                        start,
                        end,
                        page,
                        section_index,
                    )
                )
            if end == len(section.text):
                break
            # Keep a minimum stride so near-size overlap cannot create one chunk per character.
            start = max(start + max(1, size // 4), end - overlap)
    return chunks


def _chunk(
    document_id: str,
    name: str,
    section: Section,
    text: str,
    ordinal: int,
    start: int,
    end: int,
    page: int | None,
    section_index: int,
) -> Chunk:
    identity = f"{document_id}:{section_index}:{section.kind}:{start}:{len(text)}:{text}"
    return Chunk(
        id=hashlib.sha256(identity.encode()).hexdigest(),
        document_id=document_id,
        document_name=name,
        text=text,
        ordinal=ordinal,
        page=page,
        start=start,
        end=end,
        section=section.section,
        kind=section.kind,
        bbox=section.bbox,
        table=section.table,
        caption=section.caption,
        parser=section.parser,
    )
