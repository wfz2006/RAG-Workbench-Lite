from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "core"))

from flask import Flask, jsonify, request, send_from_directory  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from werkzeug.exceptions import RequestEntityTooLarge  # noqa: E402

from rag_workbench.application.cross_lingual import QueryTranslator  # noqa: E402
from rag_workbench.application.knowledge import KnowledgeService  # noqa: E402
from rag_workbench.application.pipeline import RagPipeline  # noqa: E402
from rag_workbench.config import Settings  # noqa: E402
from rag_workbench.domain.chemistry import formula_terms  # noqa: E402
from rag_workbench.domain.errors import AppError  # noqa: E402
from rag_workbench.domain.models import AnswerResult, ChatMessage, Inspection  # noqa: E402
from rag_workbench.infrastructure.lexical import exact_identifier_terms  # noqa: E402
from rag_workbench.infrastructure.llm import OpenAIChatProvider  # noqa: E402
from rag_workbench.infrastructure.lite_embedding import LiteEmbedder  # noqa: E402


def _settings() -> Settings:
    data = ROOT / "user-data"
    return Settings(
        _env_file=ROOT / ".env",
        data_dir=data,
        packs_data_dir=ROOT / "packs-data",
        model_cache=ROOT / "models",
        pdf_parser="pypdf",
    )


