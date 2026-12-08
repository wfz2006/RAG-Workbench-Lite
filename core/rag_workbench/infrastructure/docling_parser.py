"""Docling-based PDF parsing with section, table, figure and provenance metadata."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from rag_workbench.config import Settings
from rag_workbench.domain.errors import AppError
from rag_workbench.domain.models import Section
from rag_workbench.infrastructure.parsing import clean_text

MAX_TABLE_ROWS = 2000
MAX_TABLE_COLUMNS = 100
MAX_TABLE_CSV_CHARS = 200_000
TABLE_TEXT_ROWS = 30
TABLE_TEXT_CHARS = 4000
CAPTION_LIKE = re.compile(r"^\s*(?:表|图|tab\.?|table|fig\.?|figure)\s*\d", re.IGNORECASE)
TEXT_LABELS = {"text", "list_item", "footnote", "reference", "code", "formula"}
SKIP_LABELS = {"page_header", "page_footer", "caption"}
CACHE_VERSION = 1
CACHE_LIMIT = 100

_CONVERTERS: dict[tuple, Any] = {}
_CONVERTER_LOCK = threading.RLock()


def _docling_version() -> str:
    try:
        from importlib.metadata import version

        return version("docling")
    except Exception:
        return "unknown"


def _converter_key(settings: Settings) -> tuple:
    return (
        settings.docling_ocr,
        settings.docling_device,
        settings.docling_num_threads,
        _docling_version(),
    )


def _converter(settings: Settings) -> Any:
    key = _converter_key(settings)
    if key not in _CONVERTERS:
        with _CONVERTER_LOCK:
            if key not in _CONVERTERS:
                try:
                    from docling.datamodel.accelerator_options import (
                        AcceleratorDevice,
                        AcceleratorOptions,
                    )
                    from docling.datamodel.base_models import InputFormat
                    from docling.datamodel.pipeline_options import PdfPipelineOptions
                    from docling.document_converter import DocumentConverter, PdfFormatOption
                except Exception as exc:  # pragma: no cover - dependency probe
                    raise AppError(
                        "docling_unavailable",
                        "Docling 未安装或无法加载，请重新安装论文解析依赖。",
                    ) from exc
                options = PdfPipelineOptions(
                    do_ocr=settings.docling_ocr,
                    do_table_structure=True,
                )
                options.accelerator_options = AcceleratorOptions(
                    device=AcceleratorDevice(settings.docling_device),
                )
                if settings.docling_num_threads > 0:
                    options.accelerator_options.num_threads = settings.docling_num_threads
                _CONVERTERS[key] = DocumentConverter(
                    format_options={
                        InputFormat.PDF: PdfFormatOption(pipeline_options=options),
                    }
                )
    return _CONVERTERS[key]


def _cache_key(data: bytes, settings: Settings) -> str:
    payload = json.dumps(
        {
            "version": CACHE_VERSION,
            "docling": _docling_version(),
            "pages": settings.max_pdf_pages,
            "chars": settings.max_text_chars,
            "ocr": settings.docling_ocr,
            "device": settings.docling_device,
            "threads": settings.docling_num_threads,
            "sha256": hashlib.sha256(data).hexdigest(),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def docling_cache_path(data: bytes, settings: Settings) -> Path:
    return settings.model_cache / "docling-cache" / f"{_cache_key(data, settings)}.json"


def load_cached_docling_sections(data: bytes, settings: Settings) -> list[Section] | None:
    if not settings.docling_cache:
        return None
    path = docling_cache_path(data, settings)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        sections = [Section.model_validate(item) for item in payload]
    except (OSError, ValueError, TypeError):
        return None
    return sections or None


def save_cached_docling_sections(data: bytes, settings: Settings, sections: list[Section]) -> None:
    if not settings.docling_cache or not sections:
        return
    path = docling_cache_path(data, settings)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        temporary.write_text(
            json.dumps([section.model_dump() for section in sections], ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temporary, path)
        entries = sorted(
            path.parent.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True
        )
        for stale in entries[CACHE_LIMIT:]:
            stale.unlink(missing_ok=True)
    except OSError:
        return


def parse_pdf_docling_inprocess(data: bytes, settings: Settings) -> list[Section]:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(data)
        path = Path(handle.name)
    try:
        with _CONVERTER_LOCK:
            result = _converter(settings).convert(str(path))
        document = result.document
        if len(document.pages) > settings.max_pdf_pages:
            raise AppError("too_many_pages", "PDF 页数超过限制，请拆分后上传。")
        sections = _sections_from_document(document, settings)
    finally:
        path.unlink(missing_ok=True)
    if not any(section.text.strip() for section in sections):
        raise AppError("ocr_required", "PDF 无可提取文本，可能是扫描件且 OCR 未产生文本。")
    return sections


def parse_pdf_docling(data: bytes, settings: Settings) -> list[Section]:
    cached = load_cached_docling_sections(data, settings)
    if cached is not None:
        return cached
    with tempfile.TemporaryDirectory(prefix="docling-paper-") as temp_dir:
        source = Path(temp_dir) / "paper.pdf"
        output = Path(temp_dir) / "sections.json"
        source.write_bytes(data)
        payload = json.dumps(
            {
                "path": str(source),
                "output": str(output),
                "max_pdf_pages": settings.max_pdf_pages,
                "max_text_chars": settings.max_text_chars,
                "docling_ocr": settings.docling_ocr,
                "docling_device": settings.docling_device,
                "docling_num_threads": settings.docling_num_threads,
            }
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if "KEY" not in key.upper() and "TOKEN" not in key.upper()
        }
        try:
            process = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).with_name("docling_worker.py"))],
                input=payload,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=settings.docling_timeout_seconds,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise AppError("docling_timeout", "Docling 解析超时，已回退纯文本解析。") from exc
        if process.returncode != 0 or not output.is_file():
            detail = (process.stderr or "").strip()[-800:]
            raise AppError("docling_failed", f"Docling 解析失败。{detail}".strip())
        try:
            payload = json.loads(output.read_text(encoding="utf-8"))
            sections = [Section.model_validate(item) for item in payload]
        except (OSError, ValueError, TypeError) as exc:
            raise AppError("docling_failed", "Docling 结构结果无法读取。") from exc
    save_cached_docling_sections(data, settings, sections)
    return sections


def _sections_from_document(document: Any, settings: Settings) -> list[Section]:
    ref_text = {
        getattr(item, "self_ref", None): getattr(item, "text", "")
        for item in getattr(document, "texts", [])
        if getattr(item, "self_ref", None)
    }
    caption_refs = _caption_refs(document)
    current_section: str | None = None
    sections: list[Section] = []
    total = 0
    for item, _level in document.iterate_items():
        label = getattr(getattr(item, "label", ""), "value", getattr(item, "label", ""))
        label = str(label).lower()
        page, bbox = _provenance(item)
        if label in SKIP_LABELS or label in {"page_header", "page_footer"}:
            if label == "caption" and getattr(item, "self_ref", None) not in caption_refs:
                text = clean_text(getattr(item, "text", "") or "")
                if text:
                    total = _append(
                        sections,
                        Section(
                            text=text,
                            page=page,
                            section=current_section,
                            kind="text",
                            bbox=bbox,
                            parser="docling",
                        ),
                        total,
                        settings,
                    )
            continue
        if label in {"section_header", "title"}:
            text = clean_text(getattr(item, "text", "") or "")
            if text and not CAPTION_LIKE.match(text):
                current_section = text[:200]
            continue
        if label == "table":
            section = _table_section(item, document, ref_text, current_section, page, bbox)
            if section is not None:
                total = _append(sections, section, total, settings)
            continue
        if label == "picture":
            caption = _item_caption(item, ref_text)
            if caption:
                total = _append(
                    sections,
                    Section(
                        text=caption,
                        page=page,
                        section=current_section,
                        kind="figure",
                        bbox=bbox,
                        caption=caption,
                        parser="docling",
                    ),
                    total,
                    settings,
                )
            continue
        if label not in TEXT_LABELS:
            continue
        text = clean_text(getattr(item, "text", "") or "")
        if not text:
            continue
        total = _append(
            sections,
            Section(
                text=text,
                page=page,
                section=current_section,
                kind="formula" if label == "formula" else "text",
                bbox=bbox,
                parser="docling",
            ),
            total,
            settings,
        )
    return sections


def _append(sections: list[Section], section: Section, total: int, settings: Settings) -> int:
    total += len(section.text)
    if total > settings.max_text_chars:
        raise AppError("text_too_large", "PDF 文本超过上限，请拆分后上传。")
    sections.append(section)
    return total


def _caption_refs(document: Any) -> set[str]:
    refs: set[str] = set()
    for item in [*getattr(document, "tables", []), *getattr(document, "pictures", [])]:
        for caption in getattr(item, "captions", []) or []:
            cref = getattr(caption, "cref", None)
            if cref:
                refs.add(cref)
    return refs


def _item_caption(item: Any, ref_text: dict[str, str]) -> str:
    texts = []
    for caption in getattr(item, "captions", []) or []:
        value = ref_text.get(getattr(caption, "cref", None), "")
        if value:
            texts.append(value)
    return clean_text(" ".join(texts))[:1000]


def _table_section(
    item: Any,
    document: Any,
    ref_text: dict[str, str],
    current_section: str | None,
    page: int | None,
    bbox: list[float] | None,
) -> Section | None:
    table = _table_csv(item, document)
    if not table:
        return None
    caption = _item_caption(item, ref_text)
    header = "\n".join(table.splitlines()[:TABLE_TEXT_ROWS])
    text = (caption + "\n" + header).strip()[:TABLE_TEXT_CHARS]
    if not text:
        return None
    return Section(
        text=text,
        page=page,
        section=current_section,
        kind="table",
        bbox=bbox,
        table=table,
        caption=caption or None,
        parser="docling",
    )


def _table_csv(item: Any, document: Any) -> str:
    frame = None
    try:
        frame = item.export_to_dataframe(document)
    except Exception:
        frame = None
    if frame is None:
        grid = getattr(getattr(item, "data", None), "grid", None)
        if not grid:
            return ""
        rows = []
        for row in grid:
            rows.append([clean_text(getattr(cell, "text", "") or "")[:1000] for cell in row])
        if not rows:
            return ""
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        header, body = rows[0], rows[1:]
        lines = [",".join(_csv_cell(value) for value in header)]
        lines.extend(",".join(_csv_cell(value) for value in row) for row in body)
        return "\n".join(lines)[:MAX_TABLE_CSV_CHARS]
    frame = frame.iloc[:MAX_TABLE_ROWS, :MAX_TABLE_COLUMNS]
    frame.columns = [str(column)[:200] for column in frame.columns]
    frame = frame.fillna("")
    frame = frame.map(lambda value: str(value)[:1000])
    return frame.to_csv(index=False)[:MAX_TABLE_CSV_CHARS]


def _csv_cell(value: str) -> str:
    value = value.replace('"', '""')
    return f'"{value}"' if any(char in value for char in ',"\n') else value


def _provenance(item: Any) -> tuple[int | None, list[float] | None]:
    provenance = getattr(item, "prov", None) or []
    if not provenance:
        return None, None
    first = provenance[0]
    page = getattr(first, "page_no", None)
    bbox = getattr(first, "bbox", None)
    if bbox is None:
        return page, None
    try:
        return page, [float(bbox.l), float(bbox.t), float(bbox.r), float(bbox.b)]
    except (AttributeError, TypeError, ValueError):
        return page, None
