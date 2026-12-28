"""Learning-loop logic: soft extractor improvements and rule promotion.

Everything that creates a correction, cluster or candidate reads the learning
split only. Every promotion gate and every reported evaluation number is
computed on the held-out split.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from app.config import (
    confidence_threshold,
    corrections_path,
    golden_path,
    proposals_path,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.core import FIELDS, NormalizationError, normalize_field
from app.metrics import format_metric, safe_div
from app.models import ExtractionResult
from app.pipeline import run_pipeline


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_golden_data() -> dict[str, Any]:
    return _json(golden_path())


def load_corrections() -> list[dict[str, Any]]:
    data = _json(corrections_path())
    return list(data.get("corrections", []))


def load_soft_proposals() -> list[dict[str, Any]]:
    if not proposals_path().exists():
        return []
    return list(_json(proposals_path()).get("candidates", []))


# ---------------------------------------------------------------------------
# Soft extractor improvements (phrase mappings for mock; few-shot for LLM)
# ---------------------------------------------------------------------------


def apply_soft_proposals(
    base_config: dict[str, Any], proposals: list[dict[str, Any]]
) -> dict[str, Any]:
    """Return a copy of a mock extractor config with phrase mappings added."""
    config = deepcopy(base_config)
    mappings = config.setdefault("phrase_mappings", [])
    existing = {(m.get("field"), str(m.get("phrase", "")).lower()) for m in mappings}
    applied: list[str] = []
    for proposal in proposals:
        change = proposal.get("mock_change") or {}
        if change.get("type") != "phrase_mapping":
            continue
        field = change.get("field")
        phrase = change.get("phrase")
        if not field or not phrase:
            continue
        key = (field, str(phrase).lower())
        if key in existing:
            continue
        existing.add(key)
        mappings.append({"field": field, "phrase": phrase, "source": proposal.get("proposal_id")})
        applied.append(str(proposal.get("proposal_id")))
    if applied:
        base_version = str(config.get("version", "mock-v1"))
        config["version"] = f"{base_version}+soft({','.join(applied)})"
        config.setdefault("soft_proposals_applied", [])
        config["soft_proposals_applied"] = list(config.get("soft_proposals_applied", [])) + applied
    return config


def apply_llm_few_shots(
    base_prompt: str, accepted_proposals: list[dict[str, Any]]
) -> str:
    """Add accepted few-shot examples to a versioned prompt file."""
    if not accepted_proposals:
        return base_prompt
    chunks = [base_prompt.rstrip(), "", "## Approved few-shot examples (versioned learning-loop additions)"]
    for proposal in accepted_proposals:
        example = proposal.get("llm_few_shot")
        if not example:
            continue
        chunks.append("")
        chunks.append(f"### {proposal.get('proposal_id')}: {proposal.get('title', '')}")
        chunks.append(str(example).strip())
    chunks.append("")
    return "\n".join(chunks)


# ---------------------------------------------------------------------------
# Regression detection and gates
# ---------------------------------------------------------------------------


def find_regressions(base_summary: dict[str, Any], cand_summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Records fully correct before and not fully correct after."""
    regressions: list[dict[str, Any]] = []
    for record_id, before in base_summary.get("records", {}).items():
        if not before.get("record_correct"):
            continue
        after = cand_summary.get("records", {}).get(record_id)
        if after is None or after.get("record_correct"):
            continue
        field_changes: dict[str, Any] = {}
        for field in FIELDS:
            before_value = before["predicted_values"].get(field)
            after_value = after["predicted_values"].get(field)
            gold = before["gold_values"].get(field)
            if before_value == gold and after_value != gold:
                field_changes[field] = {
                    "gold": gold,
                    "before": before_value,
                    "after": after_value,
                }
        route_change = None
        if before.get("route") != after.get("route"):
            route_change = {"before": before.get("route"), "after": after.get("route")}
        detail_parts = [
            f"{field}: {change['before']!r} -> {change['after']!r} (gold {change['gold']!r})"
            for field, change in field_changes.items()
        ]
        if route_change:
            detail_parts.append(
                f"route: {route_change['before']} -> {route_change['after']}"
            )
        regressions.append(
            {
                "record_id": record_id,
                "title": before.get("title"),
                "fields": list(field_changes.keys()),
                "field_changes": field_changes,
                "route_change": route_change,
                "summary": "; ".join(detail_parts) if detail_parts else "record no longer fully correct",
            }
        )
    return regressions


def _not_dropped(before: float | None, after: float | None) -> bool:
    if before is None:
        return True
    return after is not None and after >= before - 1e-12


def _delta(before: float | None, after: float | None) -> float | None:
    if before is None or after is None:
        return None
    return after - before


