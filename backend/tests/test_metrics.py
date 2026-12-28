import math

import pytest

from app.metrics import (
    compute_field_metrics,
    determinism_share,
    efficient_frontier,
    f1_score,
    fbeta_score,
    field_confusion,
    format_metric,
    format_metric_with_ci,
    metrics_from_counts,
    never_route_baseline,
    precision_recall_curve,
    prevalence_projection,
    routing_metrics,
    safe_div,
    wilson_interval,
)


def test_zero_denominator_is_undefined_not_zero():
    assert safe_div(0, 0) is None
    assert safe_div(1, 0) is None
    assert format_metric(safe_div(1, 0)) == "undefined"
    assert format_metric(0.0) == "0.0000"


def test_guessed_value_for_missing_field_is_fp_only():
    counts = field_confusion([None], ["guessed value"])
    assert counts == {"tp": 0, "fp": 1, "fn": 0, "tn": 0}
    metrics = metrics_from_counts(**counts)
    assert metrics["precision"] == 0.0
    assert metrics["recall"] is None
    assert metrics["f1"] is None
    assert format_metric(metrics["recall"]) == "undefined"
    # A field whose only gold values are null contributes no recall denominator.
    report = compute_field_metrics({"f": [None]}, {"f": ["guessed value"]})
    assert report["macro"]["recall"] is None
    assert report["macro"]["excluded"]["recall"] == ["f"]
    assert report["macro"]["precision"] == 0.0


def test_abstain_when_value_exists_is_fn_only():
    counts = field_confusion(["gold"], [None])
    assert counts == {"tp": 0, "fp": 0, "fn": 1, "tn": 0}
    metrics = metrics_from_counts(**counts)
    assert metrics["precision"] is None  # no positive predictions
    assert metrics["recall"] == 0.0
    assert metrics["f1"] is None
    assert format_metric(metrics["precision"]) == "undefined"


def test_wrong_non_null_value_is_both_fp_and_fn():
    counts = field_confusion(["gold"], ["wrong"])
    assert counts == {"tp": 0, "fp": 1, "fn": 1, "tn": 0}
    metrics = metrics_from_counts(**counts)
    assert metrics["precision"] == 0.0
    assert metrics["recall"] == 0.0
    # F1 denominator P+R is zero, so F1 is undefined under the zero-denominator rule.
    assert metrics["f1"] is None
    assert format_metric(metrics["f1"]) == "undefined"


def test_both_null_is_tn_and_all_rates_undefined():
    counts = field_confusion([None, None], [None, None])
    assert counts == {"tp": 0, "fp": 0, "fn": 0, "tn": 2}
    metrics = metrics_from_counts(**counts)
    assert metrics["precision"] is None
    assert metrics["recall"] is None
    assert metrics["f1"] is None


def test_mixed_hand_computed_field_counts():
    # A correct, B correct, C wrong, None->None, D abstained
    counts = field_confusion(["A", "B", "C", None, "D"], ["A", "B", "X", None, None])
    assert counts == {"tp": 2, "fp": 1, "fn": 2, "tn": 1}
    metrics = metrics_from_counts(**counts)
    assert metrics["precision"] == pytest.approx(2 / 3)
    assert metrics["recall"] == pytest.approx(2 / 4)
    assert metrics["f1"] == pytest.approx(2 * (2 / 3) * 0.5 / ((2 / 3) + 0.5))


