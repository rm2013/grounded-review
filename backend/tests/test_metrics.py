import math

import pytest

from app.metrics import (
    compute_field_metrics,
    determinism_share,
    f1_score,
    fbeta_score,
    field_confusion,
    format_metric,
    metrics_from_counts,
    never_route_baseline,
    precision_recall_curve,
    routing_metrics,
    safe_div,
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
