from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


SectionKind = Literal["text", "table", "figure", "formula"]


class Section(Contract):
    text: str
    page: int | None = None
    section: str | None = None
    kind: SectionKind = "text"
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    table: str | None = None
    caption: str | None = None
    parser: str | None = None


class Document(Contract):
    id: str
    name: str
    extension: str
    size: int
    status: Literal["pending", "ready", "failed"] = "pending"
    error: str | None = None
    error_code: str | None = None
    created_at: str = Field(default_factory=utc_now)
    source_group: str | None = Field(default=None, max_length=256)
    source_page: int | None = Field(default=None, ge=1)
    parse_engine: str | None = None
    source_url: str | None = Field(default=None, max_length=2000)
    doi: str | None = Field(default=None, max_length=300)
    external_id: str | None = Field(default=None, max_length=300)
    license: str | None = Field(default=None, max_length=500)


class Chunk(Contract):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    document_id: str
    document_name: str
    text: str
    ordinal: int
    page: int | None = None
    start: int
    end: int
    section: str | None = None
    kind: SectionKind = "text"
    bbox: list[float] | None = None
    table: str | None = None
    caption: str | None = None
    parser: str | None = None


class ImportFailure(Contract):
    """A rejected upload is a batch outcome, not a persisted document or raw file."""

    name: str
    status: Literal["failed"] = "failed"
    error: str
    error_code: str


class RetrievalResult(Contract):
    chunk: Chunk
    score: float
    passed_threshold: bool
    context_for: str | None = None
    lexical_score: float = 0.0
    lexical_passed: bool = False
    original_page: int | None = None
    scoped_read: bool = False

    @property
    def eligible(self) -> bool:
        return (
            self.passed_threshold
            or self.lexical_passed
            or self.context_for is not None
            or self.scoped_read
        )


class EvidenceDecision(Contract):
    answerable: bool = Field(strict=True)
    reason: str = Field(min_length=1, max_length=2000)
    supporting_chunk_ids: list[str] = Field(max_length=80)


class Claim(Contract):
    text: str = Field(min_length=1, max_length=10000)
    chunk_ids: list[str] = Field(min_length=1, max_length=30)


class GroundedAnswer(Contract):
    claims: list[Claim] = Field(max_length=30)


class SelectiveReadPlan(Contract):
    segment_ids: list[int] = Field(max_length=120)
    reason: str = Field(default="", max_length=1000)


AnswerMode = Literal["knowledge_base", "general", "analytics", "error", "insufficient_evidence"]
ReadStrategy = Literal["retrieval", "full_document", "selective_document"]


class Inspection(Contract):
    question: str
    candidates: list[RetrievalResult] = Field(default_factory=list)
    evidence: EvidenceDecision | None = None
    route: AnswerMode = "general"
    reason: str = ""
    error_code: str | None = None
    read_strategy: ReadStrategy = "retrieval"
    scoped_documents: list[str] = Field(default_factory=list)


AttachmentKind = Literal["chart", "dataset"]


class ChatAttachment(Contract):
    kind: AttachmentKind
    title: str = Field(default="", max_length=200)
    dataset_id: str | None = None
    run_id: str | None = None
    row_count: int | None = Field(default=None, ge=0)
    source_count: int | None = Field(default=None, ge=0)


class AnswerResult(Contract):
    answer: str
    mode: AnswerMode
    sources: list[RetrievalResult] = Field(default_factory=list)
    debug: Inspection
    attachments: list[ChatAttachment] = Field(default_factory=list, max_length=10)
    error_code: str | None = None
    persistence_error: str | None = None


class ChatMessage(Contract):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=30000)


GenerationPhase = Literal[
    "routing",
    "extracting",
    "analyzing",
    "retrieving",
    "evidence",
    "generating_general",
    "generating_grounded",
    "validating",
]


class GenerationEvent(Contract):
    kind: Literal["phase", "delta"]
    phase: GenerationPhase | None = None
    text: str = ""