class LiteServices:
    def __init__(self) -> None:
        self.settings = _settings()
        self.embedder = LiteEmbedder(self.settings, ROOT / "models")
        self.knowledge = KnowledgeService(self.settings, self.embedder)
        self.provider = OpenAIChatProvider(self.settings)
        self.pipeline = RagPipeline(
            self.knowledge,
            self.provider,
            translator=QueryTranslator(self.provider),
        )

    @property
    def has_api_key(self) -> bool:
        return bool(self.settings.api_key.get_secret_value().strip())

    def history(self, session_id: str | None) -> list[ChatMessage]:
        if not session_id:
            return []
        messages = self.knowledge.repo.messages(session_id)
        return [
            ChatMessage(role=m["role"], content=m["content"])
            for m in messages
            if m.get("role") in {"user", "assistant"} and m.get("content")
        ][-12:]

    def answer(
        self,
        question: str,
        session_id: str | None,
        *,
        document_ids: list[str] | None = None,
    ) -> AnswerResult:
        question = (question or "").strip()
        if not question or len(question) > 2000:
            raise AppError("invalid_question", "请输入 1–2000 个字符的问题。")
        if self.has_api_key:
            # The pipeline retrieves on its own; retrieving here as well would double the work.
            return self.pipeline.answer(
                question, self.history(session_id), document_ids=document_ids
            )
        target_ids = document_ids
        if target_ids is None:
            mentioned = self.knowledge.resolve_mentioned_documents(question)
            if mentioned:
                target_ids = [doc.id for doc in mentioned]
        if target_ids:
            raw_results = self.knowledge.retrieve(question, document_ids=target_ids, top_k=8)
            doc_names = {doc.id: doc.name for doc in self.knowledge.list_documents()}
            scoped_names = [doc_names[doc_id] for doc_id in target_ids if doc_id in doc_names]
            results = [item for item in raw_results if item.eligible]
            if self._is_overview_question(question) and len(results) < 5:
                _, all_scoped = self.knowledge.document_chunks(target_ids)
                if all_scoped:
                    seen_ids = {item.chunk.id for item in results}
                    step = max(1, len(all_scoped) // 6)
                    for idx in range(0, len(all_scoped), step):
                        cand = all_scoped[idx]
                        if cand.chunk.id not in seen_ids:
                            results.append(cand)
                            seen_ids.add(cand.chunk.id)
                        if len(results) >= 8:
                            break
        else:
            raw_results = self.knowledge.retrieve(question)
            scoped_names = []
            results = [item for item in raw_results if item.eligible]
            if results and not self._passes_local_grounding(question, results):
                results = []
        if not results:
            return AnswerResult(
                answer="知识库中没有找到通过相关性阈值的片段。可以换一种问法，或先上传相关资料。",
                mode="insufficient_evidence",
                sources=[],
                debug=Inspection(
                    question=question,
                    route="insufficient_evidence",
                    scoped_documents=scoped_names,
                ),
            )
        excerpts = self._extractive_sentences(question, results)
        if not target_ids and not excerpts:
            top_score = max(item.score for item in results)
            if top_score < 0.62 and not any(item.lexical_passed for item in results):
                return AnswerResult(
                    answer="知识库中没有找到通过相关性阈值的片段。可以换一种问法，或先上传相关资料。",
                    mode="insufficient_evidence",
                    sources=[],
                    debug=Inspection(
                        question=question,
                        route="insufficient_evidence",
                        scoped_documents=scoped_names,
                    ),
                )
        if not excerpts:
            excerpts = self._fallback_lead_sentences(results)
        if excerpts:
            lines = ["根据知识库资料："]
            for sentence, result in excerpts:
                page = f" · 第 {result.chunk.page} 页" if result.chunk.page else ""
                lines.append(f"· {sentence}（{result.chunk.document_name}{page}）[{result.chunk.id}]")
            answer = "\n\n".join(lines)
        else:
            answer = f"本地检索找到 {len(results)} 个相关片段（未配置模型 API Key）："
        return AnswerResult(
            answer=answer,
            mode="knowledge_base",
            sources=results,
            debug=Inspection(
                question=question,
                candidates=results,
                route="knowledge_base",
                scoped_documents=scoped_names,
            ),
        )

    @staticmethod
    def _is_overview_question(question: str) -> bool:
        return bool(re.search(r"概括|总结|脉络|主要内容|讲了什么|核心观点|梳理|概览|目录|结构", question))

    @staticmethod
    def _parse_cn_ordinal(token: str) -> int | None:
        if token.isdigit():
            val = int(token)
            return val if 1 <= val <= 9999 else None
        digits = {
            "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
            "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
        }
        units = {"十": 10, "百": 100, "千": 1000}
        total = 0
        current = 0
        seen = False
        for ch in token:
            if ch in digits:
                current = digits[ch]
                seen = True
            elif ch in units:
                unit = units[ch]
                total += (current if current else 1) * unit
                current = 0
                seen = True
            else:
                return None
        total += current
        return total if seen and 1 <= total <= 9999 else None

    @staticmethod
    def _int_to_cn_ordinal(n: int) -> str:
        digits = "零一二三四五六七八九"
        if n <= 0 or n > 9999:
            return str(n)
        parts: list[str] = []
        units = [(1000, "千"), (100, "百"), (10, "十"), (1, "")]
        zero_pending = False
        rem = n
        for val, unit in units:
            d, rem = divmod(rem, val)
            if d:
                if zero_pending and parts:
                    parts.append("零")
                if not (val == 10 and d == 1 and not parts):
                    parts.append(digits[d])
                if unit:
                    parts.append(unit)
                zero_pending = False
            elif parts:
                zero_pending = True
        return "".join(parts)

    @classmethod
    def _passes_local_grounding(cls, question: str, results: list) -> bool:
        """Reject obvious whole-library false positives in local (no-LLM) mode."""
        corpus_blob = "\n".join(
            f"{item.chunk.document_name}\n{item.chunk.text}" for item in results
        ).casefold()
        # 1. If the question asks for explicit alphanumeric codes (e.g. RPT-999, GPT-5, CHK-058),
        #    at least one requested code must actually exist in the retrieved candidates.
        formulas = {f.casefold() for f in formula_terms(question)}
        strict_codes = [
            term
            for term in exact_identifier_terms(question)
            if term.casefold() not in formulas and any(ch.isdigit() for ch in term)
        ]
        if strict_codes:
            matched = any(
                (code.casefold() in corpus_blob)
                if len(code) >= 20
                else bool(
                    re.search(
                        rf"(?<![a-z0-9_]){re.escape(code.casefold())}(?![a-z0-9_])",
                        corpus_blob,
                    )
                )
                for code in strict_codes
            )
            if not matched:
                return False

        # 2. If the question contains a distinctive non-year number (>= 4 digits, e.g. 99999),
        #    require that number to appear unless dense confidence is very high.
        big_nums = [
            num
            for num in re.findall(r"(?<![A-Za-z0-9_])\d{4,}(?![A-Za-z0-9_])", question)
            if not (1900 <= int(num) <= 2099)
        ]
        top_score = max(item.score for item in results)
        if big_nums and not any(num in corpus_blob for num in big_nums) and top_score < 0.72:
            return False

        # 3. If the question explicitly names a chapter/section ordinal (e.g. "第八十二回",
        #    "第49回"), verify that ordinal actually exists in the retrieved chunks/filenames.
        ordinals = re.findall(r"第([一二三四五六七八九十百千零〇两\d]+)([回章节篇卷期条部])", question)
        if ordinals and top_score < 0.72:
            ordinal_matched = False
            for raw_num, unit in ordinals:
                num_val = cls._parse_cn_ordinal(raw_num)
                if num_val is None:
                    ordinal_matched = True
                    break
                cn_form = cls._int_to_cn_ordinal(num_val)
                if (
                    f"第{raw_num}{unit}" in corpus_blob
                    or f"第{cn_form}{unit}" in corpus_blob
                    or re.search(rf"第0*{num_val}{unit}", corpus_blob)
                    or re.search(
                        rf"(?:^|[^a-z0-9])(?:c|ch|chap(?:ter)?)0*{num_val}(?:[^0-9]|$)",
                        corpus_blob,
                    )
                ):
                    ordinal_matched = True
                    break
            if not ordinal_matched:
                return False

        # 4. For Chinese queries hitting Chinese chunks (not cross-lingual), guard against
        #    entity-only traps (e.g. "林黛玉使用智能手机发微信") where multiple distinct
        #    content phrases or most query bigrams are completely absent.
        q_cjk = re.findall(r"[\u4e00-\u9fff]{2,}", question)
        top_text = results[0].chunk.text
        top_is_cjk = len(re.findall(r"[\u4e00-\u9fff]", top_text)) >= len(
            re.findall(r"[A-Za-z]", top_text)
        )
        if len("".join(q_cjk)) >= 6 and top_is_cjk and not any(r.lexical_passed for r in results):
            stop = {
                "什么", "怎么", "多少", "多久", "哪些", "这份", "资料", "一下", "请问",
                "这个", "那个", "如何", "是否", "可以", "分别", "以及", "其中", "主要",
                "使用", "需要", "报告", "论文", "文档", "问题", "内容", "部分", "提到",
                "发生", "属于", "包括", "关于", "对于", "进行", "通过", "作为", "里面",
            }
            bigrams: set[str] = set()
            for run in q_cjk:
                for i in range(len(run) - 1):
                    bg = run[i : i + 2]
                    if bg not in stop:
                        bigrams.add(bg)
            if len(bigrams) >= 6:
                hit_ratio = sum(1 for bg in bigrams if bg in corpus_blob) / len(bigrams)
                if hit_ratio < 0.30 and top_score < 0.61:
                    return False
            # Independent content-phrase check: reject when >= 2 distinct content phrases
            # have zero bigram support and dense score is modest (< 0.60).
            if top_score < 0.60:
                seg_splitter = re.compile(
                    r"[^\u4e00-\u9fff]+|"
                    r"(?:什么|怎么|怎样|哪些|哪个|多少|多久|为什么|为何|请问|是否|能否|可以|"
                    r"如何|一下|分别|以及|其中|关于|对于|作为|通过|进行|里面|提到|使用|用了|"
                    r"发了|说了|做了|给了|到了|在哪|何处|是谁|叫她|叫他|原话|"
                    r"[的了呢吗吧啊呀哦嘛把被给让和与或是在有为中里上下时后前都也就才又还很她他我你])"
                )
                meta_words = {
                    "报告", "论文", "文档", "资料", "问题", "内容", "部分", "指标", "数值",
                    "金额", "总额", "原因", "特征", "情节", "结构", "实验", "批次", "方法",
                    "结论", "结果", "数据", "系统", "模型", "领域", "最新", "曲词", "书名",
                    "温度", "强度", "精度", "比例", "准确率", "比容量", "吞吐量", "延迟",
                    "控制", "预算", "批复", "审计", "财务", "年度", "专项", "检查", "节点",
                }
                segs = [
                    seg
                    for seg in seg_splitter.split(question)
                    if len(seg) >= 2 and seg not in meta_words
                ]
                if len(segs) >= 3:
                    zero_segs = sum(
                        1
                        for seg in segs
                        if not any(seg[i : i + 2] in corpus_blob for i in range(len(seg) - 1))
                    )
                    if zero_segs >= 2 and (zero_segs / len(segs)) >= 0.35:
                        return False
        return True

    @staticmethod
    def _fallback_lead_sentences(results: list) -> list[tuple[str, object]]:
        """Extract clean lead body sentences when lexical overlap is zero (e.g. cross-lingual or overview)."""
        chosen: list[tuple[str, object]] = []
        seen: set[str] = set()
        for result in results[:5]:
            text = result.chunk.text
            text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
            text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"(?<=[A-Za-z0-9,;:])\n[ \t]*(?=[A-Za-z0-9(])", " ", text)
            best_sentence = ""
            best_score = -1.0
            for raw_sentence in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", text):
                is_heading = raw_sentence.lstrip().startswith("#")
                sentence = re.sub(r"[*`_~]+", "", raw_sentence).strip().lstrip("#>-•·").strip()
                sentence = re.sub(r"\s+", " ", sentence)
                if len(sentence) < 24 or sentence in seen:
                    continue
                if sentence.endswith((":", "：")) and len(sentence) < 40:
                    continue
                score = min(len(sentence), 180) / 60.0
                if is_heading and len(sentence) < 40:
                    score -= 1.5
                if re.search(r"[。！？.!?]", sentence):
                    score += 1.0
                if re.search(r"\d", sentence):
                    score += 0.4
                if score > best_score:
                    best_score = score
                    best_sentence = sentence[:200]
            if best_sentence:
                seen.add(best_sentence)
                chosen.append((best_sentence, result))
                if len(chosen) >= 3:
                    break
        return chosen

    @staticmethod
    def _extractive_sentences(question: str, results: list) -> list[tuple[str, object]]:
        high_terms: set[str] = {t.lower() for t in exact_identifier_terms(question)}
        regular_terms: set[str] = set()
        for part in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9]{2,}", question):
            if "\u4e00" <= part[0] <= "\u9fff":
                regular_terms.update(part[i : i + 2] for i in range(max(1, len(part) - 1)))
            else:
                low = part.lower()
                if any(ch.isdigit() for ch in low) or len(low) >= 4:
                    high_terms.add(low)
                else:
                    regular_terms.add(low)
        stop = {
            "什么", "怎么", "多少", "多久", "哪些", "这份", "资料", "一下", "请问",
            "这个", "那个", "如何", "是否", "可以", "分别", "以及", "其中", "主要",
            "报告", "论文", "文档", "问题", "内容", "部分", "年度", "实验", "提到",
            "the", "and", "for", "with", "that", "this", "from", "what", "how",
            "are", "was", "were", "does", "between", "pdf", "txt", "html", "docx",
            "report", "paper", "document",
        }
        high_terms -= stop
        regular_terms -= stop
        regular_terms -= high_terms
        wants_numeric = bool(re.search(r"多少|数值|金额|总额|指标|延迟|吞吐|温度|比容量|精度|比例|准确率|分数|第几", question))

        ranked: list[tuple[float, int, str, object]] = []
        for result_index, result in enumerate(results[:8]):
            text = result.chunk.text
            # Strip embedded HTML tags, Markdown images/links, and soft Latin line wraps.
            text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
            text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"(?<=[A-Za-z0-9,;:])\n[ \t]*(?=[A-Za-z0-9(])", " ", text)
            doc_stem = Path(result.chunk.document_name).stem.lower()
            for raw_sentence in re.split(r"(?<=[。！？])|(?<=[.!?])\s+|\n+", text):
                is_heading = raw_sentence.lstrip().startswith("#")
                sentence = re.sub(r"[*`_~]+", "", raw_sentence)
                sentence = sentence.strip().lstrip("#>-•·").strip()
                sentence = re.sub(r"\s+", " ", sentence)
                if len(sentence) < 8:
                    continue
                if sentence.endswith((":", "：")) and len(sentence) < 30:
                    continue
                low_sent = sentence.lower()
                score = 3.0 * sum(1 for term in high_terms if term in low_sent)
                score += 1.0 * sum(1 for term in regular_terms if term in low_sent)
                if score <= 0:
                    continue
                # Penalize short bare heading/title lines so real body/finding sentences win,
                # while keeping long descriptive headings (e.g. numbered issue summaries).
                has_sentence_end = bool(re.search(r"[。！？.!?]", sentence))
                has_digit = bool(re.search(r"\d", sentence))
                if (is_heading and len(sentence) < 28) or (len(sentence) < 38 and not has_sentence_end and not has_digit):
                    score *= 0.35
                elif len(sentence) < 42 and not has_sentence_end and doc_stem and doc_stem in low_sent:
                    score *= 0.4
                if wants_numeric and has_digit:
                    score += 1.5
                ranked.append((score, -result_index, sentence[:200], result))
        ranked.sort(reverse=True, key=lambda item: (item[0], item[1]))
        chosen: list[tuple[str, object]] = []
        seen: set[str] = set()
        for _, _, sentence, result in ranked:
            if sentence in seen:
                continue
            seen.add(sentence)
            chosen.append((sentence, result))
            if len(chosen) >= 3:
                break
        return chosen


