"""Deterministic validation rules R1-R5 used to route every record.

Each rule has an ID, a stable name, and a plain-English description. A record
is auto-accepted only when every rule passes. The extractor/model never
supplies a route or an approval.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.core import FIELDS, NormalizationError, normalize_field
from app.models import ExtractionResult, RuleCheck, ValidationResult
from app.spans import section_for


@dataclass(frozen=True)
class RuleDefinition:
    rule_id: str
    name: str
    description: str


RULES: tuple[RuleDefinition, ...] = (
    RuleDefinition(
        "R1",
        "required_field_present",
        "Every required field has a non-empty extracted value.",
    ),
    RuleDefinition(
        "R2",
        "source_span_grounded",
        "Every extracted value is backed by a source_span quote that appears literally in the document.",
    ),
    RuleDefinition(
        "R3",
        "no_conflicting_duplicates",
        "No field is stated twice with different normalized values.",
    ),
    RuleDefinition(
        "R4",
        "confidence_threshold",
        "Every extracted value has a confidence at or above the configured threshold.",
    ),
    RuleDefinition(
        "R5",
        "currency_and_date_normalize",
        "Currency and maturity date normalize cleanly to a supported code and calendar date.",
    ),
    RuleDefinition(
        "R6",
        "footnote_modified_value",
        "A table footnote in the synthetic 'Footnote N - ...' format containing a numeric value or modification wording routes the record to human review. Benign numeric footnotes are false positives; nonstandard labels such as 'Note 1' and unlabelled prose changes are not detected.",
    ),
)

RULE_BY_ID: dict[str, RuleDefinition] = {rule.rule_id: rule for rule in RULES}

# R6 is a promoted validator candidate, not part of the always-on R1-R5 baseline.
FOOTNOTE_MODIFIER_CUES: tuple[str, ...] = (
    "applies only",
    "after the first",
    "after the first anniversary",
    "increases to",
    "increased to",
    "the table shows the initial",
    "replaces",
    "supersedes",
    "is amended to",
    "shall be increased",
    "step-up",
)
FOOTNOTE_LINE_RE = re.compile(r"^\s*Footnote\s+(\d+)\s*[-–—:.]\s*(.*)$", re.IGNORECASE)


def detect_footnote_values(document: str) -> list[dict]:
    """Find footnotes that may change a table value.

    R6 is deliberately conservative: any table footnote whose text contains a
    number OR a modification cue is flagged. It does not attempt to understand
    the footnote's legal effect, so benign numeric footnotes are false
    positives. This is the documented limit of the detector.
    """
    detections: list[dict] = []
    lines = document.splitlines()
    offset = 0
    for line in lines:
        match = FOOTNOTE_LINE_RE.match(line)
        if match:
            remainder = match.group(2).strip()
            has_numeric = bool(re.search(r"\d", remainder))
            lowered = remainder.lower()
            cues = [cue for cue in FOOTNOTE_MODIFIER_CUES if cue in lowered]
            if has_numeric or cues:
                detections.append(
                    {
                        "footnote": f"Footnote {match.group(1)}",
                        "line": line.strip(),
                        "section": section_for(document, offset),
                        "has_numeric": has_numeric,
                        "modifier_cues": cues,
                    }
                )
        offset += len(line) + 1
    return detections


def _extraction_dict(extraction: ExtractionResult | dict) -> dict:
    if isinstance(extraction, ExtractionResult):
        return extraction.model_dump()
    return extraction


def _raw(field_data: dict | None) -> str | None:
    if not field_data:
        return None
    value = field_data.get("value")
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _conflict_key(field: str, raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        normalized = normalize_field(field, raw)
    except NormalizationError:
        normalized = None
    return normalized if normalized is not None else raw.strip().lower()


def validate_extraction(
    document: str,
    extraction: ExtractionResult | dict,
    threshold: float = 0.80,
    *,
    include_r6: bool = False,
) -> ValidationResult:
    data = _extraction_dict(extraction)
    fields: dict = data.get("fields") or {}

    normalized_fields: dict[str, str | None] = {}
    normalization_errors: dict[str, str] = {}
    for field in FIELDS:
        raw = _raw(fields.get(field))
        if raw is None:
            normalized_fields[field] = None
            continue
        try:
            normalized_fields[field] = normalize_field(field, raw)
        except NormalizationError as exc:
            normalized_fields[field] = None
            normalization_errors[field] = str(exc)

    checks: list[RuleCheck] = []
    checks_by_id: dict[str, RuleCheck] = {}

    # R1 - every required field has a value
    missing = [field for field in FIELDS if _raw(fields.get(field)) is None]
    r1 = RuleCheck(
        rule_id="R1",
        name=RULE_BY_ID["R1"].name,
        description=RULE_BY_ID["R1"].description,
        passed=not missing,
        details=(
            "All 7 required fields have extracted values."
            if not missing
            else "Missing required field(s): " + ", ".join(missing) + "."
        ),
        affected_fields=missing,
    )
    checks.append(r1)
    checks_by_id["R1"] = r1

    # R2 - every quote appears literally in the document
    r2_fields: list[str] = []
    r2_messages: list[str] = []
    for field in FIELDS:
        field_data = fields.get(field) or {}
        if _raw(field_data) is None:
            continue
        spans = [("extracted value", field_data.get("source_span"))]
        for i, alt in enumerate(field_data.get("alternatives") or [], start=1):
            spans.append((f"alternative value #{i}", alt.get("source_span")))
        for label, span in spans:
            quote = (span or {}).get("quote")
            section = (span or {}).get("section")
            if not quote or not str(quote).strip():
                r2_fields.append(field)
                r2_messages.append(f"{field} ({label}) has no source quote")
            elif str(quote) not in document:
                r2_fields.append(field)
                r2_messages.append(f"{field} ({label}) quote is not in the document: {quote!r}")
            elif not section:
                r2_fields.append(field)
                r2_messages.append(f"{field} ({label}) has no section reference")
    r2_fields = list(dict.fromkeys(r2_fields))
    r2 = RuleCheck(
        rule_id="R2",
        name=RULE_BY_ID["R2"].name,
        description=RULE_BY_ID["R2"].description,
        passed=not r2_fields,
        details=(
            "All extracted values have source quotes that appear literally in the document."
            if not r2_fields
            else "; ".join(r2_messages) + "."
        ),
        affected_fields=r2_fields,
    )
    checks.append(r2)
    checks_by_id["R2"] = r2

    # R3 - no conflicting duplicate values
    r3_fields: list[str] = []
    r3_messages: list[str] = []
    for field in FIELDS:
        field_data = fields.get(field) or {}
        primary = _raw(field_data)
        alternatives = [
            str(alt.get("value")).strip()
            for alt in (field_data.get("alternatives") or [])
            if alt.get("value") is not None and str(alt.get("value")).strip()
        ]
        if primary is None and not alternatives:
            continue
        raws = ([primary] if primary is not None else []) + alternatives
        keys: list[str] = []
        for raw in raws:
            key = _conflict_key(field, raw)
            if key is not None and key not in keys:
                keys.append(key)
        if len(keys) > 1:
            r3_fields.append(field)
            rendered = "; ".join(
                f"{raw} (normalized: {_conflict_key(field, raw)})" for raw in raws
            )
            r3_messages.append(f"{field} has conflicting stated values: {rendered}")
    r3 = RuleCheck(
        rule_id="R3",
        name=RULE_BY_ID["R3"].name,
        description=RULE_BY_ID["R3"].description,
        passed=not r3_fields,
        details=(
            "No field has conflicting duplicate values."
            if not r3_fields
            else "; ".join(r3_messages) + "."
        ),
        affected_fields=r3_fields,
    )
    checks.append(r3)
    checks_by_id["R3"] = r3

    # R4 - confidence threshold
    r4_fields: list[str] = []
    r4_messages: list[str] = []
    for field in FIELDS:
        field_data = fields.get(field) or {}
        if _raw(field_data) is None:
            continue
        confidence = float(field_data.get("confidence", 0.0) or 0.0)
        if confidence < threshold - 1e-12:
            r4_fields.append(field)
            r4_messages.append(f"{field} ({confidence:.2f})")
    r4 = RuleCheck(
        rule_id="R4",
        name=RULE_BY_ID["R4"].name,
        description=RULE_BY_ID["R4"].description,
        passed=not r4_fields,
        details=(
            f"All extracted values meet the confidence threshold of {threshold:.2f}."
            if not r4_fields
            else f"Below the confidence threshold of {threshold:.2f}: " + ", ".join(r4_messages) + "."
        ),
        affected_fields=r4_fields,
    )
    checks.append(r4)
    checks_by_id["R4"] = r4

    # R5 - currency and maturity date normalize cleanly
    r5_fields: list[str] = []
    r5_messages: list[str] = []
    for field in ("currency", "maturity_date"):
        raw = _raw(fields.get(field))
        if raw is None:
            continue
        if field in normalization_errors:
            r5_fields.append(field)
            r5_messages.append(f"{field} ({raw!r}): {normalization_errors[field]}")
        elif normalized_fields.get(field) is None:
            r5_fields.append(field)
            r5_messages.append(f"{field} ({raw!r}) did not normalize.")
    r5 = RuleCheck(
        rule_id="R5",
        name=RULE_BY_ID["R5"].name,
        description=RULE_BY_ID["R5"].description,
        passed=not r5_fields,
        details=(
            "Currency and maturity date normalize cleanly."
            if not r5_fields
            else "; ".join(r5_messages) + "."
        ),
        affected_fields=r5_fields,
    )
    checks.append(r5)
    checks_by_id["R5"] = r5

    # R6 - optional promoted validator for footnote-modified values
    if include_r6:
        detections = detect_footnote_values(document)
        r6_messages: list[str] = []
        for det in detections:
            if det["modifier_cues"]:
                why = "modification cue: " + ", ".join(det["modifier_cues"])
            else:
                why = "numeric footnote (conservative match)"
            r6_messages.append(f"{det['section']} / {det['footnote']}: {det['line']} [{why}]")
        r6 = RuleCheck(
            rule_id="R6",
            name=RULE_BY_ID["R6"].name,
            description=RULE_BY_ID["R6"].description,
            passed=not detections,
            details=(
                "No numeric or modifying table footnotes found."
                if not detections
                else "Potential footnote-modified values: " + " | ".join(r6_messages)
            ),
            affected_fields=[],
        )
        checks.append(r6)
        checks_by_id["R6"] = r6

    field_rule_ids: dict[str, list[str]] = {field: [] for field in FIELDS}
    for check in checks:
        if check.passed:
            continue
        for field in check.affected_fields:
            field_rule_ids.setdefault(field, [])
            if check.rule_id not in field_rule_ids[field]:
                field_rule_ids[field].append(check.rule_id)

    return ValidationResult(
        threshold=threshold,
        checks=checks,
        rule_ids_fired=[check.rule_id for check in checks if not check.passed],
        normalized_fields=normalized_fields,
        normalization_errors=normalization_errors,
        missing_fields=missing,
        field_rule_ids=field_rule_ids,
    )
