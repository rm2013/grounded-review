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

Intervals
----------
* Wilson 95% intervals are attached to pooled proportion counts in
  `metrics_from_counts` (precision, recall, accuracy). Routing uses these for
  precision, recall and accuracy.
* Seeded record-level bootstrap percentile intervals are used for field-level
  precision/recall/F1 (per field, micro and macro), routing F1/F2, and any
  other field-level rate such as determinism share. Resampling unit: held-out
  record, with replacement; samples: 1000; seed: 20260214.

Routing (Level 2)
-------------------
Positive truth = the golden needs_review label ("this record has a problem").
Predicted positive = the system routed the record to human review. Precision
is reviewer efficiency; recall is safety. F2 weights recall more heavily.
"""
from __future__ import annotations

import random
from typing import Any, Iterable, Sequence

Metric = float | None

WILSON_Z = 1.959963984540054
BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 20260214

_DEFAULT_CI: dict[str, Any] = {
    "precision_ci": None,
    "recall_ci": None,
    "f1_ci": None,
    "f2_ci": None,
}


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


def wilson_interval(successes: int, trials: int, z: float = WILSON_Z) -> tuple[float, float] | None:
    """Wilson score interval for a binomial proportion.

    Returns None when there are no trials (the proportion is undefined).
    """
    if trials <= 0:
        return None
    p = successes / trials
    z2 = z * z
    denominator = 1 + z2 / trials
    center = (p + z2 / (2 * trials)) / denominator
    half = (z / denominator) * (
        (p * (1 - p) / trials + z2 / (4 * trials * trials)) ** 0.5
    )
    return (max(0.0, center - half), min(1.0, center + half))


def _percentile(sorted_values: Sequence[float], q: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    lower = int(pos)
    upper = min(lower + 1, len(sorted_values) - 1)
    frac = pos - lower
    return sorted_values[lower] * (1 - frac) + sorted_values[upper] * frac


def percentile_interval(
    values: Iterable[Metric], low: float = 0.025, high: float = 0.975
) -> tuple[float, float] | None:
    """Percentile interval from non-None bootstrap values."""
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    lo = _percentile(clean, low)
    hi = _percentile(clean, high)
    if lo is None or hi is None:
        return None
    return (lo, hi)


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
        "precision_ci": wilson_interval(tp, tp + fp),
        "recall": r,
        "recall_ci": wilson_interval(tp, tp + fn),
        "f1": f1,
        "f1_ci": None,
        "f2": f2,
        "f2_ci": None,
        "accuracy": accuracy,
        "accuracy_ci": wilson_interval(tp + tn, tp + fp + fn + tn),
        "interval_method": {
            "precision": "wilson",
            "recall": "wilson",
            "f1": "bootstrap",
            "f2": "bootstrap",
            "accuracy": "wilson",
        },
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


def _field_outcomes(gold_values: Sequence[str | None], pred_values: Sequence[str | None]) -> list[int]:
    """Encode each record as 0=TP, 1=FP, 2=FN, 3=TN for fast bootstrapping."""
    out: list[int] = []
    for gold, pred in zip(gold_values, pred_values):
        g = _clean(gold)
        p = _clean(pred)
        if p is not None and g is not None and p == g:
            out.append(0)
        elif p is not None:
            out.append(1)
        elif g is not None:
            out.append(2)
        else:
            out.append(3)
    return out


def bootstrap_field_intervals(
    gold_by_field: dict[str, Sequence[str | None]],
    pred_by_field: dict[str, Sequence[str | None]],
    *,
    samples: int = BOOTSTRAP_SAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Seeded record-level bootstrap intervals for field-level precision, recall and F1.

    All fields must have one value per held-out record and the lists must have
    the same length. Resampling records (not fields) keeps the per-record
    correlation across the seven fields.
    """
    if not gold_by_field:
        return {"per_field": {}, "micro": {}, "macro": {}}
    fields = list(gold_by_field.keys())
    n = len(gold_by_field[fields[0]])
    if n == 0:
        return {"per_field": {}, "micro": {}, "macro": {}}
    for field in fields:
        if len(gold_by_field[field]) != n or len(pred_by_field[field]) != n:
            raise ValueError("all fields must have the same number of records for bootstrap")
    outcomes = {
        field: _field_outcomes(gold_by_field[field], pred_by_field[field]) for field in fields
    }
    rng = random.Random(seed)
    buckets: dict[str, dict[str, list[Metric]]] = {
        "per_field": {
            field: {"precision": [], "recall": [], "f1": [], "accuracy": []} for field in fields
        },
        "micro": {"precision": [], "recall": [], "f1": [], "accuracy": []},
        "macro": {"precision": [], "recall": [], "f1": []},
    }
    for _ in range(samples):
        indices = [rng.randrange(n) for _ in range(n)]
        micro_tp = micro_fp = micro_fn = micro_tn = 0
        per_field_points: dict[str, tuple[int, int, int]] = {}
        for field in fields:
            arr = outcomes[field]
            tp = fp = fn = tn = 0
            for i in indices:
                o = arr[i]
                if o == 0:
                    tp += 1
                elif o == 1:
                    fp += 1
                elif o == 2:
                    fn += 1
                else:
                    tn += 1
            per_field_points[field] = (tp, fp, fn)
            micro_tp += tp
            micro_fp += fp
            micro_fn += fn
            micro_tn += tn
            p = precision(tp, fp)
            r = recall(tp, fn)
            buckets["per_field"][field]["precision"].append(p)
            buckets["per_field"][field]["recall"].append(r)
            buckets["per_field"][field]["f1"].append(f1_score(p, r))
            buckets["per_field"][field]["accuracy"].append((tp + tn) / n)
        mp = precision(micro_tp, micro_fp)
        mr = recall(micro_tp, micro_fn)
        buckets["micro"]["precision"].append(mp)
        buckets["micro"]["recall"].append(mr)
        buckets["micro"]["f1"].append(f1_score(mp, mr))
        buckets["micro"]["accuracy"].append(
            (micro_tp + micro_tn) / (n * len(fields))
        )
        for name, getter in (
            ("precision", lambda c: precision(c[0], c[1])),
            ("recall", lambda c: recall(c[0], c[2])),
            ("f1", lambda c: f1_score(precision(c[0], c[1]), recall(c[0], c[2]))),
        ):
            defined = [getter(per_field_points[f]) for f in fields]
            defined = [v for v in defined if v is not None]
            buckets["macro"][name].append((sum(defined) / len(defined)) if defined else None)

    result: dict[str, Any] = {"per_field": {}, "micro": {}, "macro": {}}
    for field in fields:
        result["per_field"][field] = {
            key: percentile_interval(buckets["per_field"][field][key])
            for key in ("precision", "recall", "f1", "accuracy")
        }
    for key in ("precision", "recall", "f1", "accuracy"):
        result["micro"][key] = percentile_interval(buckets["micro"][key])
    for key in ("precision", "recall", "f1"):
        result["macro"][key] = percentile_interval(buckets["macro"][key])
    return result