def evaluate_soft_candidate(
    proposal: dict[str, Any],
    base_summary: dict[str, Any],
    cand_summary: dict[str, Any],
) -> dict[str, Any]:
    """Accept only if micro-F1 and routing recall do not drop and nothing regresses."""
    base_f1 = base_summary["field_metrics"]["micro"]["f1"]
    cand_f1 = cand_summary["field_metrics"]["micro"]["f1"]
    base_recall = base_summary["routing"]["recall"]
    cand_recall = cand_summary["routing"]["recall"]
    regressions = find_regressions(base_summary, cand_summary)

    checks = [
        {
            "name": "micro_f1_not_dropped",
            "label": "Micro-F1 does not drop",
            "passed": _not_dropped(base_f1, cand_f1),
            "before": base_f1,
            "after": cand_f1,
            "detail": f"micro-F1 {format_metric(base_f1)} -> {format_metric(cand_f1)}",
        },
        {
            "name": "routing_recall_not_dropped",
            "label": "Routing recall does not drop",
            "passed": _not_dropped(base_recall, cand_recall),
            "before": base_recall,
            "after": cand_recall,
            "detail": f"routing recall {format_metric(base_recall)} -> {format_metric(cand_recall)}",
        },
        {
            "name": "no_previously_correct_record_regresses",
            "label": "No previously correct record regresses",
            "passed": not regressions,
            "regressions": [r["record_id"] for r in regressions],
            "detail": (
                "no previously correct record regresses"
                if not regressions
                else "would regress previously-correct record(s): "
                + "; ".join(
                    f"{r['record_id']} ({r['summary']})" for r in regressions
                )
            ),
        },
    ]
    blocking = [c["name"] for c in checks if not c["passed"]]
    accepted = not blocking
    if accepted:
        reason = (
            "ACCEPTED: micro-F1 did not drop, routing recall did not drop, "
            "and no previously-correct record regressed."
        )
    else:
        reason = "REJECTED: blocked by " + ", ".join(blocking) + ". " + " | ".join(
            c["detail"] for c in checks if not c["passed"]
        )
    return {
        "proposal_id": proposal.get("proposal_id"),
        "title": proposal.get("title"),
        "accepted": accepted,
        "decision": "accepted" if accepted else "rejected",
        "blocking_checks": blocking,
        "checks": checks,
        "regressions": regressions,
        "reason": reason,
        "before": {
            "micro_f1": base_f1,
            "routing_recall": base_recall,
            "micro_precision": base_summary["field_metrics"]["micro"]["precision"],
            "micro_recall": base_summary["field_metrics"]["micro"]["recall"],
            "determinism_share": base_summary["determinism"]["share"],
        },
        "after": {
            "micro_f1": cand_f1,
            "routing_recall": cand_recall,
            "micro_precision": cand_summary["field_metrics"]["micro"]["precision"],
            "micro_recall": cand_summary["field_metrics"]["micro"]["recall"],
            "determinism_share": cand_summary["determinism"]["share"],
        },
        "deltas": {
            "micro_f1": _delta(base_f1, cand_f1),
            "routing_recall": _delta(base_recall, cand_recall),
        },
    }


# ---------------------------------------------------------------------------
# Correction clustering and candidate generation
# ---------------------------------------------------------------------------


def _norm_pattern(pattern: Any) -> str:
    return " ".join(str(pattern or "").split())


def cluster_corrections(
    corrections: list[dict[str, Any]],
    min_count: int | None = None,
) -> list[dict[str, Any]]:
    """Group corrections by (field, normalized pattern), preserving first-seen order."""
    threshold = rule_cluster_threshold() if min_count is None else int(min_count)
    clusters: dict[tuple[str, str], dict[str, Any]] = {}
    for index, correction in enumerate(corrections):
        field = str(correction.get("field") or "")
        pattern = _norm_pattern(correction.get("pattern"))
        if not field or not pattern:
            continue
        key = (field, pattern.casefold())
        if key not in clusters:
            clusters[key] = {
                "field": field,
                "pattern": pattern,
                "count": 0,
                "examples": [],
                "first_index": index,
                "threshold": threshold,
            }
        clusters[key]["count"] += 1
        clusters[key]["examples"].append(correction)
    result = list(clusters.values())
    for cluster in result:
        cluster["eligible"] = cluster["count"] >= threshold
    return result


