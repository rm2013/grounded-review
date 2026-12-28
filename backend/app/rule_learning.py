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
    DEFAULT_R4_THRESHOLD_CRITERION,
    benchmark_golden_path,
    confidence_threshold,
    configured_confidence_threshold,
    corrections_path,
    proposals_path,
    r4_threshold_criterion,
    r6_fp_budget,
    r6_min_heldout_flags,
    r6_min_routing_precision,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.core import FIELDS, NormalizationError, normalize_field
from app.metrics import efficient_frontier, format_metric, routing_metrics, safe_div
from app.models import ExtractionResult
from app.pipeline import run_pipeline
from app.rules import FOOTNOTE_MODIFIER_CUES, RULE_BY_ID, detect_footnote_values


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_golden_data() -> dict[str, Any]:
    return _json(benchmark_golden_path())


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
            "micro_f1_ci": base_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": base_recall,
            "routing_recall_ci": base_summary["routing"].get("recall_ci"),
            "micro_precision": base_summary["field_metrics"]["micro"]["precision"],
            "micro_recall": base_summary["field_metrics"]["micro"]["recall"],
            "resolved_by_rule": base_summary["determinism"]["resolved_by_rule"],
            "determinism_share": base_summary["determinism"]["share"],
        },
        "after": {
            "micro_f1": cand_f1,
            "micro_f1_ci": cand_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": cand_recall,
            "routing_recall_ci": cand_summary["routing"].get("recall_ci"),
            "micro_precision": cand_summary["field_metrics"]["micro"]["precision"],
            "micro_recall": cand_summary["field_metrics"]["micro"]["recall"],
            "resolved_by_rule": cand_summary["determinism"]["resolved_by_rule"],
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
    "maturity_date": (
        r"\s*(?::|\|)\s*(?P<value>\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},\s+\d{4}|"
        r"\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})"
    ),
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
    "maturity_date": 'Read maturity_date from the date after "{phrase}".',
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
    # Skip negated mentions such as "has not made available..." or "are not governed by...".
    base["pattern"] = r"(?<!not )(?<!no longer )" + re.escape(phrase) + template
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
    from app.metrics import wilson_interval

    return {
        "rule_id": rule["id"],
        "field": field,
        "fires": fires,
        "correct": correct,
        "wrong": fires - correct,
        "gold_positives": gold_positives,
        "precision": precision,
        "precision_ci": wilson_interval(correct, fires),
        "coverage": coverage,
        "coverage_ci": wilson_interval(correct, gold_positives),
        "evidence": evidence,
    }


R4_THRESHOLD_CRITERIA: dict[str, dict[str, Any]] = {
    "max_f2": {
        "label": "Maximize routing F2",
        "criterion": (
            "maximize routing F2 on the learning split; tie-break lower review rate, then higher threshold"
        ),
    },
    "min_review_rate_recall_090": {
        "label": "Lowest review rate with recall >= 0.90",
        "criterion": (
            "lowest review rate on the learning split subject to routing recall >= 0.90; "
            "tie-break higher recall, then higher threshold"
        ),
        "min_recall": 0.90,
    },
}


def choose_r4_threshold_row(
    rows: list[dict[str, Any]], criterion: str = DEFAULT_R4_THRESHOLD_CRITERION
) -> dict[str, Any] | None:
    """Pick the threshold row for one selection criterion.

    ``max_f2`` maximises F2, then prefers a lower review rate, then a higher
    threshold. ``min_review_rate_recall_090`` restricts to rows with recall >=
    0.90 and minimises review rate, then prefers higher recall and a higher
    threshold; if no row meets the recall constraint it maximises recall.
    """
    if not rows:
        return None
    if criterion == "max_f2":
        return max(
            rows,
            key=lambda x: (
                x["f2"] if x.get("f2") is not None else -1.0,
                -(x["review_rate"] if x.get("review_rate") is not None else 1.0),
                x["threshold"],
            ),
        )
    if criterion == "min_review_rate_recall_090":
        min_recall = float(R4_THRESHOLD_CRITERIA[criterion]["min_recall"])
        feasible = [
            x
            for x in rows
            if x.get("recall") is not None and x["recall"] >= min_recall - 1e-12
        ]
        if feasible:
            return min(
                feasible,
                key=lambda x: (
                    x["review_rate"] if x.get("review_rate") is not None else 1.0,
                    -(x["recall"] if x.get("recall") is not None else -1.0),
                    -x["threshold"],
                ),
            )
        return max(
            rows,
            key=lambda x: (
                x["recall"] if x.get("recall") is not None else -1.0,
                -(x["review_rate"] if x.get("review_rate") is not None else 1.0),
                x["threshold"],
            ),
        )
    raise ValueError(
        f"Unknown R4 threshold criterion {criterion!r}; expected one of {tuple(R4_THRESHOLD_CRITERIA)}"
    )


def select_r4_threshold(
    records: list[dict[str, Any]],
    extractor: Any,
    rules: list[dict[str, Any]] | None = None,
    *,
    default_threshold: float | None = None,
    criterion: str | None = None,
) -> dict[str, Any]:
    """Select the R4 confidence threshold on the learning split only.

    Two criteria are always evaluated and reported:
    ``max_f2`` (default; maximize routing F2, tie-break lower review rate, then
    higher threshold) and ``min_review_rate_recall_090`` (lowest review rate
    subject to recall >= 0.90). The held-out split is never inspected here.
    """
    rules = rules or []
    default = (
        configured_confidence_threshold()
        if default_threshold is None
        else float(default_threshold)
    )
    active_criterion = criterion or r4_threshold_criterion()
    if active_criterion not in R4_THRESHOLD_CRITERIA:
        raise ValueError(
            f"Unknown R4 threshold criterion {active_criterion!r}; "
            f"expected one of {tuple(R4_THRESHOLD_CRITERIA)}"
        )
    root = Path(__file__).resolve().parents[2]
    expected: list[bool] = []
    non_r4: list[bool] = []
    confidences: list[list[float]] = []
    values: set[float] = {0.0, default, 1.0}
    for record in records:
        document = (root / record["document"]).read_text(encoding="utf-8")
        out = run_pipeline(
            record_id=record["record_id"],
            title=record["title"],
            document=document,
            extractor=extractor,
            rules=rules,
            persist=False,
            threshold=0.0,
        )
        extraction = ExtractionResult.model_validate(out["extraction"])
        expected.append(bool(record["needs_review"]))
        non_r4.append(any(rid != "R4" for rid in out["rule_ids_fired"]))
        confs = [
            float(fd.confidence) for fd in extraction.fields.values() if fd.value is not None
        ]
        confidences.append(confs)
        for c in confs:
            values.add(round(c, 4))
    rows = []
    for threshold in sorted(values):
        predicted = [
            nr or any(c < threshold - 1e-12 for c in confs)
            for nr, confs in zip(non_r4, confidences)
        ]
        m = routing_metrics(expected, predicted, bootstrap=False)
        rows.append(
            {
                "threshold": threshold,
                "precision": m["precision"],
                "recall": m["recall"],
                "f2": m["f2"],
                "f1": m["f1"],
                "review_rate": m["review_rate"],
                "tp": m["tp"],
                "fp": m["fp"],
                "fn": m["fn"],
                "tn": m["tn"],
                "predicted_positive": m["tp"] + m["fp"],
            }
        )
    criteria: dict[str, dict[str, Any]] = {}
    for key, meta in R4_THRESHOLD_CRITERIA.items():
        chosen = choose_r4_threshold_row(rows, key)
        entry: dict[str, Any] = {
            "key": key,
            "label": meta["label"],
            "criterion": meta["criterion"],
            "selected_threshold": chosen["threshold"] if chosen else None,
            "selected_row": chosen,
            "selected": key == active_criterion,
        }
        if key == "min_review_rate_recall_090":
            entry["min_recall"] = meta["min_recall"]
            entry["feasible_thresholds"] = [
                r["threshold"]
                for r in rows
                if r["recall"] is not None and r["recall"] >= meta["min_recall"] - 1e-12
            ]
            entry["feasible"] = bool(entry["feasible_thresholds"])
        criteria[key] = entry
    active = criteria[active_criterion]
    return {
        "selected_threshold": active["selected_threshold"],
        "split": "learning",
        "criterion_key": active_criterion,
        "criterion": active["criterion"],
        "criteria": criteria,
        "learning_frontier": efficient_frontier(rows),
        "learning_split_count": len(records),
        "candidate_thresholds": sorted(values),
        "note": (
            "The cliff between 0.90 and 0.91 is an artifact of the mock extractor's discrete confidence "
            "values. The held-out split is not used to choose the threshold."
        ),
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
    positive_records = int(base_summary["routing"].get("tp", 0)) + int(base_summary["routing"].get("fn", 0))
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
            "sample_size": fires,
            "detail": (
                f"rule precision {format_metric(rule_precision)} on n={fires} fires "
                f"(required >= {min_precision:.2f}); correct={rule_eval.get('correct', 0)}"
            ),
        },
        {
            "name": "insufficient_support",
            "label": f"Support >= {min_support} held-out fires",
            "passed": support_ok,
            "value": fires,
            "required": min_support,
            "sample_size": fires,
            "detail": (
                f"support met: fires={fires} (required >= {min_support})"
                if support_ok
                else f"fires={fires} on held-out (required >= {min_support})"
            ),
        },
        {
            "name": "routing_recall_not_dropped",
            "label": "Routing recall does not drop",
            "passed": recall_ok,
            "before": base_recall,
            "after": cand_recall,
            "sample_size": positive_records,
            "detail": (
                f"routing recall {format_metric(base_recall)} -> {format_metric(cand_recall)} "
                f"on n={positive_records} gold-positive records"
            ),
        },
        {
            "name": "no_previously_correct_record_regresses",
            "label": "No previously correct record regresses",
            "passed": regression_ok,
            "regressions": [r["record_id"] for r in regressions],
            "sample_size": int(base_summary.get("n_records", 0)),
            "detail": (
                f"no previously correct record regresses (checked n={int(base_summary.get('n_records', 0))})"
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
        human = {
            "rule_precision": "rule precision below minimum",
            "insufficient_support": "insufficient support",
            "routing_recall_not_dropped": "routing recall drop",
            "no_previously_correct_record_regresses": "previously-correct record regression",
        }
        reason = (
            "REJECTED: "
            + "; ".join(human.get(name, name) for name in blocking)
            + ". "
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
            "micro_f1_ci": base_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": base_recall,
            "routing_recall_ci": base_summary["routing"].get("recall_ci"),
            "routing_precision": base_summary["routing"].get("precision"),
            "routing_precision_ci": base_summary["routing"].get("precision_ci"),
            "resolved_by_rule": base_summary["determinism"]["resolved_by_rule"],
            "determinism_share": base_summary["determinism"]["share"],
            "determinism_share_ci": base_summary["determinism"].get("share_ci"),
            "rule_resolved_accuracy": base_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": base_summary["determinism"].get("rule_resolved_accuracy_ci"),
        },
        "after": {
            "micro_f1": cand_f1,
            "micro_f1_ci": cand_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": cand_recall,
            "routing_recall_ci": cand_summary["routing"].get("recall_ci"),
            "routing_precision": cand_summary["routing"].get("precision"),
            "routing_precision_ci": cand_summary["routing"].get("precision_ci"),
            "resolved_by_rule": cand_summary["determinism"]["resolved_by_rule"],
            "determinism_share": cand_summary["determinism"]["share"],
            "determinism_share_ci": cand_summary["determinism"].get("share_ci"),
            "rule_resolved_accuracy": cand_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": cand_summary["determinism"].get("rule_resolved_accuracy_ci"),
        },
    }


# ---------------------------------------------------------------------------
# R6 validator candidate (footnote-modified values)
# ---------------------------------------------------------------------------


def make_r6_rule() -> dict[str, Any]:
    """Build the deterministic routing-validator candidate R6."""
    return {
        "id": "R6",
        "version": 1,
        "kind": "validator",
        "validator": "footnote_modified_value",
        "field": None,
        "proposal_id": "validator_footnote_modified_value",
        "description": RULE_BY_ID["R6"].description,
        "origin": {
            "source": "review-fix validator candidate",
            "pattern": "Footnote N with a numeric value or modification wording",
            "cluster_count": 0,
            "correction_count": 0,
            "threshold": rule_cluster_threshold(),
            "correction_ids": [],
            "note": "Validator candidate: not generated from a correction cluster.",
        },
        "detection_logic": (
            "Match /^\\s*Footnote\\s+(\\d+)\\s*[-–—:.]\\s*(.*)$/i; flag when the text after the "
            "label contains a digit OR any modifier cue: " + ", ".join(FOOTNOTE_MODIFIER_CUES) + "."
        ),
        "detection_cues": list(FOOTNOTE_MODIFIER_CUES),
        "status": "candidate",
        "enabled": False,
        "rollback_command": "make rule-rollback RULE=R6",
    }


def evaluate_r6_detection(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate R6's document detector against golden needs_review labels."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    fires = 0
    correct = 0
    gold_positives = 0
    evidence: list[dict[str, Any]] = []
    for record in records:
        gold_positive = bool(record.get("needs_review"))
        if gold_positive:
            gold_positives += 1
        document = (root / record["document"]).read_text(encoding="utf-8")
        detections = detect_footnote_values(document)
        if not detections:
            continue
        fires += 1
        is_correct = gold_positive
        if is_correct:
            correct += 1
        evidence.append(
            {
                "record_id": record["record_id"],
                "split": record.get("split"),
                "slice": record.get("slice", "standard"),
                "detected": True,
                "correct": is_correct,
                "gold_needs_review": gold_positive,
                "footnote_count": len(detections),
                "footnotes": [d["footnote"] for d in detections],
            }
        )
    from app.metrics import wilson_interval

    return {
        "rule_id": "R6",
        "field": None,
        "fires": fires,
        "correct": correct,
        "wrong": fires - correct,
        "false_positives": fires - correct,
        # Flags per true catch: a validator that flags 21 records for 15 true
        # catches costs 1.40 flags per true catch (6 benign false positives).
        "cost_per_true_catch": safe_div(fires, correct),
        "gold_positives": gold_positives,
        "precision": safe_div(correct, fires),
        "precision_ci": wilson_interval(correct, fires),
        "coverage": safe_div(correct, gold_positives),
        "coverage_ci": wilson_interval(correct, gold_positives),
        "evidence": evidence,
    }


def evaluate_r6_promotion(
    rule: dict[str, Any],
    base_summary: dict[str, Any],
    cand_summary: dict[str, Any],
    detection: dict[str, Any],
    *,
    min_routing_precision: float | None = None,
    fp_budget: int | None = None,
    learning_eval: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """R6 gate: detection volume, recall, routing precision and FP budget.

    R6 does not supply field values, so it never changes determinism share.
    """
    min_routing_precision = (
        r6_min_routing_precision() if min_routing_precision is None else float(min_routing_precision)
    )
    fp_budget = r6_fp_budget() if fp_budget is None else int(fp_budget)
    min_flags = r6_min_heldout_flags()
    fires = int(detection.get("fires", 0))
    base_recall = base_summary["routing"]["recall"]
    cand_recall = cand_summary["routing"]["recall"]
    base_precision = base_summary["routing"]["precision"]
    cand_precision = cand_summary["routing"]["precision"]
    positive_records = int(base_summary["routing"].get("tp", 0)) + int(base_summary["routing"].get("fn", 0))
    newly_routed_clean: list[dict[str, Any]] = []
    for rid, before_rec in base_summary.get("records", {}).items():
        after_rec = cand_summary.get("records", {}).get(rid, {})
        if (
            before_rec.get("route") == "auto_accept"
            and before_rec.get("needs_review") is False
            and after_rec.get("route") == "human_review"
        ):
            newly_routed_clean.append(
                {
                    "record_id": rid,
                    "title": before_rec.get("title"),
                    "summary": "clean auto-accepted record newly routed to human review",
                }
            )

    checks = [
        {
            "name": "at_least_10_heldout_flags",
            "label": f"At least {min_flags} held-out flags",
            "passed": fires >= min_flags,
            "value": fires,
            "required": min_flags,
            "sample_size": fires,
            "detail": f"flags={fires} on held-out (required >= {min_flags}); correct={detection.get('correct', 0)}, false positives={detection.get('wrong', 0)}",
        },
        {
            "name": "routing_recall_rises_or_holds",
            "label": "Routing recall rises or holds",
            "passed": _not_dropped(base_recall, cand_recall),
            "before": base_recall,
            "after": cand_recall,
            "sample_size": positive_records,
            "detail": f"routing recall {format_metric(base_recall)} -> {format_metric(cand_recall)} on n={positive_records} gold-positive records",
        },
        {
            "name": "routing_precision_minimum",
            "label": f"Routing precision >= {min_routing_precision:.2f}",
            "passed": cand_precision is not None and cand_precision >= min_routing_precision - 1e-12,
            "value": cand_precision,
            "required": min_routing_precision,
            "before": base_precision,
            "after": cand_precision,
            "sample_size": int(cand_summary["routing"].get("total", 0)),
            "detail": f"routing precision {format_metric(base_precision)} -> {format_metric(cand_precision)} on n={int(cand_summary['routing'].get('total', 0))} records (required >= {min_routing_precision:.2f})",
        },
        {
            "name": "newly_routed_clean_within_budget",
            "label": f"Newly routed clean records <= {fp_budget}",
            "passed": len(newly_routed_clean) <= fp_budget,
            "value": len(newly_routed_clean),
            "required": fp_budget,
            "sample_size": int(base_summary.get("n_records", 0)),
            "detail": f"newly routed clean records={len(newly_routed_clean)} (budget <= {fp_budget}); ids={[r['record_id'] for r in newly_routed_clean]}",
        },
    ]
    blocking = [c["name"] for c in checks if not c["passed"]]
    promoted = not blocking
    if promoted:
        reason = (
            f"PROMOTED: {fires} held-out flags ({(detection.get('correct', 0))} correct, "
            f"{detection.get('wrong', 0)} false positives); routing recall "
            f"{format_metric(base_recall)} -> {format_metric(cand_recall)}; routing precision "
            f"{format_metric(base_precision)} -> {format_metric(cand_precision)} "
            f"(>= {min_routing_precision:.2f}); newly routed clean records "
            f"{len(newly_routed_clean)} <= {fp_budget}."
        )
    else:
        reason = (
            "REJECTED: "
            + "; ".join(c["name"].replace("_", " ") for c in checks if not c["passed"])
            + ". "
            + " | ".join(c["detail"] for c in checks if not c["passed"])
        )
    return {
        "rule_id": "R6",
        "field": None,
        "proposal_id": rule.get("proposal_id"),
        "description": rule.get("description"),
        "kind": "validator",
        "promoted": promoted,
        "decision": "promoted" if promoted else "rejected",
        "blocking_checks": blocking,
        "checks": checks,
        "reason": reason,
        "regressions": [],
        "newly_routed_clean": newly_routed_clean,
        "rule_metrics": detection,
        "learning_evidence": learning_eval,
        "before": {
            "micro_f1": base_summary["field_metrics"]["micro"]["f1"],
            "micro_f1_ci": base_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": base_recall,
            "routing_recall_ci": base_summary["routing"].get("recall_ci"),
            "routing_precision": base_precision,
            "routing_precision_ci": base_summary["routing"].get("precision_ci"),
            "resolved_by_rule": base_summary["determinism"]["resolved_by_rule"],
            "determinism_share": base_summary["determinism"]["share"],
            "determinism_share_ci": base_summary["determinism"].get("share_ci"),
            "rule_resolved_accuracy": base_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": base_summary["determinism"].get("rule_resolved_accuracy_ci"),
        },
        "after": {
            "micro_f1": cand_summary["field_metrics"]["micro"]["f1"],
            "micro_f1_ci": cand_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": cand_recall,
            "routing_recall_ci": cand_summary["routing"].get("recall_ci"),
            "routing_precision": cand_precision,
            "routing_precision_ci": cand_summary["routing"].get("precision_ci"),
            "resolved_by_rule": cand_summary["determinism"]["resolved_by_rule"],
            "determinism_share": cand_summary["determinism"]["share"],
            "determinism_share_ci": cand_summary["determinism"].get("share_ci"),
            "rule_resolved_accuracy": cand_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": cand_summary["determinism"].get("rule_resolved_accuracy_ci"),
        },
    }
