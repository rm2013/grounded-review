"""Pure metric math for grounded-review.

Field extraction (Level 1)
---------------------------
Gold and prediction may be null. TP: non-null prediction equals non-null gold.
FP: prediction is non-null and (gold is null or differs). FN: gold is non-null
and (prediction is null or differs). TN: both null. A wrong non-null value is
BOTH FP and FN. Precision = TP/(TP+FP), Recall = TP/(TP+FN), F1 = 2PR/(P+R).
Zero denominators are None ("undefined"), never zero.

Intervals
----------
* Any proportion uses Wilson or Clopper-Pearson: routing precision/recall/
  accuracy, field precision/recall, silent-error rates, rule precision/
  coverage, drift coverage, determinism share and rule-resolved accuracy.
* Record-level bootstrap is reserved for F1, F2 and macro averages. Percentile
  intervals are expanded to contain the plug-in point estimate (a ratio
  estimator's bootstrap distribution can be biased). If the bootstrap
  degenerates to zero width, the exact Clopper-Pearson component interval is
  propagated through the metric instead.
"""
from __future__ import annotations

import math
import random
from typing import Any, Iterable, Sequence

Metric = float | None

WILSON_Z = 1.959963984540054
BOOTSTRAP_SAMPLES = 1000
BOOTSTRAP_SEED = 20260214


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


# ---------------------------------------------------------------------------
# Proportion intervals: Wilson and Clopper-Pearson
# ---------------------------------------------------------------------------