def test_micro_and_macro_differ_on_hand_computed_example():
    # Field A: 9 TP + 1 FP (extra guess for a null gold). P=.9, R=1, F1=18/19.
    a_gold = ["A"] * 9 + [None]
    a_pred = ["A"] * 9 + ["X"]
    # Field B: 1 TP + 9 FN (abstains where gold exists). P=1, R=.1, F1=2/11.
    b_gold = ["B"] * 10
    b_pred = ["B"] + [None] * 9

    report = compute_field_metrics({"A": a_gold, "B": b_gold}, {"A": a_pred, "B": b_pred})
    a, b = report["per_field"]["A"], report["per_field"]["B"]
    assert a["precision"] == pytest.approx(0.9)
    assert a["recall"] == pytest.approx(1.0)
    assert a["f1"] == pytest.approx(18 / 19)
    assert b["precision"] == pytest.approx(1.0)
    assert b["recall"] == pytest.approx(0.1)
    assert b["f1"] == pytest.approx(2 / 11)

    micro = report["micro"]
    assert (micro["tp"], micro["fp"], micro["fn"]) == (10, 1, 9)
    assert micro["precision"] == pytest.approx(10 / 11)
    assert micro["recall"] == pytest.approx(10 / 19)
    assert micro["f1"] == pytest.approx(20 / 30)

    macro = report["macro"]
    assert macro["precision"] == pytest.approx((0.9 + 1.0) / 2)
    assert macro["recall"] == pytest.approx((1.0 + 0.1) / 2)
    assert macro["f1"] == pytest.approx((18 / 19 + 2 / 11) / 2)
    assert macro["precision"] != micro["precision"]
    assert macro["f1"] != micro["f1"]
    assert macro["excluded"] == {"precision": [], "recall": [], "f1": []}


def test_macro_excludes_undefined_components_with_note():
    report = compute_field_metrics(
        {"good": ["A", "B"], "all_null": [None, None]},
        {"good": ["A", "B"], "all_null": [None, None]},
    )
    assert report["per_field"]["good"]["f1"] == pytest.approx(1.0)
    assert report["per_field"]["all_null"]["f1"] is None
    assert report["macro"]["f1"] == pytest.approx(1.0)
    assert report["macro"]["excluded"]["f1"] == ["all_null"]
    assert report["micro"]["tn"] == 2  # pooled counts still include the TN


def test_routing_metrics_hand_computed_confusion_and_f2():
    expected = [True, True, True, True, False, False, False, False, False, False]
    predicted = [True, True, False, False, True, False, False, False, False, False]
    m = routing_metrics(expected, predicted)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 2, 5)
    assert m["precision"] == pytest.approx(2 / 3)
    assert m["recall"] == pytest.approx(2 / 4)
    assert m["f1"] == pytest.approx(2 * (2 / 3) * 0.5 / ((2 / 3) + 0.5))
    # F2 = 5PR / (4P + R)
    assert m["f2"] == pytest.approx(5 * (2 / 3) * 0.5 / (4 * (2 / 3) + 0.5))
    assert m["accuracy"] == pytest.approx(7 / 10)


def test_never_route_baseline_accuracy_paradox():
    expected = [True, True, False, False, False]
    baseline = never_route_baseline(expected)
    assert (baseline["tp"], baseline["fp"], baseline["fn"], baseline["tn"]) == (0, 0, 2, 3)
    assert baseline["accuracy"] == pytest.approx(0.6)
    assert baseline["recall"] == 0.0
    assert baseline["precision"] is None
    assert baseline["f1"] is None
    assert baseline["f2"] is None
    # Catching one problem (and paying one false positive) keeps accuracy at 0.6
    # while recall becomes 0.5. Accuracy alone does not distinguish the two policies.
    routed = routing_metrics(expected, [False, True, True, False, False])
    assert routed["accuracy"] == pytest.approx(0.6)
    assert routed["recall"] == pytest.approx(0.5)
    assert routed["precision"] == pytest.approx(0.5)


def test_f1_and_f2_zero_denominator_and_formula():
    assert f1_score(0.0, 0.0) is None
    assert fbeta_score(0.0, 0.0, 2.0) is None
    assert f1_score(0.8, 0.5) == pytest.approx(2 * 0.8 * 0.5 / 1.3)
    assert fbeta_score(0.8, 0.5, 2.0) == pytest.approx(5 * 0.8 * 0.5 / (4 * 0.8 + 0.5))


