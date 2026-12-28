"""Application services used by the FastAPI layer and scripts."""
from __future__ import annotations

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
    confidence_threshold,
    corrections_path,
    corrections_runtime_path,
    data_dir,
    reports_dir,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.core import FIELD_LABELS, FIELDS, NormalizationError, format_field_value, normalize_field
from app.eval_runner import evaluate_active, evaluate_baseline, evaluate_system, load_golden
from app.models import ExtractionResult, ReviewDecisionError, ValidationResult
from app.pipeline import review_decision_from_payload, run_pipeline
from app.rule_learning import cluster_corrections, load_corrections
from app.rules import RULES
from app.rules_engine import enabled_rules, load_registry, set_rule_enabled

WALKTHROUGH_QUESTION = "What happens when a financial review is missing a source?"
NAMED_RECORDS = ["record_complete", "record_missing_source"]
SPLIT_NOTE = (
    "Corrections and candidate rules come only from the learning split. "
    "Every promotion gate and every reported evaluation number uses the held-out split."
)


def golden_by_id() -> dict[str, dict[str, Any]]:
    return {r["record_id"]: r for r in load_golden()}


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
        f"{rid} ({descriptions[rid]['name']}: {descriptions[rid]['description']})"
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
        "question": WALKTHROUGH_QUESTION,
        "records": views,
        "outcome_caption": caption,
        "rule_catalog": rule_catalog(),
    }


# -----------------------------------------------------------------------
# Queue and reviews
# -----------------------------------------------------------------------


def get_queue() -> dict[str, Any]:
    records = load_golden()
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
    view["review"] = review
    view["awaiting_review"] = view["route"] == "human_review" and not (
        review and review.get("status") == "completed"
    )
    return view


def _append_runtime_corrections(record_id: str, decision, before: dict, after: dict, timestamp: str) -> None:
    entries = []
    for field, fd in decision.field_decisions.items():
        if fd.action == "accept":
            continue
        if before.get(field) == after.get(field):
            continue
        entries.append(
            {
                "correction_id": f"RT-{timestamp}-{field}",
                "record_id": record_id,
                "field": field,
                "pattern": fd.pattern or "",
                "before": before.get(field),
                "after": after.get(field),
                "reviewer": decision.reviewer,
                "created_at": timestamp,
                "synthetic": True,
            }
        )
    if not entries:
        return
    path = corrections_runtime_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(existing, list):
            existing = []
    except (FileNotFoundError, json.JSONDecodeError):
        existing = []
    existing.extend(entries)
    path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def submit_review(record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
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
    _append_runtime_corrections(
        record_id,
        decision,
        review["before_values"] or {},
        review["after_values"] or {},
        timestamp,
    )
    return {"review": review, "audit_entry": entry}


# -----------------------------------------------------------------------
# Audit
# -----------------------------------------------------------------------


def get_audit_log(limit: int | None = None) -> dict[str, Any]:
    entries = read_audit_log()
    if limit is not None:
        entries = entries[-limit:]
    return {
        "synthetic": True,
        "banner": BANNER,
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
    return {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "cluster_threshold": rule_cluster_threshold(),
        "min_rule_precision": rule_min_precision(),
        "min_rule_support": rule_min_support(),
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


def _sweep_thresholds(extractor: Any, rules: list[dict[str, Any]], records: list[dict[str, Any]]) -> list[float]:
    values: set[float] = {0.0, confidence_threshold(), 1.0}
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
        for field in FIELDS:
            fd = extraction.fields[field]
            if fd.value is not None:
                values.add(round(float(fd.confidence), 4))
    return sorted(values)


def _pr_curve(extractor: Any, rules: list[dict[str, Any]], records: list[dict[str, Any]]) -> dict[str, Any]:
    thresholds = _sweep_thresholds(extractor, rules, records)
    points = []
    for threshold in thresholds:
        summary = evaluate_system(
            extractor, rules, records, split_label="held-out", threshold=threshold
        )
        routing = summary["routing"]
        points.append(
            {
                "threshold": threshold,
                "precision": routing["precision"],
                "recall": routing["recall"],
                "f1": routing["f1"],
                "f2": routing["f2"],
                "accuracy": routing["accuracy"],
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
        "current_threshold": confidence_threshold(),
        "non_r4_recall_floor": floor,
        "caption": (
            "Sweep changes only the R4 confidence threshold; R1, R2, R3 and R5 stay fixed. "
            "The curve is step-like because routing is a deterministic rule set: even at an R4 threshold "
            "of 0.0, recall cannot fall below the floor set by the non-R4 rules "
            f"({floor if floor is not None else 'undefined'})."
        ),
    }


def get_eval_view() -> dict[str, Any]:
    records = load_golden("heldout")
    report = read_learn_report()
    before = evaluate_baseline(records)
    after = evaluate_active(records)

    from app.extractors.mock import MockExtractor

    base_extractor = MockExtractor.baseline()
    active_extractor = MockExtractor.active()
    active_rules = enabled_rules(load_registry())
    baseline_curve = _pr_curve(base_extractor, [], records)
    active_curve = _pr_curve(active_extractor, active_rules, records)
    return {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "synthetic_note": SYNTHETIC_NOTE,
        "split_note": SPLIT_NOTE,
        "evaluation_split": {
            "name": "held-out",
            "count": len(records),
            "field_slots": len(records) * len(FIELDS),
        },
        "threshold": confidence_threshold(),
        "before": before,
        "after": after,
        "pr_curves": {
            "baseline": baseline_curve,
            "after": active_curve,
            "current_threshold": confidence_threshold(),
            "caption": active_curve["caption"],
        },
        "learn_report": report,
        "live_drift": live_rule_drift(report),
    }