def wilson_interval(successes: int, trials: int, z: float = WILSON_Z) -> tuple[float, float] | None:
    """Wilson score interval; None when trials == 0."""
    if trials <= 0:
        return None
    p = successes / trials
    z2 = z * z
    denominator = 1 + z2 / trials
    center = (p + z2 / (2 * trials)) / denominator
    half = (z / denominator) * ((p * (1 - p) / trials + z2 / (4 * trials * trials)) ** 0.5)
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    # Avoid 0.9999999999999999 or 1e-17 endpoints from floating-point rounding:
    # the plug-in point must be inside the interval exactly.
    if hi > 1.0 - 1e-12:
        hi = 1.0
    if lo < 1e-12:
        lo = 0.0
    return (lo, hi)


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 300
    eps = 3e-14
    fpmin = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _beta_ppf(probability: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(90):
        mid = (lo + hi) / 2.0
        if _betai(a, b, mid) < probability:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def clopper_pearson_interval(
    successes: int, trials: int, alpha: float = 0.05
) -> tuple[float, float] | None:
    """Exact binomial (Clopper-Pearson) interval; None when trials == 0."""
    if trials <= 0:
        return None
    k = max(0, min(int(successes), int(trials)))
    n = int(trials)
    lower = 0.0 if k == 0 else _beta_ppf(alpha / 2.0, k, n - k + 1)
    upper = 1.0 if k == n else _beta_ppf(1.0 - alpha / 2.0, k + 1, n - k)
    return (max(0.0, lower), min(1.0, upper))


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
    """Percentile interval from non-None values."""
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    lo = _percentile(clean, low)
    hi = _percentile(clean, high)
    if lo is None or hi is None:
        return None
    return (lo, hi)


def _point_inclusive_interval(
    ci: tuple[float, float] | None,
    point: Metric,
    fallback: tuple[float, float] | None,
) -> tuple[float, float] | None:
    """Return a non-degenerate interval that contains the point estimate."""
    if point is None:
        return None
    if ci is None or (ci[1] - ci[0]) < 1e-12:
        if fallback is not None and (fallback[1] - fallback[0]) >= 1e-12:
            return (min(fallback[0], point), max(fallback[1], point))
        if fallback is not None:
            return fallback
        return (point, point)
    return (min(ci[0], point), max(ci[1], point))


def _composite_interval(
    p_ci: tuple[float, float] | None,
    r_ci: tuple[float, float] | None,
    beta: float,
) -> tuple[float, float] | None:
    """Propagate exact component bounds through monotone F-beta."""
    if p_ci is None or r_ci is None:
        return None
    lo = fbeta_score(p_ci[0], r_ci[0], beta)
    hi = fbeta_score(p_ci[1], r_ci[1], beta)
    if lo is None or hi is None:
        return None
    return (min(lo, hi), max(lo, hi))


# ---------------------------------------------------------------------------
# Confusion matrices and point metrics
# ---------------------------------------------------------------------------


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
            "f1": "record_bootstrap",
            "f2": "record_bootstrap",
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
    """Encode each record for bootstrapping without losing FP+FN overlap.

    0=TP, 1=FP only (gold null, prediction non-null), 2=FN only (gold non-null,
    prediction null), 3=TN, 4=wrong non-null (counts as BOTH FP and FN).
    """
    out: list[int] = []
    for gold, pred in zip(gold_values, pred_values):
        g = _clean(gold)
        p = _clean(pred)
        if p is not None and g is not None and p == g:
            out.append(0)
        elif p is not None and g is not None:
            out.append(4)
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
    """Seeded record-level bootstrap intervals for F1 and macro averages.

    All fields must have the same number of records. Wrong non-null values
    contribute both FP and FN, matching the point-estimate confusion matrix.
    """
    if not gold_by_field:
        return {"per_field_f1": {}, "micro_f1": None, "macro": {}}
    fields = list(gold_by_field.keys())
    n = len(gold_by_field[fields[0]])
    if n == 0:
        return {"per_field_f1": {}, "micro_f1": None, "macro": {}}
    for field in fields:
        if len(gold_by_field[field]) != n or len(pred_by_field[field]) != n:
            raise ValueError("all fields must have the same number of records for bootstrap")
    outcomes = {field: _field_outcomes(gold_by_field[field], pred_by_field[field]) for field in fields}
    rng = random.Random(seed)
    buckets: dict[str, Any] = {
        "per_field_f1": {field: [] for field in fields},
        "micro_f1": [],
        "macro": {"precision": [], "recall": [], "f1": []},
    }
    for _ in range(samples):
        indices = [rng.randrange(n) for _ in range(n)]
        micro_tp = micro_fp = micro_fn = 0
        field_points: dict[str, tuple[Metric, Metric, Metric]] = {}
        for field in fields:
            arr = outcomes[field]
            tp = fp = fn = 0
            for i in indices:
                o = arr[i]
                if o == 0:
                    tp += 1
                elif o == 1:
                    fp += 1
                elif o == 2:
                    fn += 1
                elif o == 4:
                    fp += 1
                    fn += 1
            micro_tp += tp
            micro_fp += fp
            micro_fn += fn
            p = precision(tp, fp)
            r = recall(tp, fn)
            field_points[field] = (p, r, f1_score(p, r))
            buckets["per_field_f1"][field].append(field_points[field][2])
        mp = precision(micro_tp, micro_fp)
        mr = recall(micro_tp, micro_fn)
        buckets["micro_f1"].append(f1_score(mp, mr))
        for name, index in (("precision", 0), ("recall", 1), ("f1", 2)):
            defined = [field_points[f][index] for f in fields if field_points[f][index] is not None]
            buckets["macro"][name].append((sum(defined) / len(defined)) if defined else None)

    return {
        "per_field_f1": {
            field: percentile_interval(buckets["per_field_f1"][field]) for field in fields
        },
        "micro_f1": percentile_interval(buckets["micro_f1"]),
        "macro": {
            name: percentile_interval(buckets["macro"][name])
            for name in ("precision", "recall", "f1")
        },
    }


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
        # A field slot is one comparison: correct = TP + TN. The primary
        # proportion intervals stay Wilson; F1 is filled by the bootstrap below.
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

    if bootstrap and per_field:
        intervals = bootstrap_field_intervals(
            gold_by_field, pred_by_field, samples=samples, seed=seed
        )
        for field, m in per_field.items():
            p_ci = clopper_pearson_interval(m["tp"], m["tp"] + m["fp"])
            r_ci = clopper_pearson_interval(m["tp"], m["tp"] + m["fn"])
            exact_f1 = _composite_interval(p_ci, r_ci, 1.0)
            m["precision_ci"] = wilson_interval(m["tp"], m["tp"] + m["fp"])
            m["recall_ci"] = wilson_interval(m["tp"], m["tp"] + m["fn"])
            m["f1_ci"] = _point_inclusive_interval(
                intervals["per_field_f1"][field], m["f1"], exact_f1
            )
            m["interval_method"] = {
                "precision": "wilson",
                "recall": "wilson",
                "f1": "record_bootstrap",
                "accuracy": "wilson",
            }

        # Exact component fallbacks for macro averages.
        macro_exact_p = []
        macro_exact_r = []
        macro_exact_f1 = []
        for field, m in per_field.items():
            p_ci = clopper_pearson_interval(m["tp"], m["tp"] + m["fp"])
            r_ci = clopper_pearson_interval(m["tp"], m["tp"] + m["fn"])
            if m["precision"] is not None and p_ci is not None:
                macro_exact_p.append(p_ci)
            if m["recall"] is not None and r_ci is not None:
                macro_exact_r.append(r_ci)
            if m["f1"] is not None:
                comp = _composite_interval(p_ci, r_ci, 1.0)
                if comp is not None:
                    macro_exact_f1.append(comp)

        def _mean_bounds(bounds):
            if not bounds:
                return None
            return (
                sum(b[0] for b in bounds) / len(bounds),
                sum(b[1] for b in bounds) / len(bounds),
            )

        macro["precision_ci"] = _point_inclusive_interval(
            intervals["macro"]["precision"], macro["precision"], _mean_bounds(macro_exact_p)
        )
        macro["recall_ci"] = _point_inclusive_interval(
            intervals["macro"]["recall"], macro["recall"], _mean_bounds(macro_exact_r)
        )
        macro["f1_ci"] = _point_inclusive_interval(
            intervals["macro"]["f1"], macro["f1"], _mean_bounds(macro_exact_f1)
        )
        macro["interval_method"] = {
            "precision": "record_bootstrap",
            "recall": "record_bootstrap",
            "f1": "record_bootstrap",
        }

        p_ci = clopper_pearson_interval(micro["tp"], micro["tp"] + micro["fp"])
        r_ci = clopper_pearson_interval(micro["tp"], micro["tp"] + micro["fn"])
        micro["precision_ci"] = wilson_interval(micro["tp"], micro["tp"] + micro["fp"])
        micro["recall_ci"] = wilson_interval(micro["tp"], micro["tp"] + micro["fn"])
        micro["f1_ci"] = _point_inclusive_interval(
            intervals["micro_f1"], micro["f1"], _composite_interval(p_ci, r_ci, 1.0)
        )
        micro["interval_method"] = {
            "precision": "wilson",
            "recall": "wilson",
            "f1": "record_bootstrap",
            "accuracy": "wilson",
        }
    else:
        for field in per_field:
            per_field[field]["f1_ci"] = None
        micro["f1_ci"] = None
        macro["precision_ci"] = macro["recall_ci"] = macro["f1_ci"] = None
    return {"per_field": per_field, "micro": micro, "macro": macro}


# ---------------------------------------------------------------------------
# Routing metrics
# ---------------------------------------------------------------------------


def _routing_counts(
    expected_positive: Sequence[bool], predicted_positive: Sequence[bool]
) -> tuple[int, int, int, int]:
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
    result["review_count"] = tp + fp
    result["review_rate"] = safe_div(tp + fp, tp + fp + fn + tn)
    result["review_rate_ci"] = wilson_interval(tp + fp, tp + fp + fn + tn)
    result["review_rate_interval_method"] = "wilson"
    if bootstrap:
        raw = bootstrap_routing_intervals(
            expected_positive, predicted_positive, samples=samples, seed=seed
        )
        p_ci = clopper_pearson_interval(tp, tp + fp)
        r_ci = clopper_pearson_interval(tp, tp + fn)
        exact_f1 = _composite_interval(p_ci, r_ci, 1.0)
        exact_f2 = _composite_interval(p_ci, r_ci, 2.0)
        result["f1_ci"] = _point_inclusive_interval(raw["f1"], result["f1"], exact_f1)
        result["f2_ci"] = _point_inclusive_interval(raw["f2"], result["f2"], exact_f2)
    return result


def never_route_baseline(expected_positive: Sequence[bool]) -> dict[str, Any]:
    """A baseline that always predicts 'no problem' (never routes anything)."""
    return routing_metrics(expected_positive, [False] * len(expected_positive))


def precision_recall_curve(sweep: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build routing curve points; undefined values stay None."""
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


def efficient_frontier(points: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Non-dominated (precision, recall) points from a threshold sweep.

    A point is dominated when another point has at least as high precision and
    recall and is strictly better on one. Duplicate (precision, recall) points
    are grouped and carry every threshold that produced them.
    """
    defined = [
        p for p in points if p.get("precision") is not None and p.get("recall") is not None
    ]
    non_dominated = []
    for p in defined:
        dominated = any(
            q["precision"] >= p["precision"]
            and q["recall"] >= p["recall"]
            and (q["precision"] > p["precision"] or q["recall"] > p["recall"])
            for q in defined
        )
        if not dominated:
            non_dominated.append(p)
    grouped: dict[tuple[float, float], dict[str, Any]] = {}
    for p in sorted(non_dominated, key=lambda x: x["threshold"]):
        key = (round(float(p["precision"]), 10), round(float(p["recall"]), 10))
        if key not in grouped:
            grouped[key] = {**p, "thresholds": [p["threshold"]]}
        else:
            grouped[key]["thresholds"].append(p["threshold"])
    return sorted(grouped.values(), key=lambda x: (x["recall"], x["precision"]))


def prevalence_projection(routing: dict[str, Any], prevalence: float) -> dict[str, Any]:
    """Illustrative routing projection from held-out sensitivity and FPR.

    sensitivity (recall) = P(routed | problem)
    false_positive_rate = P(routed | clean) = FP / (FP + TN)
    review_rate = pi * sensitivity + (1 - pi) * false_positive_rate
    routing_precision = pi * sensitivity / review_rate
    silent_error_rate = pi * (1 - sensitivity)
    """
    pi = float(prevalence)
    se = routing.get("recall")
    fp = int(routing.get("fp", 0))
    tn = int(routing.get("tn", 0))
    fpr = safe_div(fp, fp + tn)
    if se is None or fpr is None:
        return {
            "prevalence": pi,
            "sensitivity": se,
            "false_positive_rate": fpr,
            "review_rate": None,
            "routing_precision": None,
            "silent_error_rate": None,
        }
    review_rate = pi * se + (1.0 - pi) * fpr
    return {
        "prevalence": pi,
        "sensitivity": se,
        "false_positive_rate": fpr,
        "review_rate": review_rate,
        "routing_precision": safe_div(pi * se, review_rate),
        "silent_error_rate": pi * (1.0 - se),
    }


def determinism_share(resolved_by_rule: int, resolved_by_model: int) -> dict[str, Any]:
    """Percentage of field slots whose primary value came from a promoted rule."""
    total = resolved_by_rule + resolved_by_model
    share = safe_div(resolved_by_rule, total)
    return {
        "resolved_by_rule": resolved_by_rule,
        "resolved_by_model": resolved_by_model,
        "total_fields": total,
        "share": share,
        "percentage": None if share is None else share * 100,
    }


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------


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