def test_precision_recall_curve():
    expected = [True, True, False, False]
    sweep = [
        {"threshold": 0.0, "expected_positive": expected, "predicted_positive": [True, False, True, False]},
        {"threshold": 0.8, "expected_positive": expected, "predicted_positive": [True, True, False, False]},
        {"threshold": 1.0, "expected_positive": expected, "predicted_positive": [True, True, True, True]},
    ]
    curve = precision_recall_curve(sweep)
    assert [p["threshold"] for p in curve] == [0.0, 0.8, 1.0]
    assert curve[0]["precision"] == pytest.approx(0.5)
    assert curve[0]["recall"] == pytest.approx(0.5)
    assert curve[1]["precision"] == pytest.approx(1.0)
    assert curve[1]["recall"] == pytest.approx(1.0)
    assert curve[2]["precision"] == pytest.approx(0.5)
    assert curve[2]["recall"] == pytest.approx(1.0)
    assert curve[2]["predicted_positive"] == 4


def test_determinism_share():
    d = determinism_share(15, 69)
    assert d["total_fields"] == 84
    assert d["share"] == pytest.approx(15 / 84)
    assert d["percentage"] == pytest.approx(15 / 84 * 100)
    empty = determinism_share(0, 0)
    assert empty["share"] is None
    assert empty["percentage"] is None
    assert format_metric(empty["share"]) == "undefined"


def test_metric_values_are_finite_or_undefined():
    for value in [0.0, 0.5, 1.0]:
        assert math.isfinite(value)
    assert not isinstance(safe_div(0, 0), float)


def test_wilson_interval_known_values_and_zero_trials():
    assert wilson_interval(0, 0) is None
    # 8 successes out of 10, z = 1.959963984540054.
    lo, hi = wilson_interval(8, 10)
    assert lo == pytest.approx(0.49016, abs=1e-4)
    assert hi == pytest.approx(0.94332, abs=1e-4)
    lo0, hi0 = wilson_interval(0, 10)
    assert lo0 == 0.0
    assert hi0 == pytest.approx(0.27753, abs=1e-4)
    lo1, hi1 = wilson_interval(10, 10)
    assert lo1 == pytest.approx(0.72247, abs=1e-4)
    assert hi1 == pytest.approx(1.0)


def test_metrics_from_counts_attaches_wilson_intervals():
    m = metrics_from_counts(8, 2, 4, 6)
    assert m["precision"] == pytest.approx(0.8)
    assert m["precision_ci"] == pytest.approx(wilson_interval(8, 10))
    assert m["recall"] == pytest.approx(8 / 12)
    assert m["recall_ci"] == pytest.approx(wilson_interval(8, 12))
    assert m["accuracy"] == pytest.approx(14 / 20)
    assert m["accuracy_ci"] == pytest.approx(wilson_interval(14, 20))


def test_routing_metrics_include_wilson_and_seeded_bootstrap_intervals():
    expected = [True, True, True, True, False, False, False, False, False, False]
    predicted = [True, True, False, False, True, False, False, False, False, False]
    first = routing_metrics(expected, predicted)
    second = routing_metrics(expected, predicted)
    assert first["precision_ci"] == pytest.approx(wilson_interval(2, 3))
    assert first["recall_ci"] == pytest.approx(wilson_interval(2, 4))
    assert first["accuracy_ci"] == pytest.approx(wilson_interval(7, 10))
    assert first["f1_ci"] is not None and first["f2_ci"] is not None
    assert first["f1_ci"] == second["f1_ci"]  # fixed seed
    assert 0.0 <= first["f1_ci"][0] <= first["f1_ci"][1] <= 1.0
    assert 0.0 <= first["f2_ci"][0] <= first["f2_ci"][1] <= 1.0
    assert "[" in format_metric_with_ci(first["precision"], first["precision_ci"])


def test_field_metrics_bootstrap_is_seeded_and_covers_precision_recall_f1():
    gold = {"A": ["A"] * 9 + [None], "B": ["B"] * 10}
    pred = {"A": ["A"] * 9 + ["X"], "B": ["B"] + [None] * 9}
    first = compute_field_metrics(gold, pred, samples=80, seed=20260214)
    second = compute_field_metrics(gold, pred, samples=80, seed=20260214)
    for field in ("A", "B"):
        for name in ("precision", "recall", "f1"):
            assert first["per_field"][field][f"{name}_ci"] is not None
            assert first["per_field"][field][f"{name}_ci"] == second["per_field"][field][f"{name}_ci"]
    for scope in ("micro", "macro"):
        for name in ("precision", "recall", "f1"):
            assert first[scope][f"{name}_ci"] is not None
            assert first[scope][f"{name}_ci"] == second[scope][f"{name}_ci"]
    # Micro F1 is a composite, bootstrapped from resampling whole records.
    assert first["micro"]["f1_ci"] is not None


