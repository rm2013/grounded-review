"""Shared evaluation runner for the CLI, learning loop and API.

All default evaluation uses the held-out split. Predictions are normalized
values; a non-null raw value that cannot be normalized remains a non-null
wrong prediction rather than an abstention.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import confidence_threshold, golden_path
from app.core import FIELDS, NormalizationError, normalize_field
from app.extractors.mock import MockExtractor
from app.metrics import (
    compute_field_metrics,
    determinism_share,
    never_route_baseline,
    routing_metrics,
    safe_div,
)
from app.models import ExtractionResult, ValidationResult
from app.pipeline import run_pipeline
from app.rules_engine import enabled_rules, load_registry

ROOT = Path(__file__).resolve().parents[2]


def load_golden(split: str | None = None) -> list[dict[str, Any]]:
    data = json.loads(golden_path().read_text(encoding="utf-8"))
    records = data["records"]
    if split:
        records = [r for r in records if r.get("split") == split]
    return records


def record_document(record: dict[str, Any]) -> str:
    return (ROOT / record["document"]).read_text(encoding="utf-8")


def _normalized_prediction(field: str, raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        normalized = normalize_field(field, raw)
    except NormalizationError:
        return raw
    return normalized if normalized is not None else raw


def evaluate_system(
    extractor: Any,
    rules: list[dict[str, Any]] | None = None,
    records: list[dict[str, Any]] | None = None,
    *,
    split_label: str = "held-out",
    threshold: float | None = None,
    persist: bool = False,
) -> dict[str, Any]:
    records = records if records is not None else load_golden(split="heldout")
    rules = rules or []
    threshold = confidence_threshold() if threshold is None else threshold

    gold_by_field: dict[str, list[str | None]] = {field: [] for field in FIELDS}
    pred_by_field: dict[str, list[str | None]] = {field: [] for field in FIELDS}
    expected_positive: list[bool] = []
    predicted_positive: list[bool] = []
    per_record: dict[str, dict[str, Any]] = {}

    rule_fields = 0
    model_fields = 0
    rule_fields_correct = 0
    rule_fields_total = len(records) * len(FIELDS)
    determinism_by_field: dict[str, dict[str, int]] = {
        field: {"rule": 0, "model": 0, "rule_correct": 0} for field in FIELDS
    }

    for record in records:
        doc = record_document(record)
        out = run_pipeline(
            record_id=record["record_id"],
            title=record["title"],
            document=doc,
            extractor=extractor,
            rules=rules,
            persist=persist,
            threshold=threshold,
        )
        extraction = ExtractionResult.model_validate(out["extraction"])
        validation = ValidationResult.model_validate(out["validation"])

        predicted_values: dict[str, str | None] = {}
        wrong_fields: list[str] = []
        provenance: dict[str, dict[str, Any]] = {}
        for field in FIELDS:
            raw = extraction.fields[field].value
            pred = _normalized_prediction(field, raw)
            gold = record["expected_fields"].get(field)
            predicted_values[field] = pred
            gold_by_field[field].append(gold)
            pred_by_field[field].append(pred)
            if pred != gold:
                wrong_fields.append(field)
            prov = extraction.fields[field].provenance.model_dump()
            provenance[field] = prov
            if prov.get("origin") == "rule":
                rule_fields += 1
                determinism_by_field[field]["rule"] += 1
                if pred == gold:
                    rule_fields_correct += 1
                    determinism_by_field[field]["rule_correct"] += 1
            else:
                model_fields += 1
                determinism_by_field[field]["model"] += 1
            if not prov.get("rule_id"):
                # A non-rule field keeps model provenance in the per-field map.
                provenance[field] = prov

        expected = bool(record["needs_review"])
        routed = out["route"] == "human_review"
        expected_positive.append(expected)
        predicted_positive.append(routed)
        field_correct = not wrong_fields
        route_correct = routed == expected
        record_correct = field_correct and route_correct
        silent_error = (not routed) and (not field_correct)
        per_record[record["record_id"]] = {
            "record_id": record["record_id"],
            "title": record["title"],
            "split": record.get("split"),
            "route": out["route"],
            "needs_review": expected,
            "rule_ids_fired": list(out["rule_ids_fired"]),
            "predicted_values": predicted_values,
            "gold_values": {field: record["expected_fields"].get(field) for field in FIELDS},
            "wrong_fields": wrong_fields,
            "field_correct": field_correct,
            "route_correct": route_correct,
            "record_correct": record_correct,
            "silent_error": silent_error,
            "provenance": provenance,
        }

    field_metrics = compute_field_metrics(gold_by_field, pred_by_field)
    routing = routing_metrics(expected_positive, predicted_positive)
    never_route = never_route_baseline(expected_positive)
    silent_ids = [rid for rid, r in per_record.items() if r["silent_error"]]
    auto_accepted = [rid for rid, r in per_record.items() if r["route"] == "auto_accept"]
    det = determinism_share(rule_fields, model_fields)
    rule_accuracy = safe_div(rule_fields_correct, rule_fields)

    return {
        "split": split_label,
        "record_ids": [r["record_id"] for r in records],
        "n_records": len(records),
        "field_slots": rule_fields_total,
        "field_metrics": field_metrics,
        "routing": routing,
        "never_route_baseline": never_route,
        "silent_errors": {
            "count": len(silent_ids),
            "auto_accepted": len(auto_accepted),
            "rate": safe_div(len(silent_ids), len(auto_accepted)),
            "record_ids": silent_ids,
        },
        "determinism": {
            "resolved_by_rule": rule_fields,
            "resolved_by_model": model_fields,
            "total_fields": rule_fields_total,
            "share": det["share"],
            "percentage": det["percentage"],
            "rule_fields_correct": rule_fields_correct,
            "rule_resolved_accuracy": rule_accuracy,
            "by_field": determinism_by_field,
        },
        "records": per_record,
    }


def evaluate_baseline(records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return evaluate_system(
        MockExtractor.baseline(),
        rules=[],
        records=records if records is not None else load_golden(split="heldout"),
        split_label="held-out",
    )


def evaluate_active(records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    registry = load_registry()
    return evaluate_system(
        MockExtractor.active(),
        rules=enabled_rules(registry),
        records=records if records is not None else load_golden(split="heldout"),
        split_label="held-out",
    )
