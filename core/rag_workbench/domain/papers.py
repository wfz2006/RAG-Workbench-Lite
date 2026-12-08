"""Paper cards and cross-paper evidence matrix contracts."""

from typing import Literal, Self

from pydantic import Field, model_validator

from rag_workbench.domain.models import Contract, SectionKind, utc_now

CardFieldKey = Literal[
    "research_question",
    "material_system",
    "processing",
    "characterization",
    "key_findings",
    "limitations",
]
CARD_FIELD_KEYS: tuple[CardFieldKey, ...] = (
    "research_question",
    "material_system",
    "processing",
    "characterization",
    "key_findings",
    "limitations",
)
CARD_FIELD_LABELS: dict[str, str] = {
    "research_question": "研究问题",
    "material_system": "材料体系",
    "processing": "制备 / 工艺",
    "characterization": "表征方法",
    "key_findings": "关键结果",
    "limitations": "局限",
}
CardStatus = Literal["draft", "verified", "needs_review"]


class EvidenceRef(Contract):
    """A frozen snapshot of the source chunk used for one card field."""

    chunk_id: str = Field(min_length=8, max_length=128)
    document_id: str = Field(min_length=8, max_length=128)
    document_name: str = Field(min_length=1, max_length=500)
    page: int | None = Field(default=None, ge=1)
    section: str | None = Field(default=None, max_length=500)
    kind: SectionKind = "text"
    quote: str = Field(default="", max_length=1200)


class CardField(Contract):
    key: CardFieldKey
    summary: str = Field(default="", max_length=4000)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=20)
    supported: bool | None = None
    reason: str = Field(default="", max_length=1000)


class FieldCheck(Contract):
    key: CardFieldKey
    supported: bool
    reason: str = Field(default="", max_length=1000)


class MaterialRecord(Contract):
    material: str = Field(default="", max_length=300)
    composition: str = Field(default="", max_length=1000)
    process: str = Field(default="", max_length=1000)
    property: str = Field(default="", max_length=300)
    value: float | None = None
    value_text: str = Field(default="", max_length=200)
    unit: str = Field(default="", max_length=80)
    conditions: str = Field(default="", max_length=500)
    evidence: EvidenceRef | None = None
    status: Literal["accepted", "warning", "rejected"] = "warning"
    issues: list[str] = Field(default_factory=list, max_length=20)


class PaperCard(Contract):
    id: str = Field(min_length=32, max_length=32)
    document_id: str = Field(min_length=8, max_length=128)
    document_name: str = Field(min_length=1, max_length=500)
    title: str = Field(default="", max_length=500)
    authors: list[str] = Field(default_factory=list, max_length=30)
    year: int | None = Field(default=None, ge=1800, le=2100)
    venue: str = Field(default="", max_length=300)
    doi: str = Field(default="", max_length=300)
    fields: dict[CardFieldKey, CardField]
    status: CardStatus = "draft"
    model: str = Field(default="", max_length=160)
    source_chunk_count: int = Field(default=0, ge=0)
    truncated: bool = False
    verification: list[FieldCheck] = Field(default_factory=list, max_length=6)
    materials: list[MaterialRecord] = Field(default_factory=list, max_length=500)
    material_dataset_id: str | None = None
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def complete_fields(self) -> Self:
        if set(self.fields) != set(CARD_FIELD_KEYS):
            raise ValueError("论文卡片必须包含全部字段")
        for key, field in self.fields.items():
            if field.key != key:
                raise ValueError("字段键与内容不一致")
        return self

    def field(self, key: CardFieldKey) -> CardField:
        return self.fields[key]
