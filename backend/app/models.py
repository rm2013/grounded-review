"""Pydantic models shared by extractors, validation, the pipeline and the API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SourceSpan(BaseModel):
    quote: str
    section: str


class ExtractedValue(BaseModel):
    value: str
    source_span: SourceSpan | None = None


class FieldProvenance(BaseModel):
    origin: Literal["model", "rule"] = "model"
    extractor: str | None = None
    version: str | None = None
    rule_id: str | None = None
    rule_version: int | None = None


class ExtractedField(BaseModel):
    value: str | None = None
    confidence: float = 0.0
    source_span: SourceSpan | None = None
    alternatives: list[ExtractedValue] = Field(default_factory=list)
    provenance: FieldProvenance = Field(default_factory=FieldProvenance)


class ExtractionResult(BaseModel):
    extractor: str
    extractor_version: str
    fields: dict[str, ExtractedField]
    rules_applied: list[str] = Field(default_factory=list)


class RuleCheck(BaseModel):
    rule_id: str
    name: str
    description: str
    passed: bool
    details: str
    affected_fields: list[str] = Field(default_factory=list)


class ValidationResult(BaseModel):
    threshold: float
    checks: list[RuleCheck]
    rule_ids_fired: list[str]
    normalized_fields: dict[str, str | None]
    normalization_errors: dict[str, str] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)
    field_rule_ids: dict[str, list[str]] = Field(default_factory=dict)


class FieldDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["accept", "edit", "not_stated", "request_source_document"]
    value: str | None = Field(default=None, max_length=500)
    pattern: str | None = Field(default=None, max_length=200)


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(default="demo-reviewer", min_length=1, max_length=80)
    field_decisions: dict[str, FieldDecision] = Field(default_factory=dict, max_length=7)


class ReviewDecisionError(ValueError):
    """Raised when a submitted review decision is incomplete or invalid."""
