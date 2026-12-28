"""Application services used by the FastAPI layer and scripts."""
from __future__ import annotations

import hmac
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.audit import (
    append_audit_entry,
    read_audit_log,
    read_reviews,
    save_review,
    utc_now_iso,
)
from app.banner import BANNER, RESULTS_LABEL, SYNTHETIC_NOTE
from app.config import (
    ROOT,
    audit_log_path,
    audit_seed_path,
    benchmark_dir,
    confidence_threshold,
    configured_confidence_threshold,
    corrections_path,
    cron_secret,
    data_dir,
    nightly_reset_marker_path,
    nightly_reset_schedule,
    public_mode,
    r6_fp_budget,
    r6_min_heldout_flags,
    r6_min_routing_precision,
    reports_dir,
    reviews_path,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.core import FIELD_LABELS, FIELDS, NormalizationError, format_field_value, normalize_field
from app.eval_runner import evaluate_active, evaluate_baseline, evaluate_system, load_golden
from app.metrics import efficient_frontier, routing_metrics
from app.models import ExtractionResult, ReviewDecisionError, ValidationResult
from app.pipeline import review_decision_from_payload, run_pipeline
from app.rule_learning import cluster_corrections, load_corrections
from app.rules import RULES, detect_footnote_values
from app.rules_engine import enabled_rules, load_registry, set_rule_enabled
from app.security import (
    PUBLIC_MODE_REVIEW_MESSAGE,
    PUBLIC_MODE_TOGGLE_MESSAGE,
    PublicModeError,
)

WALKTHROUGH_QUESTION = "What happens when a financial review is missing a source?"
NAMED_RECORDS = ["record_complete", "record_missing_source"]
SPLIT_NOTE = (
    "Corrections and candidate rules come only from the benchmark learning split through a scripted synthetic "
    "reviewer. Every promotion gate and every reported evaluation number uses the benchmark held-out split. "
    "The 40-record walkthrough set is disjoint from the benchmark."
)

WALKTHROUGH_DATASET = {
    "name": "walkthrough",
    "label": "Dataset: 40-record walkthrough set",
    "chip_label": "40-record walkthrough set",
    "records": 40,
    "learning": 28,
    "heldout": 12,
}
BENCHMARK_DATASET = {
    "name": "benchmark",
    "label": "Dataset: 300-record benchmark (190 learning + 110 held-out)",
    "chip_label": "300-record benchmark",
    "records": 300,
    "learning": 190,
    "heldout": 110,
}


def walkthrough_golden_records() -> list[dict[str, Any]]:
    return load_golden(dataset="walkthrough")


def golden_by_id() -> dict[str, dict[str, Any]]:
    return {r["record_id"]: r for r in walkthrough_golden_records()}


def record_document(record: dict[str, Any]) -> str:
    return (ROOT / record["document"]).read_text(encoding="utf-8")


def rule_catalog() -> list[dict[str, Any]]:
    return [
        {"rule_id": r.rule_id, "name": r.name, "description": r.description} for r in RULES
    ]


def _field_status(rule_ids: list[str]) -> str:
    if not rule_ids:
        return "clear"
    if "R1" in rule_ids:
        return "missing"
    if "R2" in rule_ids:
        return "ungrounded"
    if "R3" in rule_ids:
        return "conflict"
    if "R4" in rule_ids:
        return "low_confidence"
    if "R5" in rule_ids:
        return "normalization"
    return "flagged"


def build_record_view(
    record: dict[str, Any],
    *,
    extractor: Any = None,
    rules: Any = None,
    include_expected: bool = False,
    precomputed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    document = record_document(record)
    if precomputed is None:
        kwargs: dict[str, Any] = {
            "record_id": record["record_id"],
            "title": record["title"],
            "document": document,
            "extractor": extractor,
            "persist": False,
        }
        if rules is not None:
            kwargs["rules"] = rules
        out = run_pipeline(**kwargs)
    else:
        out = precomputed
    extraction = ExtractionResult.model_validate(out["extraction"])
    validation = ValidationResult.model_validate(out["validation"])
    normalized = validation.normalized_fields

    field_views: dict[str, Any] = {}
    for field in FIELDS:
        fd = extraction.fields[field]
        raw = fd.value
        norm = normalized.get(field)
        rule_ids = validation.field_rule_ids.get(field, [])
        field_views[field] = {
            "field": field,
            "label": FIELD_LABELS[field],
            "value": raw,
            "normalized": norm,
            "display": format_field_value(field, norm, raw),
            "confidence": fd.confidence,
            "source_span": fd.source_span.model_dump() if fd.source_span else None,
            "alternatives": [alt.model_dump() for alt in fd.alternatives],
            "provenance": fd.provenance.model_dump(),
            "origin": fd.provenance.origin,
            "rule_id": fd.provenance.rule_id,
            "rule_ids": rule_ids,
            "status": _field_status(rule_ids),
            "normalization_error": validation.normalization_errors.get(field),
        }

    checks = [c.model_dump() for c in validation.checks]
    evidence_gaps = [
        {
            "rule_id": c["rule_id"],
            "name": c["name"],
            "description": c["description"],
            "details": c["details"],
            "affected_fields": c["affected_fields"],
            "affected_labels": [FIELD_LABELS.get(f, f) for f in c["affected_fields"]],
        }
        for c in checks
        if not c["passed"]
    ]

    view: dict[str, Any] = {
        "record_id": record["record_id"],
        "title": record["title"],
        "split": record.get("split"),
        "document": document,
        "route": out["route"],
        "rule_ids_fired": list(out["rule_ids_fired"]),
        "extraction": {
            "extractor": extraction.extractor,
            "extractor_version": extraction.extractor_version,
            "rules_applied": extraction.rules_applied,
        },
        "fields": field_views,
        "validation": {
            "threshold": validation.threshold,
            "checks": checks,
            "rule_ids_fired": list(validation.rule_ids_fired),
            "missing_fields": list(validation.missing_fields),
            "normalization_errors": dict(validation.normalization_errors),
            "field_rule_ids": {k: list(v) for k, v in validation.field_rule_ids.items()},
        },
        "evidence_gaps": evidence_gaps,
        "rule_catalog": rule_catalog(),
    }
    if include_expected:
        view["expected"] = {
            "fields": record["expected_fields"],
            "needs_review": record["needs_review"],
            "rule_ids": record.get("expected_rule_ids", []),
        }
    return view


# ---------------------------------------------------------------------------
# Walkthrough
# ---------------------------------------------------------------------------


def r6_summary() -> dict[str, Any]:
    """Benchmark held-out R6 cost summary shared by Walkthrough and Eval."""
    report = read_learn_report()
    candidates = (report or {}).get("rules", {}).get("candidates", [])
    r6 = next((c for c in candidates if c.get("id") == "R6"), None)
    if not r6:
        return {
            "available": False,
            "fires": None,
            "correct": None,
            "false_positives": None,
            "cost_per_true_catch": None,
            "note": "Run `make learn` to compute R6 cost per true catch.",
        }
    held = (r6.get("evidence") or {}).get("heldout_split") or {}
    fires = int(held.get("fires", 0))
    correct = int(held.get("correct", 0))
    live_registry = load_registry()
    live_r6 = next((r for r in live_registry.get("rules", []) if r.get("id") == "R6"), None)
    enabled_live = bool(live_r6 and live_r6.get("enabled") and live_r6.get("status") == "promoted")
    return {
        "available": True,
        "enabled_live": enabled_live,
        "fires": fires,
        "correct": correct,
        "false_positives": fires - correct,
        "cost_per_true_catch": (fires / correct) if correct else None,
        "precision": held.get("precision"),
        "precision_ci": held.get("precision_ci"),
        "note": (
            "Cost per true catch = flags / correct = "
            f"{fires} / {correct} on the 300-record benchmark held-out split "
            f"({fires - correct} benign false positives)."
        ),
    }


def get_walkthrough() -> dict[str, Any]:
    records = golden_by_id()
    views = [
        build_record_view(records[rid], include_expected=False) for rid in NAMED_RECORDS
    ]
    by_id = {v["record_id"]: v for v in views}
    complete = by_id["record_complete"]
    missing = by_id["record_missing_source"]
    only_missing_rules = [r for r in missing["rule_ids_fired"] if r not in complete["rule_ids_fired"]]
    descriptions = {r["rule_id"]: r for r in rule_catalog()}
    rule_text = "; ".join(
        f"{rid} ({descriptions[rid]['name']}: {descriptions[rid]['description'].rstrip('.')})"
        for rid in only_missing_rules
    )
    if only_missing_rules:
        caption = (
            f"The rule that changes the outcome is {rule_text}. "
            f"record_complete has all seven fields and passes all five rules, so the router auto-accepts it. "
            f"record_missing_source has no supporting text for financial_covenant_leverage_max, "
            f"so {', '.join(only_missing_rules)} fires and the deterministic router sends it to a human reviewer."
        )
    else:
        caption = "Both records have the same rule outcome."
    return {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "public_mode": public_mode(),
        "dataset": WALKTHROUGH_DATASET,
        "question": WALKTHROUGH_QUESTION,
        "records": views,
        "outcome_caption": caption,
        "rule_catalog": rule_catalog(),
        "r6_summary": r6_summary(),
    }


# -----------------------------------------------------------------------
# Queue and reviews
# -----------------------------------------------------------------------


def get_queue() -> dict[str, Any]:
    records = walkthrough_golden_records()
    reviews = read_reviews()
    pending: list[dict[str, Any]] = []
    completed = 0
    for record in records:
        review = reviews.get(record["record_id"])
        if review and review.get("status") == "completed":
            completed += 1
            continue
        view = build_record_view(record)
        if view["route"] != "human_review":
            continue
        pending.append(
            {
                "record_id": view["record_id"],
                "title": view["title"],
                "route": view["route"],
                "rule_ids_fired": view["rule_ids_fired"],
                "evidence_gaps": view["evidence_gaps"],
                "gap_summary": " ".join(
                    f"{g['rule_id']}: {g['details']}" for g in view["evidence_gaps"]
                ),
            }
        )
    return {
        "synthetic": True,
        "banner": BANNER,
        "public_mode": public_mode(),
        "dataset": WALKTHROUGH_DATASET,
        "queue": pending,
        "pending_count": len(pending),
        "completed_count": completed,
        "total_records": len(records),
    }


def get_record_detail(record_id: str) -> dict[str, Any]:
    records = golden_by_id()
    if record_id not in records:
        raise KeyError(f"Unknown record: {record_id}")
    view = build_record_view(records[record_id])
    review = read_reviews().get(record_id)
    view["dataset"] = WALKTHROUGH_DATASET
    view["public_mode"] = public_mode()
    view["review"] = review
    view["awaiting_review"] = view["route"] == "human_review" and not (
        review and review.get("status") == "completed"
    )
    return view


def submit_review(record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if public_mode():
        raise PublicModeError(PUBLIC_MODE_REVIEW_MESSAGE)
    records = golden_by_id()
    if record_id not in records:
        raise KeyError(f"Unknown record: {record_id}")
    existing = read_reviews().get(record_id)
    if existing and existing.get("status") == "completed":
        raise ValueError(f"Record {record_id} already has a completed review")
    decision = review_decision_from_payload(payload)
    record = records[record_id]
    document = record_document(record)
    current = run_pipeline(
        record_id=record_id,
        title=record["title"],
        document=document,
        persist=False,
    )
    if current["route"] != "human_review":
        raise ReviewDecisionError(
            f"Record {record_id} is not awaiting human review (route: {current['route']})"
        )
    # Review form rule: every field flagged by a deterministic rule needs an
    # explicit decision. Non-flagged fields may be omitted and default to accept.
    field_rule_ids = current["validation"].get("field_rule_ids", {})
    flagged = {field for field, ids in field_rule_ids.items() if ids}
    missing_explicit = [field for field in FIELDS if field in flagged and field not in decision.field_decisions]
    if missing_explicit:
        raise ReviewDecisionError(
            "Explicit decisions are required for flagged field(s): " + ", ".join(missing_explicit)
        )
    timestamp = utc_now_iso()
    try:
        out = run_pipeline(
            record_id=record_id,
            title=record["title"],
            document=document,
            precomputed_extraction=current["extraction"],
            reviewer_decision=decision,
            persist=True,
            skip_routing_event=True,
            clock=timestamp,
        )
    except ReviewDecisionError:
        raise
    except ValueError as exc:
        raise ReviewDecisionError(str(exc)) from exc
    entry = out.get("audit_entry")
    if entry is None:
        raise ReviewDecisionError("Record was not awaiting human review")
    review = {
        "status": "completed",
        "record_id": record_id,
        "reviewer": decision.reviewer,
        "decided_at": timestamp,
        "rule_ids_fired": out.get("rule_ids_fired", []),
        "field_decisions": decision.model_dump()["field_decisions"],
        "reviewer_action": out.get("reviewer_action"),
        "before_values": out.get("before_values"),
        "after_values": out.get("final_values"),
        "changed_fields": out.get("changed_fields", {}),
        "audit_entry": entry,
    }
    save_review(record_id, review)
    # Live corrections deliberately go to the audit log only. They never feed
    # rule clustering or promotion; only the scripted synthetic reviewer on the
    # benchmark learning split does that.
    return {"review": review, "audit_entry": entry}


# -----------------------------------------------------------------------
# Audit
# -----------------------------------------------------------------------


def get_audit_log(limit: int | None = None) -> dict[str, Any]:
    entries = read_audit_log()
    audit_source = "runtime" if entries else "none"
    if not entries:
        seed = audit_seed_path()
        if seed.exists():
            entries = read_audit_log(seed)
            audit_source = "seeded_read_only" if entries else "none"
    total = len(entries)
    if limit is not None:
        entries = entries[-limit:]
    return {
        "synthetic": True,
        "banner": BANNER,
        "public_mode": public_mode(),
        "dataset": WALKTHROUGH_DATASET,
        "audit_source": audit_source,
        "total_count": total,
        "entries": list(reversed(entries)),
        "count": len(entries),
    }


# -----------------------------------------------------------------------
# Rules / learning report / eval
# -----------------------------------------------------------------------


def read_learn_report() -> dict[str, Any] | None:
    path = reports_dir() / "learn_latest.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def live_rule_drift(report: dict[str, Any] | None = None) -> dict[str, Any]:
    report = report if report is not None else read_learn_report()
    live = load_registry()
    if not report:
        return {"differs": False, "changes": [], "banner": None}
    reproducible = report.get("rules", {}).get("registry", {})
    live_by_id = {r.get("id"): r for r in live.get("rules", [])}
    changes: list[dict[str, Any]] = []
    for base in reproducible.get("rules", []):
        # Rejected candidates are disabled in the reproducible baseline, so a
        # missing rejected rule is not a live toggle difference.
        if base.get("status") != "promoted":
            continue
        live_rule = live_by_id.get(base.get("id"))
        base_enabled = bool(base.get("enabled"))
        if live_rule is None:
            changes.append(
                {
                    "rule_id": base.get("id"),
                    "baseline_enabled": base_enabled,
                    "live_enabled": None,
                    "reason": "not applied to live registry",
                }
            )
        elif bool(live_rule.get("enabled")) != base_enabled:
            changes.append(
                {
                    "rule_id": base.get("id"),
                    "baseline_enabled": base_enabled,
                    "live_enabled": bool(live_rule.get("enabled")),
                    "reason": "live toggle differs",
                }
            )
    if changes:
        parts = []
        for c in changes:
            live_text = "missing" if c["live_enabled"] is None else ("enabled" if c["live_enabled"] else "disabled")
            parts.append(
                f"{c['rule_id']} live={live_text} (reproducible baseline={'enabled' if c['baseline_enabled'] else 'disabled'})"
            )
        banner = (
            "Live rule toggles differ from the reproducible learning baseline: "
            + "; ".join(parts)
            + ". Run `make learn RESET=1` to restore the reproducible baseline."
        )
    else:
        banner = None
    return {"differs": bool(changes), "changes": changes, "banner": banner}


def get_rules_view() -> dict[str, Any]:
    report = read_learn_report()
    live = load_registry()
    reproducible = report.get("rules", {}).get("registry") if report else None
    base_rules = reproducible.get("rules", []) if reproducible else live.get("rules", [])
    live_by_id = {r.get("id"): r for r in live.get("rules", [])}
    rules: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in base_rules:
        item = deepcopy(base)
        rid = item.get("id")
        seen.add(rid)
        live_rule = live_by_id.get(rid)
        item["reproducible_baseline_enabled"] = bool(base.get("enabled"))
        item["live_present"] = live_rule is not None
        if live_rule is not None:
            item["enabled"] = bool(live_rule.get("enabled"))
            item["live_history"] = live_rule.get("history", [])
            item["disabled_at"] = live_rule.get("disabled_at")
            item["disabled_by"] = live_rule.get("disabled_by")
        else:
            item["enabled"] = False
            item["live_history"] = []
        rules.append(item)
    for live_rule in live.get("rules", []):
        if live_rule.get("id") not in seen:
            item = deepcopy(live_rule)
            item["reproducible_baseline_enabled"] = bool(live_rule.get("enabled"))
            item["live_present"] = True
            rules.append(item)

    active = evaluate_active()
    cycles = (reproducible or live).get("cycles", [])
    clusters = cluster_corrections(load_corrections(), rule_cluster_threshold())
    checksum = (benchmark_dir() / "CHECKSUM").read_text(encoding="utf-8").strip() if (benchmark_dir() / "CHECKSUM").exists() else None
    return {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "public_mode": public_mode(),
        "dataset": BENCHMARK_DATASET,
        "dataset_label": BENCHMARK_DATASET["label"],
        "benchmark_checksum": checksum,
        "cluster_threshold": rule_cluster_threshold(),
        "min_rule_precision": rule_min_precision(),
        "min_rule_support": rule_min_support(),
        "r6_min_heldout_flags": r6_min_heldout_flags(),
        "r6_min_routing_precision": r6_min_routing_precision(),
        "r6_fp_budget": r6_fp_budget(),
        "live_registry_version": live.get("registry_version", 0),
        "live_ruleset_label": live.get("ruleset_label", "rules-v0"),
        "rules": rules,
        "cycles": cycles,
        "live_determinism": active["determinism"],
        "live_drift": live_rule_drift(report),
        "clusters": [
            {
                "field": c["field"],
                "pattern": c["pattern"],
                "count": c["count"],
                "eligible": c["eligible"],
                "threshold": c["threshold"],
            }
            for c in clusters
        ],
        "learn_report_generated_at": report.get("generated_at") if report else None,
    }


def toggle_rule(rule_id: str, enabled: bool) -> dict[str, Any]:
    if public_mode():
        raise PublicModeError(PUBLIC_MODE_TOGGLE_MESSAGE)
    registry = set_rule_enabled(
        rule_id,
        bool(enabled),
        actor="rules-ui",
        reason="toggle from Rules page",
    )
    return get_rules_view() | {"registry_version": registry.get("registry_version")}


# -----------------------------------------------------------------------
# Evaluation + precision/recall curve
# -----------------------------------------------------------------------


def _pr_curve(
    extractor: Any,
    rules: list[dict[str, Any]],
    records: list[dict[str, Any]],
    current_threshold: float,
    extra_thresholds: list[float] | None = None,
) -> dict[str, Any]:
    """Sweep R4 by re-evaluating precomputed extractions (not whole graph runs).

    Only the R4 threshold changes: a record is routed when a non-R4 rule fired
    or when any extracted field's confidence is below the threshold. This is
    the same condition validate_extraction applies, without re-running the
    extractor for every threshold.
    """
    expected: list[bool] = []
    non_r4_fired: list[bool] = []
    confidences: list[list[float]] = []
    values: set[float] = {0.0, float(current_threshold), 1.0}
    for value in extra_thresholds or []:
        values.add(float(value))
    for record in records:
        out = run_pipeline(
            record_id=record["record_id"],
            title=record["title"],
            document=record_document(record),
            extractor=extractor,
            rules=rules,
            persist=False,
            threshold=0.0,
        )
        extraction = ExtractionResult.model_validate(out["extraction"])
        expected.append(bool(record["needs_review"]))
        non_r4_fired.append(any(r != "R4" for r in out["rule_ids_fired"]))
        confs = [
            float(fd.confidence)
            for fd in extraction.fields.values()
            if fd.value is not None
        ]
        confidences.append(confs)
        for c in confs:
            values.add(round(c, 4))
    thresholds = sorted(values)
    points = []
    for threshold in thresholds:
        predicted = [
            non_r4 or any(c < threshold - 1e-12 for c in confs)
            for non_r4, confs in zip(non_r4_fired, confidences)
        ]
        routing = routing_metrics(expected, predicted, bootstrap=False)
        points.append(
            {
                "threshold": threshold,
                "precision": routing["precision"],
                "precision_ci": routing.get("precision_ci"),
                "recall": routing["recall"],
                "recall_ci": routing.get("recall_ci"),
                "f1": routing["f1"],
                "f2": routing["f2"],
                "accuracy": routing["accuracy"],
                "accuracy_ci": routing.get("accuracy_ci"),
                "review_rate": routing.get("review_rate"),
                "review_rate_ci": routing.get("review_rate_ci"),
                "tp": routing["tp"],
                "fp": routing["fp"],
                "fn": routing["fn"],
                "tn": routing["tn"],
                "predicted_positive": routing["tp"] + routing["fp"],
            }
        )
    floor = next((p["recall"] for p in points if p["threshold"] == 0.0), None)
    return {
        "points": points,
        "current_threshold": float(current_threshold),
        "non_r4_recall_floor": floor,
        "efficient_frontier": efficient_frontier(points),
        "caption": (
            "Sweep changes only the R4 confidence threshold; R1, R2, R3, R5 and any active R6 stay fixed. "
            "The curve is step-like because routing is a deterministic rule set: even at an R4 threshold "
            "of 0.0, recall cannot fall below the floor set by the non-R4 rules "
            f"({floor if floor is not None else 'undefined'}). The cliff between 0.90 and 0.91 is an "
            "artifact of the mock extractor's discrete confidence values."
        ),
    }


def get_eval_view() -> dict[str, Any]:
    records = load_golden("heldout")
    learning_records = load_golden("learning")
    report = read_learn_report()
    before = evaluate_baseline(records)
    after = evaluate_active(records)

    from app.extractors.mock import MockExtractor

    base_extractor = MockExtractor.baseline()
    active_extractor = MockExtractor.active()
    live_registry = load_registry()
    active_rules = enabled_rules(live_registry)
    baseline_threshold = configured_confidence_threshold()
    selected_threshold = float(
        live_registry.get("selected_r4_threshold", baseline_threshold)
    )
    baseline_curve = _pr_curve(base_extractor, [], records, baseline_threshold)
    active_curve = _pr_curve(active_extractor, active_rules, records, selected_threshold)
    # Learning-split sweep: the only split used to select the R4 threshold.
    # Include the baseline threshold so both the default (0.80) and the
    # selected value (0.90) are visible in the learning frontier.
    learning_curve = _pr_curve(
        active_extractor,
        active_rules,
        learning_records,
        selected_threshold,
        extra_thresholds=[baseline_threshold],
    )

    r6_live = any(r.get("id") == "R6" for r in active_rules)
    r6_effect: dict[str, Any] = {"enabled_live": r6_live}
    if r6_live:
        rules_without_r6 = [r for r in active_rules if r.get("id") != "R6"]
        without_r6 = evaluate_system(
            active_extractor,
            rules_without_r6,
            records,
            threshold=selected_threshold,
            include_intervals=False,
        )
        detections = {
            rec["record_id"]: detect_footnote_values(record_document(rec)) for rec in records
        }
        flagged = [rid for rid, det in detections.items() if det]
        correct_flags = [
            rid for rid in flagged if next(r for r in records if r["record_id"] == rid)["needs_review"]
        ]
        newly_clean = [
            rid
            for rid in flagged
            if after["records"][rid]["route"] == "human_review"
            and without_r6["records"][rid]["route"] == "auto_accept"
            and not after["records"][rid]["needs_review"]
        ]
        r6_effect.update(
            {
                "heldout_flags": len(flagged),
                "correct_flags": len(correct_flags),
                "false_positive_flags": len(flagged) - len(correct_flags),
                "cost_per_true_catch": (
                    len(flagged) / len(correct_flags) if correct_flags else None
                ),
                "routing_recall_without_r6": without_r6["routing"]["recall"],
                "routing_recall_with_r6": after["routing"]["recall"],
                "routing_precision_without_r6": without_r6["routing"]["precision"],
                "routing_precision_with_r6": after["routing"]["precision"],
                "newly_routed_clean": len(newly_clean),
                "newly_routed_clean_ids": newly_clean,
            }
        )
    return {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "public_mode": public_mode(),
        "synthetic_note": SYNTHETIC_NOTE,
        "split_note": SPLIT_NOTE,
        "dataset": BENCHMARK_DATASET,
        "dataset_label": BENCHMARK_DATASET["label"],
        "evaluation_split": {
            "name": "held-out",
            "count": len(records),
            "field_slots": len(records) * len(FIELDS),
        },
        "learning_split": {
            "name": "learning",
            "count": len(learning_records),
            "field_slots": len(learning_records) * len(FIELDS),
        },
        "threshold": selected_threshold,
        "baseline_threshold": baseline_threshold,
        "threshold_selection": report.get("threshold_selection") if report else None,
        "threshold_source": (
            "runtime registry selected_r4_threshold (chosen on the benchmark learning split)"
        ),
        "interval_note": (
            "Wilson 95% intervals (with Clopper-Pearson exact fallback) are used for every proportion: routing "
            "precision/recall/accuracy, review rate, silent-error rates, per-field precision/recall, rule "
            "precision/coverage, format-drift coverage, determinism share and rule-resolved accuracy. Seeded "
            "record-level bootstrap 95% intervals (1,000 resamples, seed 20260214) are reserved for F1, F2 and "
            "macro averages; they are point-inclusive and fall back to the exact Clopper-Pearson component "
            "interval when degenerate."
        ),
        "prevalence_view": {
            "min": 0.01,
            "max": 0.50,
            "step": 0.0001,
            "observed_prevalence": (
                (after["routing"]["tp"] + after["routing"]["fn"]) / after["routing"]["total"]
                if after["routing"]["total"]
                else None
            ),
            "note": "Illustrative only: recomputes routing precision, review rate and silent-error rate from held-out sensitivity and false-positive rate at an assumed prevalence.",
        },
        "before": before,
        "after": after,
        "r6_effect": r6_effect,
        "pr_curves": {
            "baseline": baseline_curve,
            "after": active_curve,
            "learning": learning_curve,
            "current_threshold": selected_threshold,
            "caption": active_curve["caption"],
        },
        "learn_report": (
            {k: v for k, v in report.items() if k != "run_dir"} if report else None
        ),
        "live_drift": live_rule_drift(report),
    }


# -----------------------------------------------------------------------
# Public-mode housekeeping: nightly reset
# -----------------------------------------------------------------------


def last_nightly_reset() -> dict[str, Any] | None:
    path = nightly_reset_marker_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def run_nightly_reset(authorization: str | None) -> dict[str, Any]:
    """Clear ephemeral runtime state. Requires ``Authorization: Bearer $CRON_SECRET``."""
    secret = cron_secret()
    if not secret:
        raise RuntimeError("Nightly reset is not configured: CRON_SECRET is required.")
    expected = f"Bearer {secret}"
    if not authorization or not hmac.compare_digest(authorization, expected):
        raise PermissionError("Unauthorized")
    timestamp = utc_now_iso()
    cleared: list[str] = []
    audit = audit_log_path()
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.write_text("", encoding="utf-8")
    cleared.append(str(audit))
    reviews = reviews_path()
    reviews.parent.mkdir(parents=True, exist_ok=True)
    reviews.write_text("{}\n", encoding="utf-8")
    cleared.append(str(reviews))
    marker = {
        "reset_at": timestamp,
        "public_mode": public_mode(),
        "schedule": nightly_reset_schedule(),
        "cleared": cleared,
    }
    marker_path = nightly_reset_marker_path()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_path.write_text(json.dumps(marker, indent=2) + "\n", encoding="utf-8")
    return marker