_FIELD_REGEX_TEMPLATES: dict[str, str] = {
    "facility_amount": (
        r"\s+(?P<value>(?:US\$|USD|EUR|€|GBP|£|\$)\s*"
        r"\d{1,3}(?:,\d{3})*(?:\.\d+)?)"
    ),
    "governing_law": (
        r"\s+(?:the State of\s+)?(?P<value>[A-Z][A-Za-z ]+?)(?=\.|,|;|\n|$)"
    ),
    "interest_rate_margin": r"\s*(?::|\|)\s*(?P<value>\d+(?:\.\d+)?\s*%)",
    "financial_covenant_leverage_max": (
        r"(?:\s*(?::|\|)\s*|\s+(?:is|of)\s+|\s+)"
        r"(?P<value>\d+(?:\.\d+)?\s*(?:x|:1\.00|to 1\.00))"
    ),
    "currency": r"\s*(?::|\|)\s*(?P<value>[A-Za-z$€£.]+)",
}

_FIELD_DESCRIPTIONS: dict[str, str] = {
    "facility_amount": 'Read facility_amount from the currency amount after "{phrase}".',
    "governing_law": 'Read governing_law from the prose phrase "{phrase}".',
    "interest_rate_margin": 'Read interest_rate_margin from the percentage after "{phrase}".',
    "financial_covenant_leverage_max": 'Read financial_covenant_leverage_max from the ratio after "{phrase}".',
    "currency": 'Read currency from the token after "{phrase}".',
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")[:40]


def generate_candidate_rule(cluster: dict[str, Any], rule_id: str) -> dict[str, Any]:
    """Turn an eligible correction cluster into a deterministic rule candidate.

    Default generation is a regex. If the cluster carries candidate_kind
    "lookup" or "normalization", the matching deterministic form is generated.
    """
    field = cluster["field"]
    phrase = _norm_pattern(cluster["pattern"])
    examples = cluster.get("examples", [])
    kind = str(cluster.get("candidate_kind") or cluster.get("kind") or "regex").lower()
    correction_ids = [e.get("correction_id") for e in examples]
    origin = {
        "field": field,
        "pattern": phrase,
        "cluster_count": cluster.get("count", len(examples)),
        "threshold": cluster.get("threshold"),
        "correction_ids": correction_ids,
    }
    base: dict[str, Any] = {
        "id": rule_id,
        "version": 1,
        "kind": kind,
        "field": field,
        "proposal_id": f"rule_{field}_{_slug(phrase)}",
        "origin": origin,
        "status": "candidate",
        "enabled": False,
        "rollback_command": f"make rule-rollback RULE={rule_id}",
    }
    if kind == "lookup":
        lookup = {
            str(e.get("before")): str(e.get("after"))
            for e in examples
            if e.get("before") is not None and e.get("after") is not None
        }
        if not lookup:
            raise ValueError("lookup rule generation needs non-null before/after examples")
        base["lookup"] = lookup
        base["description"] = f"Lookup table for {field} corrections on pattern \"{phrase}\"."
        return base
    if kind == "normalization":
        regex = cluster.get("regex")
        replacement = cluster.get("replacement")
        if not regex or replacement is None:
            raise ValueError("normalization rule generation needs regex and replacement")
        base["regex"] = regex
        base["replacement"] = replacement
        base["description"] = f"Normalization for {field} using /{regex}/ -> \"{replacement}\"."
        return base

    template = _FIELD_REGEX_TEMPLATES.get(field)
    if template is None:
        template = r"\s*(?::|\|)?\s*(?P<value>[^\n|]+?)\s*(?:\||$)"
    base["pattern"] = re.escape(phrase) + template
    base["description"] = _FIELD_DESCRIPTIONS.get(field, 'Read {field} after "{phrase}".').format(
        phrase=phrase, field=field
    )
    return base


def _normalize_prediction(field: str, raw: str | None) -> str | None:
    if raw is None:
        return None
    try:
        normalized = normalize_field(field, raw)
    except NormalizationError:
        return raw
    return normalized if normalized is not None else raw


def evaluate_rule(
    rule: dict[str, Any],
    records: list[dict[str, Any]],
    extractor: Any,
    base_rules: list[dict[str, Any]] | None = None,
    *,
    threshold: float | None = None,
) -> dict[str, Any]:
    """Evaluate one rule on records (held-out for gates; learning for evidence).

    Precision = correct fires / all fires.
    Coverage = correct fires / all gold-positive values for the target field.
    """
    base_rules = base_rules or []
    threshold = confidence_threshold() if threshold is None else threshold
    field = rule["field"]
    evidence: list[dict[str, Any]] = []
    fires = correct = 0
    gold_positives = 0
    for record in records:
        gold = record["expected_fields"].get(field)
        if gold is not None:
            gold_positives += 1
        document = (Path(__file__).resolve().parents[2] / record["document"]).read_text(
            encoding="utf-8"
        )
        out = run_pipeline(
            record_id=record["record_id"],
            title=record["title"],
            document=document,
            extractor=extractor,
            rules=base_rules + [rule],
            persist=False,
            threshold=threshold,
        )
        if rule["id"] not in out["extraction"].get("rules_applied", []):
            continue
        extraction = ExtractionResult.model_validate(out["extraction"])
        raw = extraction.fields[field].value
        pred = _normalize_prediction(field, raw)
        is_correct = pred is not None and gold is not None and pred == gold
        fires += 1
        if is_correct:
            correct += 1
        evidence.append(
            {
                "record_id": record["record_id"],
                "split": record.get("split"),
                "raw": raw,
                "normalized": pred,
                "gold": gold,
                "correct": is_correct,
            }
        )
    precision = safe_div(correct, fires)
    coverage = safe_div(correct, gold_positives)
    return {
        "rule_id": rule["id"],
        "field": field,
        "fires": fires,
        "correct": correct,
        "wrong": fires - correct,
        "gold_positives": gold_positives,
        "precision": precision,
        "coverage": coverage,
        "evidence": evidence,
    }


def evaluate_rule_promotion(
    rule: dict[str, Any],
    base_summary: dict[str, Any],
    cand_summary: dict[str, Any],
    rule_eval: dict[str, Any],
    *,
    min_precision: float | None = None,
    min_support: int | None = None,
    learning_eval: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Gate a rule candidate on the held-out set."""
    min_precision = rule_min_precision() if min_precision is None else float(min_precision)
    min_support = rule_min_support() if min_support is None else int(min_support)

    rule_precision = rule_eval.get("precision")
    fires = int(rule_eval.get("fires", 0))
    base_recall = base_summary["routing"]["recall"]
    cand_recall = cand_summary["routing"]["recall"]
    base_f1 = base_summary["field_metrics"]["micro"]["f1"]
    cand_f1 = cand_summary["field_metrics"]["micro"]["f1"]
    regressions = find_regressions(base_summary, cand_summary)

    precision_ok = rule_precision is not None and rule_precision >= min_precision - 1e-12
    support_ok = fires >= min_support
    recall_ok = _not_dropped(base_recall, cand_recall)
    regression_ok = not regressions

    checks = [
        {
            "name": "rule_precision",
            "label": f"Rule precision >= {min_precision:.2f}",
            "passed": precision_ok,
            "value": rule_precision,
            "required": min_precision,
            "detail": (
                f"rule precision {format_metric(rule_precision)} "
                f"(required >= {min_precision:.2f}); fires={fires}, correct={rule_eval.get('correct', 0)}"
            ),
        },
        {
            "name": "min_support",
            "label": f"At least {min_support} held-out fires",
            "passed": support_ok,
            "value": fires,
            "required": min_support,
            "detail": f"fires={fires} (required >= {min_support})",
        },
        {
            "name": "routing_recall_not_dropped",
            "label": "Routing recall does not drop",
            "passed": recall_ok,
            "before": base_recall,
            "after": cand_recall,
            "detail": (
                f"routing recall {format_metric(base_recall)} -> {format_metric(cand_recall)}"
            ),
        },
        {
            "name": "no_previously_correct_record_regresses",
            "label": "No previously correct record regresses",
            "passed": regression_ok,
            "regressions": [r["record_id"] for r in regressions],
            "detail": (
                "no previously correct record regresses"
                if regression_ok
                else "would regress previously-correct record(s): "
                + "; ".join(f"{r['record_id']} ({r['summary']})" for r in regressions)
            ),
        },
    ]
    blocking = [c["name"] for c in checks if not c["passed"]]
    promoted = not blocking
    if promoted:
        reason = (
            f"PROMOTED: rule precision {format_metric(rule_precision)} with {fires} fires "
            f">= {min_support}; routing recall did not drop; no previously-correct record regressed."
        )
    else:
        reason = (
            f"REJECTED: blocked by {', '.join(blocking)}. "
            + " | ".join(c["detail"] for c in checks if not c["passed"])
        )
    return {
        "rule_id": rule["id"],
        "field": rule["field"],
        "proposal_id": rule.get("proposal_id"),
        "description": rule.get("description"),
        "kind": rule.get("kind"),
        "promoted": promoted,
        "decision": "promoted" if promoted else "rejected",
        "blocking_checks": blocking,
        "checks": checks,
        "reason": reason,
        "regressions": regressions,
        "rule_metrics": rule_eval,
        "learning_evidence": learning_eval,
        "before": {
            "micro_f1": base_f1,
            "routing_recall": base_recall,
            "determinism_share": base_summary["determinism"]["share"],
            "rule_resolved_accuracy": base_summary["determinism"]["rule_resolved_accuracy"],
        },
        "after": {
            "micro_f1": cand_f1,
            "routing_recall": cand_recall,
            "determinism_share": cand_summary["determinism"]["share"],
            "rule_resolved_accuracy": cand_summary["determinism"]["rule_resolved_accuracy"],
        },
    }
