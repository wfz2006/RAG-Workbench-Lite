"""Cross-paper synthesis reports with verifiable citations."""

from typing import Literal, Self

from pydantic import Field, model_validator

from rag_workbench.domain.models import Contract, SectionKind, utc_now

ReportStatus = Literal["draft", "verified", "needs_review"]


class SynthesisEvidence(Contract):
    chunk_id: str = Field(min_length=8, max_length=128)
    document_id: str = Field(min_length=8, max_length=128)
    document_name: str = Field(min_length=1, max_length=500)
    page: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=500)
    kind: SectionKind = "text"
    quote: str = Field(default="", max_length=1600)
    score: float | None = None


class SynthesisSection(Contract):
    heading: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=5000)
    citations: list[str] = Field(default_factory=list, max_length=20)
    supported: bool | None = None
    reason: str = Field(default="", max_length=1000)


class SynthesisReport(Contract):
    id: str = Field(min_length=32, max_length=32)
    question: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field(default="", max_length=4000)
    sections: list[SynthesisSection] = Field(min_length=1, max_length=12)
    limitations: str = Field(default="", max_length=3000)
    follow_ups: list[str] = Field(default_factory=list, max_length=12)
    evidence: list[SynthesisEvidence] = Field(default_factory=list, max_length=100)
    document_ids: list[str] = Field(default_factory=list, max_length=100)
    card_ids: list[str] = Field(default_factory=list, max_length=100)
    model: str = Field(default="", max_length=160)
    status: ReportStatus = "draft"
    warnings: list[str] = Field(default_factory=list, max_length=20)
    created_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def citations_resolve(self) -> Self:
        available = {item.chunk_id for item in self.evidence}
        used = {citation for section in self.sections for citation in section.citations}
        missing = used - available
        if missing:
            raise ValueError(f"引文未出现在证据集中：{sorted(missing)[:3]}")
        return self

    @property
    def cited_documents(self) -> list[str]:
        cited = {citation for section in self.sections for citation in section.citations}
        return list(
            dict.fromkeys(item.document_name for item in self.evidence if item.chunk_id in cited)
        )

    @property
    def unsupported_sections(self) -> list[SynthesisSection]:
        return [section for section in self.sections if section.supported is False]