services = LiteServices()
app = Flask(__name__, static_folder=str(ROOT / "web"), static_url_path="/assets")
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024


def _error(exc: Exception):
    if isinstance(exc, AppError):
        return jsonify({"error": str(exc), "code": exc.code}), 400
    app.logger.exception("lite request failed")
    return jsonify({"error": "服务处理失败，请稍后重试。", "code": "internal_error"}), 500


@app.errorhandler(RequestEntityTooLarge)
def _too_large(_exc):
    return jsonify({"error": "上传文件总大小超过 80 MB。", "code": "file_too_large"}), 413


@app.before_request
def _require_local_header():
    """Block cross-site writes: browsers only send custom headers after a CORS preflight."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("X-RAG-Lite") != "1":
        return jsonify({"error": "缺少本地请求标识，请通过应用界面操作。", "code": "forbidden"}), 403
    return None


@app.get("/")
def index():
    return send_from_directory(ROOT / "web", "index.html")


@app.get("/api/status")
def status():
    try:
        stats = services.knowledge.stats()
        stats["has_api_key"] = services.has_api_key
        stats["model"] = "BAAI/bge-small-zh-v1.5 · ONNX"
        return jsonify(stats)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.get("/api/documents")
def documents():
    try:
        docs = sorted(
            services.knowledge.list_documents(),
            key=lambda d: (d.created_at or "", d.name.casefold()),
            reverse=True,
        )
        return jsonify(
            [
                {
                    "id": doc.id,
                    "name": doc.name,
                    "extension": doc.extension,
                    "size": doc.size,
                    "status": doc.status,
                    "error": doc.error,
                    "error_code": doc.error_code,
                    "created_at": doc.created_at,
                }
                for doc in docs
            ]
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/documents")
def upload_documents():
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "请选择要上传的文件。", "code": "invalid_upload"}), 400
    try:
        before_ready = {
            doc.id: doc.name
            for doc in services.knowledge.list_documents()
            if doc.status == "ready"
        }
        uploads = [(item.filename or "未命名.txt", item.read()) for item in files]
        imported = services.knowledge.ingest_many(uploads)
        payload = []
        seen_ids: set[str] = set()
        for (raw_name, _), item in zip(uploads, imported):
            item_id = getattr(item, "id", None)
            item_name = getattr(item, "name", "")
            is_dup = bool(
                item_id
                and (item_id in before_ready or item_id in seen_ids)
                and getattr(item, "status", "") == "ready"
            )
            if item_id:
                seen_ids.add(item_id)
            payload.append(
                {
                    "id": item_id,
                    "name": item_name,
                    "uploaded_name": Path(raw_name.replace("\\", "/")).name,
                    "status": getattr(item, "status", "failed"),
                    "error": getattr(item, "error", None),
                    "error_code": getattr(item, "error_code", None),
                    "duplicate": is_dup,
                }
            )
        return jsonify(payload)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.delete("/api/documents/<document_id>")
def delete_document(document_id: str):
    try:
        services.knowledge.delete(document_id)
        return jsonify({"ok": True})
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/documents/batch-delete")
def batch_delete_documents():
    try:
        payload = request.get_json(silent=True) or {}
        document_ids = _parse_document_ids(payload)
        if not document_ids:
            raise AppError("invalid_document", "请至少选择一篇要删除的文档。")
        deleted_ids = services.knowledge.delete_many(document_ids)
        return jsonify({"ok": True, "deleted": len(deleted_ids), "deleted_ids": deleted_ids})
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/rebuild")
def rebuild():
    try:
        services.knowledge.rebuild()
        return jsonify({"ok": True})
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.get("/api/sessions")
def sessions():
    try:
        return jsonify(services.knowledge.repo.sessions())
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/sessions")
def new_session():
    try:
        return jsonify({"id": services.knowledge.repo.new_session()})
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.get("/api/sessions/<session_id>")
def session_messages(session_id: str):
    try:
        if not services.knowledge.repo.session_exists(session_id):
            return jsonify({"error": "会话不存在或已删除。", "code": "session_not_found"}), 404
        return jsonify(
            [_message_payload(row) for row in services.knowledge.repo.messages(session_id)]
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/search")
def search():
    try:
        payload = request.get_json(silent=True) or {}
        question = str(payload.get("question", "")).strip()
        document_ids = _parse_document_ids(payload)
        results = services.knowledge.retrieve(question, document_ids=document_ids)
        return jsonify([_result_payload(item) for item in results])
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@app.post("/api/ask")
def ask():
    try:
        payload = request.get_json(silent=True) or {}
        question = str(payload.get("question", "")).strip()
        session_id = payload.get("session_id") or None
        document_ids = _parse_document_ids(payload)
        if session_id and not services.knowledge.repo.session_exists(session_id):
            return jsonify({"error": "会话不存在或已删除。", "code": "session_not_found"}), 404
        # Answer before creating anything: a failed request must not leave an empty session.
        result = services.answer(question, session_id, document_ids=document_ids)
        if not session_id:
            session_id = services.knowledge.repo.new_session()
        services.knowledge.repo.save_turn(session_id, question, result)
        return jsonify(
            {
                "session_id": session_id,
                "answer": result.answer,
                "mode": result.mode,
                "error_code": result.error_code,
                "read_strategy": result.debug.read_strategy,
                "scoped_documents": result.debug.scoped_documents,
                "results": [_result_payload(item) for item in result.sources],
            }
        )
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def _parse_document_ids(payload: dict) -> list[str] | None:
    raw = payload.get("document_ids")
    if raw is None:
        return None
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise AppError("invalid_document", "指定的文档列表格式无效。")
    cleaned = list(dict.fromkeys(item.strip() for item in raw if item.strip()))
    return cleaned or None


def _message_payload(row: dict) -> dict:
    role = row.get("role")
    if role != "assistant":
        return {
            "id": row.get("id"),
            "role": role,
            "content": row.get("content", ""),
            "created_at": row.get("created_at"),
        }
    mode = "knowledge_base"
    error_code = None
    read_strategy = "retrieval"
    scoped_documents: list[str] = []
    results: list[dict] = []
    raw_result = row.get("result")
    if isinstance(raw_result, str) and raw_result.strip():
        try:
            parsed = AnswerResult.model_validate_json(raw_result)
            mode = parsed.mode
            error_code = parsed.error_code
            read_strategy = parsed.debug.read_strategy
            scoped_documents = parsed.debug.scoped_documents
            results = [_result_payload(item) for item in parsed.sources]
        except (ValidationError, ValueError, TypeError):
            try:
                raw_dict = json.loads(raw_result)
            except ValueError:
                raw_dict = None
            if isinstance(raw_dict, dict):
                mode = str(raw_dict.get("mode") or mode)
                error_code = raw_dict.get("error_code")
                debug = raw_dict.get("debug") if isinstance(raw_dict.get("debug"), dict) else {}
                read_strategy = str(debug.get("read_strategy") or "retrieval")
                docs = debug.get("scoped_documents")
                if isinstance(docs, list):
                    scoped_documents = [str(item) for item in docs]
                for item in raw_dict.get("sources") or []:
                    if isinstance(item, dict) and isinstance(item.get("chunk"), dict):
                        chunk = item["chunk"]
                        results.append(
                            {
                                "chunk_id": chunk.get("id", ""),
                                "document_id": chunk.get("document_id", ""),
                                "document_name": chunk.get("document_name", ""),
                                "page": chunk.get("page"),
                                "section": chunk.get("section"),
                                "score": round(float(item.get("score") or 0.0), 4),
                                "text": chunk.get("text", ""),
                                "kind": chunk.get("kind", "text"),
                            }
                        )
    return {
        "id": row.get("id"),
        "role": "assistant",
        "content": row.get("content", ""),
        "mode": mode,
        "error_code": error_code,
        "read_strategy": read_strategy,
        "scoped_documents": scoped_documents,
        "results": results,
        "created_at": row.get("created_at"),
    }


def _result_payload(item) -> dict:
    chunk = item.chunk
    return {
        "chunk_id": chunk.id,
        "document_id": chunk.document_id,
        "document_name": chunk.document_name,
        "page": chunk.page,
        "section": chunk.section,
        "score": round(float(item.score), 4),
        "text": chunk.text,
        "kind": chunk.kind,
    }


def _port() -> int:
    """Read the port from the environment first, then from the .env next to app.py."""
    raw = os.environ.get("RAG_LITE_PORT")
    if raw is None:
        env_file = ROOT / ".env"
        if env_file.is_file():
            from dotenv import dotenv_values

            raw = dotenv_values(env_file).get("RAG_LITE_PORT")
    text = str(raw or "").strip()
    try:
        port = int(text) if text else 7860
    except ValueError:
        raise SystemExit("RAG_LITE_PORT 必须是 1–65535 之间的整数。") from None
    if not 1 <= port <= 65535:
        raise SystemExit("RAG_LITE_PORT 必须是 1–65535 之间的整数。")
    return port


def _open_browser_when_ready(host: str, port: int) -> None:
    """Open the UI only after the socket accepts connections, so the page never races the server."""
    if os.environ.get("RAG_LITE_NO_BROWSER"):
        return
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.2)
    else:
        return
    try:
        webbrowser.open(f"http://{host}:{port}")
    except Exception:  # noqa: BLE001 - a missing browser must never stop the service
        pass


def main() -> None:
    from waitress import serve

    host = os.environ.get("RAG_LITE_HOST", "127.0.0.1")
    port = _port()
    reachable = "127.0.0.1" if host in {"", "0.0.0.0", "::"} else host
    print(f"RAG Workbench Lite: http://{reachable}:{port}")
    threading.Thread(target=_open_browser_when_ready, args=(reachable, port), daemon=True).start()
    serve(app, host=host, port=port, threads=8)


if __name__ == "__main__":
    main()