def test_clopper_pearson_known_values():
    from app.metrics import clopper_pearson_interval

    assert clopper_pearson_interval(8, 10) == pytest.approx((0.4439045, 0.9747893), abs=1e-6)
    assert clopper_pearson_interval(0, 10) == pytest.approx((0.0, 0.3084971), abs=1e-6)
    assert clopper_pearson_interval(10, 10) == pytest.approx((0.6915029, 1.0), abs=1e-6)
    assert clopper_pearson_interval(0, 0) is None


def test_bootstrap_encoder_double_counts_wrong_non_null():
    from app.metrics import _field_outcomes, bootstrap_field_intervals

    assert _field_outcomes(["A"], ["B"]) == [4]  # wrong non-null = FP + FN
    assert _field_outcomes([None], ["B"]) == [1]  # guessed missing = FP only
    assert _field_outcomes(["A"], [None]) == [2]  # abstain = FN only
    assert _field_outcomes([None], [None]) == [3]  # both null = TN

    # Half correct / half wrong-non-null: micro P=R=F1=0.5. With the old
    # encoder (FP only), recall and F1 were inflated to 1.0 and 0.6667.
    gold = {"f": ["A"] * 10}
    pred = {"f": ["A"] * 5 + ["B"] * 5}
    from app.metrics import compute_field_metrics

    report = compute_field_metrics(gold, pred, samples=300)
    m = report["per_field"]["f"]
    assert m["tp"] == 5 and m["fp"] == 5 and m["fn"] == 5
    assert m["precision"] == pytest.approx(0.5)
    assert m["recall"] == pytest.approx(0.5)
    assert m["f1"] == pytest.approx(0.5)
    assert m["f1_ci"][0] <= m["f1"] <= m["f1_ci"][1]


def test_interval_method_metadata_matches_badge_labels():
    m = routing_metrics([True, False, True, False], [True, False, False, False])
    assert m["interval_method"] == {
        "precision": "wilson",
        "recall": "wilson",
        "f1": "record_bootstrap",
        "f2": "record_bootstrap",
        "accuracy": "wilson",
    }
    assert m["review_rate_interval_method"] == "wilson"
    fm = compute_field_metrics({"f": ["A", "B"]}, {"f": ["A", "X"]})
    assert fm["per_field"]["f"]["interval_method"] == {
        "precision": "wilson",
        "recall": "wilson",
        "f1": "record_bootstrap",
        "accuracy": "wilson",
    }
    assert fm["micro"]["interval_method"] == fm["per_field"]["f"]["interval_method"]
    assert fm["macro"]["interval_method"] == {
        "precision": "record_bootstrap",
        "recall": "record_bootstrap",
        "f1": "record_bootstrap",
    }


def test_degenerate_bootstrap_falls_back_to_nonzero_exact_interval():
    from app.metrics import compute_field_metrics

    gold = {"f": ["A"] * 10}
    pred = {"f": ["A"] * 10}
    report = compute_field_metrics(gold, pred, samples=50)
    ci = report["per_field"]["f"]["f1_ci"]
    assert ci[1] == pytest.approx(1.0)
    assert ci[0] < 1.0  # Clopper-Pearson fallback, not a zero-width [1, 1]
    assert ci[0] == pytest.approx(0.6915029, abs=1e-4)

    routed = routing_metrics([True] * 10, [True] * 10)
    assert routed["f1"] == pytest.approx(1.0)
    assert routed["f1_ci"][0] < 1.0 and routed["f1_ci"][1] == pytest.approx(1.0)
    assert routed["f2_ci"][0] < 1.0 and routed["f2_ci"][1] == pytest.approx(1.0)
