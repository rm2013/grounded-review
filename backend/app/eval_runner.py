"""Shared evaluation runner for the CLI, learning loop and API.

All evaluation defaults to the 300-record benchmark's held-out split (110
records). The 40-record walkthrough set is used only by the walkthrough and
review queue. Predictions are normalized values; a non-null raw value that
cannot be normalized remains a non-null wrong prediction rather than an
abstention.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from app.config import (
    benchmark_golden_path,
    bootstrap_samples,
    bootstrap_seed,
    confidence_threshold,
    configured_confidence_threshold,
    golden_path,
)
from app.core import FIELDS, NormalizationError, normalize_field
from app.extractors.mock import MockExtractor
from app.metrics import (
    compute_field_metrics,
    determinism_share,
    routing_metrics,
    safe_div,
    wilson_interval,
)
from app.models import ExtractionResult
from app.pipeline import run_pipeline
from app.rules_engine import enabled_rules, load_registry

ROOT = Path(__file__).resolve().parents[2]
EXTRACTION_RULE_KINDS = {"regex", "lookup", "normalization"}


def golden_path_for(dataset: str) -> Path:
    return benchmark_golden_path() if dataset == "benchmark" else golden_path()


def load_golden(split: str | None = None, dataset: str = "benchmark") -> list[dict[str, Any]]:
    data = json.loads(golden_path_for(dataset).read_text(encoding="utf-8"))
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


def _format_drift_diagnostics(
    records: list[dict[str, Any]],
    per_record: dict[str, dict[str, Any]],
    rules: list[dict[str, Any]],
    *,
    samples: int,
    seed: int,
    include_intervals: bool,
) -> dict[str, Any]:
    extraction_rules = [
        r
        for r in rules
        if r.get("status") == "promoted"
        and bool(r.get("enabled", True))
        and r.get("kind") in EXTRACTION_RULE_KINDS
        and r.get("field") in FIELDS
    ]
    drift_records = [r for r in records if r.get("slice") == "format_drift"]
    if not drift_records:
        return {
            "slice": "format_drift",
            "record_count": 0,
            "rule_count": len(extraction_rules),
            "targeted_slots": 0,
            "resolved_by_promoted_rule": 0,
            "rule_coverage_under_drift": None,
            "rule_coverage_under_drift_ci": None,
            "interval_method": "wilson",
            "per_rule": [],
            "examples": [],
            "records_routed_to_review": 0,
            "records_fell_back_to_model": 0,
        }

    # Per-drift-record, per-rule evidence.
    per_record_correct: list[int] = []
    per_record_slots: list[int] = []
    per_rule_accum: dict[str, dict[str, int]] = {
        r["id"]: {"fires": 0, "correct": 0, "slots": 0} for r in extraction_rules
    }
    records_routed = 0
    records_fallback = 0
    examples: list[dict[str, Any]] = []
    for record in drift_records:
        rid = record["record_id"]
        rec = per_record[rid]
        if rec["route"] == "human_review":
            records_routed += 1
        slot_correct = 0
        slot_total = 0
        fallback = False
        sample_fields: dict[str, Any] = {}
        for rule in extraction_rules:
            field = rule["field"]
            gold = rec["gold_values"].get(field)
            if gold is None:
                continue
            slot_total += 1
            per_rule_accum[rule["id"]]["slots"] += 1
            prov = rec["provenance"].get(field, {})
            fired = prov.get("origin") == "rule" and prov.get("rule_id") == rule["id"]
            correct = fired and rec["predicted_values"].get(field) == gold
            if fired:
                per_rule_accum[rule["id"]]["fires"] += 1
            if correct:
                slot_correct += 1
                per_rule_accum[rule["id"]]["correct"] += 1
            if prov.get("origin") != "rule":
                fallback = True
            sample_fields[field] = {
                "raw": rec.get("raw_values", {}).get(field),
                "normalized": rec["predicted_values"].get(field),
                "gold": gold,
                "origin": prov.get("origin"),
                "rule_id": prov.get("rule_id"),
            }
        per_record_correct.append(slot_correct)
        per_record_slots.append(slot_total)
        if fallback:
            records_fallback += 1
        if len(examples) < 2 and (
            (rec["route"] == "human_review" and not any(e["route"] == "human_review" for e in examples))
            or (rec["route"] == "auto_accept" and not any(e["route"] == "auto_accept" for e in examples))
        ):
            examples.append(
                {
                    "record_id": rid,
                    "title": record["title"],
                    "route": rec["route"],
                    "rule_ids_fired": rec["rule_ids_fired"],
                    "fields": sample_fields,
                }
            )

    total_correct = sum(per_record_correct)
    total_slots = sum(per_record_slots)
    coverage = safe_div(total_correct, total_slots)
    coverage_ci = wilson_interval(total_correct, total_slots) if total_slots else None

    per_rule = []
    for rule in extraction_rules:
        a = per_rule_accum[rule["id"]]
        ci = wilson_interval(a["correct"], a["slots"]) if a["slots"] else None
        per_rule.append(
            {
                "rule_id": rule["id"],
                "field": rule["field"],
                "fires": a["fires"],
                "correct": a["correct"],
                "slots": a["slots"],
                "coverage": safe_div(a["correct"], a["slots"]),
                "coverage_ci": ci,
                "wilson_ci": ci,
            }
        )

    return {
        "slice": "format_drift",
        "record_count": len(drift_records),
        "rule_count": len(extraction_rules),
        "targeted_slots": total_slots,
        "resolved_by_promoted_rule": total_correct,
        "rule_coverage_under_drift": coverage,
        "rule_coverage_under_drift_ci": coverage_ci,
        "rule_coverage_under_drift_wilson_ci": coverage_ci,
        "interval_method": "wilson",
        "records_routed_to_review": records_routed,
        "records_fell_back_to_model": records_fallback,
        "per_rule": per_rule,
        "examples": examples,
    }


def _slice_diagnostics(
    records: list[dict[str, Any]],
    per_record: dict[str, dict[str, Any]],
    slice_name: str,
    *,
    track_r6: bool = False,
) -> dict[str, Any]:
    subset = [r for r in records if r.get("slice") == slice_name]
    ids = [r["record_id"] for r in subset]
    routed = [rid for rid in ids if per_record[rid]["route"] == "human_review"]
    silent = [rid for rid in ids if per_record[rid]["silent_error"]]
    result: dict[str, Any] = {
        "slice": slice_name,
        "record_count": len(ids),
        "record_ids": ids,
        "routed_to_review": len(routed),
        "auto_accepted": len(ids) - len(routed),
        "silent_errors": len(silent),
        "silent_error_record_ids": silent,
    }
    if track_r6:
        detected = [rid for rid in ids if "R6" in per_record[rid]["rule_ids_fired"]]
        result["detected_by_r6"] = len(detected)
        result["missed_by_r6"] = len(ids) - len(detected)
        result["detected_by_r6_record_ids"] = detected
    return result


def evaluate_system(
    extractor: Any,
    rules: list[dict[str, Any]] | None = None,
    records: list[dict[str, Any]] | None = None,
    *,
    dataset: str = "benchmark",
    split_label: str = "held-out",
    threshold: float | None = None,
    persist: bool = False,
    include_intervals: bool = True,
) -> dict[str, Any]:
    records = records if records is not None else load_golden("heldout", dataset=dataset)
    rules = rules or []
    threshold = confidence_threshold() if threshold is None else threshold
    samples = bootstrap_samples()
    seed = bootstrap_seed()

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
    per_record_rule_fields: list[int] = []
    per_record_rule_correct: list[int] = []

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
        raw_values = {field: extraction.fields[field].value for field in FIELDS}
        predicted_values: dict[str, str | None] = {}
        wrong_fields: list[str] = []
        provenance: dict[str, dict[str, Any]] = {}
        rec_rule_fields = 0
        rec_rule_correct = 0
        for field in FIELDS:
            raw = raw_values[field]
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
                rec_rule_fields += 1
                determinism_by_field[field]["rule"] += 1
                if pred == gold:
                    rule_fields_correct += 1
                    rec_rule_correct += 1
                    determinism_by_field[field]["rule_correct"] += 1
            else:
                model_fields += 1
                determinism_by_field[field]["model"] += 1
        per_record_rule_fields.append(rec_rule_fields)
        per_record_rule_correct.append(rec_rule_correct)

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
            "dataset": record.get("dataset", dataset),
            "split": record.get("split"),
            "slice": record.get("slice", "standard"),
            "route": out["route"],
            "needs_review": expected,
            "rule_ids_fired": list(out["rule_ids_fired"]),
            "raw_values": raw_values,
            "predicted_values": predicted_values,
            "gold_values": {field: record["expected_fields"].get(field) for field in FIELDS},
            "wrong_fields": wrong_fields,
            "field_correct": field_correct,
            "route_correct": route_correct,
            "record_correct": record_correct,
            "silent_error": silent_error,
            "provenance": provenance,
        }

    field_metrics = compute_field_metrics(
        gold_by_field,
        pred_by_field,
        bootstrap=include_intervals,
        samples=samples,
        seed=seed,
    )
    routing = routing_metrics(
        expected_positive,
        predicted_positive,
        bootstrap=include_intervals,
        samples=samples,
        seed=seed,
    )
    never_route = routing_metrics(
        expected_positive,
        [False] * len(expected_positive),
        bootstrap=include_intervals,
        samples=samples,
        seed=seed,
    )

    silent_ids = [rid for rid, r in per_record.items() if r["silent_error"]]
    auto_accepted = [rid for rid, r in per_record.items() if r["route"] == "auto_accept"]
    n_records = len(records)
    silent_rate_all = safe_div(len(silent_ids), n_records)
    silent_rate_auto = safe_div(len(silent_ids), len(auto_accepted))

    det = determinism_share(rule_fields, model_fields)
    rule_accuracy = safe_div(rule_fields_correct, rule_fields)
    # Item 2: proportions use Wilson (not bootstrap), including determinism
    # share and rule-resolved accuracy.
    det_share_ci = wilson_interval(rule_fields, rule_fields_total) if include_intervals else None
    rule_accuracy_ci = wilson_interval(rule_fields_correct, rule_fields) if include_intervals else None

    drift = _format_drift_diagnostics(
        records,
        per_record,
        rules,
        samples=samples,
        seed=seed,
        include_intervals=include_intervals,
    )
    residual = _slice_diagnostics(records, per_record, "residual_unruleable")
    r6_format_drift = _slice_diagnostics(
        records, per_record, "r6_format_drift", track_r6=True
    )

    return {
        "dataset": dataset,
        "split": split_label,
        "threshold": threshold,
        "record_ids": [r["record_id"] for r in records],
        "n_records": n_records,
        "field_slots": rule_fields_total,
        "field_metrics": field_metrics,
        "routing": routing,
        "never_route_baseline": never_route,
        "silent_errors": {
            "definition": "Auto-accepted record with at least one wrong normalized field value",
            "count": len(silent_ids),
            "heldout_records": n_records,
            "rate": silent_rate_all,
            "rate_ci": wilson_interval(len(silent_ids), n_records),
            "rate_interval_method": "wilson",
            "auto_accepted": len(auto_accepted),
            "rate_among_auto_accepted": silent_rate_auto,
            "rate_among_auto_accepted_ci": wilson_interval(len(silent_ids), len(auto_accepted)),
            "rate_among_auto_accepted_note": (
                "Secondary: this rate among auto-accepted records can fall merely because the auto-accepted "
                "denominator grew, so the headline is the count and rate over all held-out records."
            ),
            "record_ids": silent_ids,
        },
        "determinism": {
            "resolved_by_rule": rule_fields,
            "resolved_by_model": model_fields,
            "total_fields": rule_fields_total,
            "share": det["share"],
            "share_ci": det_share_ci,
            "percentage": det["percentage"],
            "rule_fields_correct": rule_fields_correct,
            "rule_resolved_accuracy": rule_accuracy,
            "rule_resolved_accuracy_ci": rule_accuracy_ci,
            "interval_method": "wilson",
            "by_field": determinism_by_field,
        },
        "format_drift": drift,
        "residual": residual,
        "r6_format_drift": r6_format_drift,
        "records": per_record,
    }


def evaluate_baseline(
    records: list[dict[str, Any]] | None = None,
    *,
    dataset: str = "benchmark",
    include_intervals: bool = True,
) -> dict[str, Any]:
    return evaluate_system(
        MockExtractor.baseline(),
        rules=[],
        records=records if records is not None else load_golden("heldout", dataset=dataset),
        dataset=dataset,
        split_label="held-out",
        threshold=configured_confidence_threshold(),
        include_intervals=include_intervals,
    )


def evaluate_active(
    records: list[dict[str, Any]] | None = None,
    *,
    dataset: str = "benchmark",
    include_intervals: bool = True,
) -> dict[str, Any]:
    registry = load_registry()
    threshold = float(registry.get("selected_r4_threshold", configured_confidence_threshold()))
    return evaluate_system(
        MockExtractor.active(),
        rules=enabled_rules(registry),
        records=records if records is not None else load_golden("heldout", dataset=dataset),
        dataset=dataset,
        split_label="held-out",
        threshold=threshold,
        include_intervals=include_intervals,
    )
