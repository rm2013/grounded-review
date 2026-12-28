"""Pure metric math for missing-source-demo.

Field extraction (Level 1)
---------------------------
For each field, gold and prediction may be null (null means "not stated" or
"the system abstained"). Let TP be a non-null prediction equal to a non-null
gold value. Then:

    TP: prediction is non-null and equals gold
    FP: prediction is non-null and (gold is null or prediction differs)
    FN: gold is non-null and (prediction is null or prediction differs)
    TN: both are null

A wrong non-null value is therefore counted as BOTH an FP and an FN.
Precision = TP / (TP + FP), Recall = TP / (TP + FN), F1 = 2PR / (P + R).
Every zero denominator yields None, displayed as "undefined", never zero.
None values are excluded from macro averages and named in `excluded`.

Routing (Level 2)
-------------------
Positive truth = the golden needs_review label ("this record has a problem").
Predicted positive = the system routed the record to human review. Precision
is reviewer efficiency; recall is safety. F2 weights recall more heavily.
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

Metric = float | None

Undefined = None


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def safe_div(numerator: float, denominator: float) -> Metric:
    """Return None (undefined) rather than 0 when the denominator is zero."""
    if denominator == 0:
        return None
    return numerator / denominator


def precision(tp: int, fp: int) -> Metric:
    return safe_div(tp, tp + fp)


def recall(tp: int, fn: int) -> Metric:
    return safe_div(tp, tp + fn)


def f1_score(p: Metric, r: Metric) -> Metric:
    if p is None or r is None:
        return None
    return safe_div(2 * p * r, p + r)


def fbeta_score(p: Metric, r: Metric, beta: float) -> Metric:
    if p is None or r is None:
        return None
    beta2 = beta * beta
    return safe_div((1 + beta2) * p * r, beta2 * p + r)


def metrics_from_counts(tp: int, fp: int, fn: int, tn: int) -> dict[str, Any]:
    p = precision(tp, fp)
    r = recall(tp, fn)
    f1 = f1_score(p, r)
    f2 = fbeta_score(p, r, 2.0)
    accuracy = safe_div(tp + tn, tp + fp + fn + tn)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": p,
        "recall": r,
        "f1": f1,
        "f2": f2,
        "accuracy": accuracy,
    }


def field_confusion(
    gold_values: Sequence[str | None], pred_values: Sequence[str | None]
) -> dict[str, int]:
    if len(gold_values) != len(pred_values):
        raise ValueError("gold and prediction sequences must have the same length")
    tp = fp = fn = tn = 0
    for gold, pred in zip(gold_values, pred_values):
        g = _clean(gold)
        p = _clean(pred)
        if p is not None and g is not None and p == g:
            tp += 1
        elif p is not None:
            fp += 1
            if g is not None:
                fn += 1
        elif g is not None:
            fn += 1
        else:
            tn += 1
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn}


def compute_field_metrics(
    gold_by_field: dict[str, Sequence[str | None]],
    pred_by_field: dict[str, Sequence[str | None]],
) -> dict[str, Any]:
    per_field: dict[str, dict[str, Any]] = {}
    for field, gold_values in gold_by_field.items():
        if field not in pred_by_field:
            raise KeyError(f"missing predictions for field {field}")
        counts = field_confusion(gold_values, pred_by_field[field])
        per_field[field] = metrics_from_counts(**counts)

    micro_counts = {
        key: sum(int(m[key]) for m in per_field.values())
        for key in ("tp", "fp", "fn", "tn")
    }
    micro = metrics_from_counts(**micro_counts)

    macro: dict[str, Any] = {}
    excluded: dict[str, list[str]] = {}
    for name in ("precision", "recall", "f1"):
        defined = [m[name] for m in per_field.values() if m[name] is not None]
        excluded[name] = [field for field, m in per_field.items() if m[name] is None]
        macro[name] = (sum(defined) / len(defined)) if defined else None
    macro["excluded"] = excluded
    return {"per_field": per_field, "micro": micro, "macro": macro}


def routing_metrics(
    expected_positive: Sequence[bool], predicted_positive: Sequence[bool]
) -> dict[str, Any]:
    if len(expected_positive) != len(predicted_positive):
        raise ValueError("expected and predicted sequences must have the same length")
    tp = fp = fn = tn = 0
    for expected, predicted in zip(expected_positive, predicted_positive):
        e = bool(expected)
        p = bool(predicted)
        if e and p:
            tp += 1
        elif not e and p:
            fp += 1
        elif e and not p:
            fn += 1
        else:
            tn += 1
    result = metrics_from_counts(tp, fp, fn, tn)
    result["total"] = tp + fp + fn + tn
    return result


def never_route_baseline(expected_positive: Sequence[bool]) -> dict[str, Any]:
    """A baseline that always predicts 'no problem' (never routes anything)."""
    return routing_metrics(expected_positive, [False] * len(expected_positive))


def precision_recall_curve(
    sweep: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build routing curve points.

    Each sweep item is {"threshold": float, "expected_positive": [...],
    "predicted_positive": [...]}. Undefined precision/recall are kept as None
    so the UI can omit them from the plotted line and label them "undefined".
    """
    points: list[dict[str, Any]] = []
    for item in sweep:
        metrics = routing_metrics(item["expected_positive"], item["predicted_positive"])
        points.append(
            {
                "threshold": float(item["threshold"]),
                "precision": metrics["precision"],
                "recall": metrics["recall"],
                "f1": metrics["f1"],
                "f2": metrics["f2"],
                "accuracy": metrics["accuracy"],
                "tp": metrics["tp"],
                "fp": metrics["fp"],
                "fn": metrics["fn"],
                "tn": metrics["tn"],
                "predicted_positive": metrics["tp"] + metrics["fp"],
            }
        )
    return points


def determinism_share(resolved_by_rule: int, resolved_by_model: int) -> dict[str, Any]:
    """Percentage of field slots whose primary value came from a promoted rule.

    A zero denominator yields ``share=None`` ("undefined").
    """
    total = resolved_by_rule + resolved_by_model
    share = safe_div(resolved_by_rule, total)
    return {
        "resolved_by_rule": resolved_by_rule,
        "resolved_by_model": resolved_by_model,
        "total_fields": total,
        "share": share,
        "percentage": None if share is None else share * 100,
    }


def format_metric(value: Metric, digits: int = 4) -> str:
    """Format a metric; None always displays as 'undefined', never '0'."""
    if value is None:
        return "undefined"
    return f"{value:.{digits}f}"


def format_percent(value: Metric) -> str:
    if value is None:
        return "undefined"
    return f"{value * 100:.2f}%"
