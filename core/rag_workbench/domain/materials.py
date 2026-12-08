"""Cross-paper normalized material property layer."""

from typing import Literal

from pydantic import Field

from rag_workbench.domain.models import Contract, utc_now

GroupStatus = Literal["single", "consistent", "series", "conflict"]
RecordRole = Literal["performance", "process", "composition"]
RecordStatus = Literal["accepted", "warning"]


class NormalizedMaterialRecord(Contract):
    id: str = Field(min_length=32, max_length=32)
    card_id: str = Field(min_length=8, max_length=128)
    document_id: str = Field(min_length=8, max_length=128)
    document_name: str = Field(min_length=1, max_length=500)
    material: str = Field(default="", max_length=300)
    material_key: str = Field(default="", max_length=500)
    formula: str | None = Field(default=None, max_length=300)
    elements: list[str] = Field(default_factory=list, max_length=20)
    composition: str = Field(default="", max_length=1000)
    composition_basis: str = Field(default="", max_length=20)
    process: str = Field(default="", max_length=1000)
    property_key: str = Field(default="", max_length=120)
    property_label: str = Field(default="", max_length=120)
    role: RecordRole = "performance"
    raw_property: str = Field(default="", max_length=300)
    raw_value: float | None = None
    raw_unit: str = Field(default="", max_length=80)
    value: float | None = None
    unit: str = Field(default="", max_length=80)
    dimension: str = Field(default="unknown", max_length=40)
    conditions: str = Field(default="", max_length=500)
    status: RecordStatus = "warning"
    issues: list[str] = Field(default_factory=list, max_length=30)
    source_status: Literal["accepted", "warning", "rejected"] = "warning"
    chunk_id: str = Field(default="", max_length=128)
    page: int | None = Field(default=None, ge=1)
    conflict_group: str | None = Field(default=None, max_length=32)
    duplicate_of: str | None = Field(default=None, max_length=32)


class MaterialGroup(Contract):
    id: str = Field(min_length=32, max_length=32)
    material_key: str = Field(min_length=1, max_length=500)
    material: str = Field(default="", max_length=300)
    property_key: str = Field(min_length=1, max_length=120)
    property_label: str = Field(default="", max_length=120)
    unit: str = Field(default="", max_length=80)
    conditions: str = Field(default="", max_length=500)
    process: str = Field(default="", max_length=1000)
    record_ids: list[str] = Field(default_factory=list, max_length=200)
    document_names: list[str] = Field(default_factory=list, max_length=200)
    values: list[float] = Field(default_factory=list, max_length=200)
    median: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    spread: float | None = None
    status: GroupStatus = "single"
    conflict_reason: str = Field(default="", max_length=500)


class MaterialLayer(Contract):
    id: str = Field(min_length=32, max_length=32)
    fingerprint: str = Field(default="", max_length=64)
    created_at: str = Field(default_factory=utc_now)
    record_count: int = Field(default=0, ge=0)
    duplicate_count: int = Field(default=0, ge=0)
    material_count: int = Field(default=0, ge=0)
    property_count: int = Field(default=0, ge=0)
    group_count: int = Field(default=0, ge=0)
    conflict_count: int = Field(default=0, ge=0)
    consistent_count: int = Field(default=0, ge=0)
    series_count: int = Field(default=0, ge=0)
    source_document_ids: list[str] = Field(default_factory=list, max_length=500)
    records: list[NormalizedMaterialRecord] = Field(default_factory=list, max_length=5000)
    groups: list[MaterialGroup] = Field(default_factory=list, max_length=5000)
    formula_backend: str = Field(default="builtin", max_length=40)
    notes: list[str] = Field(default_factory=list, max_length=20)

    @property
    def active_records(self) -> list[NormalizedMaterialRecord]:
        return [record for record in self.records if record.duplicate_of is None]