def compute_field_metrics(
    gold_by_field: dict[str, Sequence[str | None]],
    pred_by_field: dict[str, Sequence[str | None]],
    *,
    bootstrap: bool = True,
    samples: int = BOOTSTRAP_SAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    per_field: dict[str, dict[str, Any]] = {}
    for field, gold_values in gold_by_field.items():
        if field not in pred_by_field:
            raise KeyError(f"missing predictions for field {field}")
        counts = field_confusion(gold_values, pred_by_field[field])
        m = metrics_from_counts(**counts)
        # Field slots are counted once: correct = TP + TN. (For fields, a
        # wrong non-null value is both FP and FN, so TP+FP+FN+TN is not the
        # slot count.)
        m["accuracy"] = safe_div(m["tp"] + m["tn"], len(gold_values))
        m["accuracy_ci"] = wilson_interval(m["tp"] + m["tn"], len(gold_values))
        per_field[field] = m

    micro_counts = {
        key: sum(int(m[key]) for m in per_field.values())
        for key in ("tp", "fp", "fn", "tn")
    }
    micro = metrics_from_counts(**micro_counts)
    total_slots = sum(len(v) for v in gold_by_field.values())
    correct_slots = micro["tp"] + micro["tn"]
    micro["accuracy"] = safe_div(correct_slots, total_slots)
    micro["accuracy_ci"] = wilson_interval(correct_slots, total_slots)

    macro: dict[str, Any] = {}
    excluded: dict[str, list[str]] = {}
    for name in ("precision", "recall", "f1"):
        defined = [m[name] for m in per_field.values() if m[name] is not None]
        excluded[name] = [field for field, m in per_field.items() if m[name] is None]
        macro[name] = (sum(defined) / len(defined)) if defined else None
    macro["excluded"] = excluded

    # Field-level intervals come from the seeded record bootstrap; attach them
    # under the same *_ci names used by routing metrics.
    if bootstrap and per_field:
        intervals = bootstrap_field_intervals(
            gold_by_field, pred_by_field, samples=samples, seed=seed
        )
        for field in per_field:
            for name in ("precision", "recall", "f1", "accuracy"):
                per_field[field][f"{name}_ci"] = intervals["per_field"][field][name]
                if name in per_field[field]["interval_method"]:
                    per_field[field]["interval_method"][name] = "record_bootstrap"
        for name in ("precision", "recall", "f1", "accuracy"):
            micro[f"{name}_ci"] = intervals["micro"][name]
        for name in ("precision", "recall", "f1"):
            macro[f"{name}_ci"] = intervals["macro"][name]
        macro["interval_method"] = {
            "precision": "record_bootstrap",
            "recall": "record_bootstrap",
            "f1": "record_bootstrap",
        }
    else:
        for field in per_field:
            for name in ("precision", "recall", "f1", "accuracy"):
                per_field[field].setdefault(f"{name}_ci", None)
        for name in ("precision", "recall", "f1", "accuracy"):
            micro.setdefault(f"{name}_ci", None)
        for name in ("precision", "recall", "f1"):
            macro[f"{name}_ci"] = None
        macro["interval_method"] = {n: None for n in ("precision", "recall", "f1")}
    return {"per_field": per_field, "micro": micro, "macro": macro}


def _routing_counts(expected_positive: Sequence[bool], predicted_positive: Sequence[bool]) -> tuple[int, int, int, int]:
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
    return tp, fp, fn, tn


def bootstrap_routing_intervals(
    expected_positive: Sequence[bool],
    predicted_positive: Sequence[bool],
    *,
    samples: int = BOOTSTRAP_SAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, tuple[float, float] | None]:
    n = len(expected_positive)
    if n == 0:
        return {"f1": None, "f2": None}
    rng = random.Random(seed)
    f1_values: list[Metric] = []
    f2_values: list[Metric] = []
    pairs = [(bool(e), bool(p)) for e, p in zip(expected_positive, predicted_positive)]
    for _ in range(samples):
        tp = fp = fn = 0
        for _i in range(n):
            e, p = pairs[rng.randrange(n)]
            if e and p:
                tp += 1
            elif not e and p:
                fp += 1
            elif e and not p:
                fn += 1
        pr = precision(tp, fp)
        rc = recall(tp, fn)
        f1_values.append(f1_score(pr, rc))
        f2_values.append(fbeta_score(pr, rc, 2.0))
    return {
        "f1": percentile_interval(f1_values),
        "f2": percentile_interval(f2_values),
    }


def routing_metrics(
    expected_positive: Sequence[bool],
    predicted_positive: Sequence[bool],
    *,
    bootstrap: bool = True,
    samples: int = BOOTSTRAP_SAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    if len(expected_positive) != len(predicted_positive):
        raise ValueError("expected and predicted sequences must have the same length")
    tp, fp, fn, tn = _routing_counts(expected_positive, predicted_positive)
    result = metrics_from_counts(tp, fp, fn, tn)
    result["total"] = tp + fp + fn + tn
    if bootstrap:
        intervals = bootstrap_routing_intervals(
            expected_positive, predicted_positive, samples=samples, seed=seed
        )
        result["f1_ci"] = intervals["f1"]
        result["f2_ci"] = intervals["f2"]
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
        metrics = routing_metrics(
            item["expected_positive"], item["predicted_positive"], bootstrap=False
        )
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


def format_ci(ci: Sequence[float] | None, digits: int = 4) -> str:
    if not ci or len(ci) != 2:
        return "n/a"
    return f"[{float(ci[0]):.{digits}f}, {float(ci[1]):.{digits}f}]"


def format_metric_with_ci(
    value: Metric, ci: Sequence[float] | None = None, digits: int = 4
) -> str:
    """Format point estimate plus interval; None is always 'undefined'."""
    if value is None:
        return "undefined"
    if ci is None:
        return f"{value:.{digits}f} [n/a]"
    return f"{value:.{digits}f} {format_ci(ci, digits)}"


def format_metric(value: Metric, digits: int = 4) -> str:
    """Format a metric; None always displays as 'undefined', never '0'."""
    if value is None:
        return "undefined"
    return f"{value:.{digits}f}"


def format_percent(value: Metric) -> str:
    if value is None:
        return "undefined"
    return f"{value * 100:.2f}%"


def format_percent_with_ci(value: Metric, ci: Sequence[float] | None = None) -> str:
    if value is None:
        return "undefined"
    return f"{value * 100:.2f}% {format_ci(ci)}"
