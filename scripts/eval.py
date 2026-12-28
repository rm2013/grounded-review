#!/usr/bin/env python3
"""Evaluate the 300-record benchmark held-out split, before and after learning.

All reported numbers are synthetic demo results on the benchmark held-out split
(110 records, 770 field slots). The 40-record walkthrough set is not evaluated.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER, RESULTS_LABEL, SYNTHETIC_NOTE  # noqa: E402
from app.config import reports_dir  # noqa: E402
from app.core import FIELDS  # noqa: E402
from app.eval_runner import (  # noqa: E402
    evaluate_active,
    evaluate_baseline,
    evaluate_system,
    load_golden,
)
from app.extractors.mock import MockExtractor  # noqa: E402
from app.metrics import (  # noqa: E402
    format_metric,
    format_metric_with_ci,
    format_percent_with_ci,
)
from app.rule_learning import load_golden_data  # noqa: E402
from app.rules_engine import enabled_rules, load_registry  # noqa: E402


def _m(value, ci=None):
    return format_metric_with_ci(value, ci)


def _pct(value, ci=None):
    return format_percent_with_ci(value, ci)


def _fmt_ci(ci):
    if not ci:
        return "undefined"
    return f"[{ci[0]:.4f}, {ci[1]:.4f}]"


def print_summary(summary: dict, heading: str) -> None:
    print("")
    print(f"=== {heading} ===")
    print(
        f"Dataset: {summary.get('dataset', 'benchmark')} | evaluation set: {summary['split']} split - "
        f"{summary['n_records']} records, {summary['field_slots']} field slots"
    )
    print(f"{RESULTS_LABEL} - benchmark held-out split only")
    if summary.get("threshold") is not None:
        print(
            f"R4 confidence threshold used for this summary: {float(summary['threshold']):.2f} "
            "(baseline default 0.80; active threshold selected on the benchmark learning split)"
        )
    print(
        "Intervals: Wilson 95% (Clopper-Pearson exact fallback) for every proportion - routing "
        "precision/recall/accuracy, review rate, silent-error rates, per-field precision/recall, "
        "rule precision/coverage, format-drift coverage, determinism share and rule-resolved accuracy. "
        "Seeded record-level bootstrap 95% (1,000 resamples, seed 20260214) for F1, F2 and macro "
        "averages (point-inclusive; exact component fallback if degenerate)."
    )
    print("")
    print("Level 1 - Field extraction (strict match; wrong non-null = FP and FN)")
    header = (
        f"{'Field':<34} {'TP':>3} {'FP':>3} {'FN':>3} {'TN':>3} "
        f"{'Precision [Wilson]':>26} {'Recall [Wilson]':>26} {'F1 [bootstrap]':>26}"
    )
    print(header)
    print("-" * len(header))
    fm = summary["field_metrics"]
    for field in FIELDS:
        m = fm["per_field"][field]
        print(
            f"{field:<34} {m['tp']:>3} {m['fp']:>3} {m['fn']:>3} {m['tn']:>3} "
            f"{_m(m['precision'], m.get('precision_ci')):>26} "
            f"{_m(m['recall'], m.get('recall_ci')):>26} "
            f"{_m(m['f1'], m.get('f1_ci')):>26}"
        )
    mic = fm["micro"]
    mac = fm["macro"]
    print("-" * len(header))
    print(
        f"{'MICRO (pooled field slots)':<34} {mic['tp']:>3} {mic['fp']:>3} {mic['fn']:>3} {mic['tn']:>3} "
        f"{_m(mic['precision'], mic.get('precision_ci')):>26} "
        f"{_m(mic['recall'], mic.get('recall_ci')):>26} "
        f"{_m(mic['f1'], mic.get('f1_ci')):>26}"
    )
    print(
        f"{'MACRO (mean of defined fields)':<34} {'':>3} {'':>3} {'':>3} {'':>3} "
        f"{_m(mac['precision'], mac.get('precision_ci')):>26} "
        f"{_m(mac['recall'], mac.get('recall_ci')):>26} "
        f"{_m(mac['f1'], mac.get('f1_ci')):>26}"
    )
    notes = []
    for name in ("precision", "recall", "f1"):
        excluded = mac.get("excluded", {}).get(name) or []
        if excluded:
            notes.append(f"{name}: excluded {len(excluded)} undefined field(s) [{', '.join(excluded)}]")
    if notes:
        print("Macro note: " + "; ".join(notes))
    else:
        print("Macro note: all 7 fields defined for precision, recall and F1; none excluded.")
    print(
        f"Micro field accuracy ((TP+TN)/all {summary['field_slots']} field slots): "
        f"{_m(mic['accuracy'], mic.get('accuracy_ci'))} ({mic['tp'] + mic['tn']} correct)"
    )

    r = summary["routing"]
    nr = summary["never_route_baseline"]
    print("")
    print("Level 2 - Routing (positive gold = needs_review; predicted positive = sent to human_review)")
    h2 = (
        f"{'System':<24} {'TP':>3} {'FP':>3} {'FN':>3} {'TN':>3} "
        f"{'Precision [Wilson]':>26} {'Recall [Wilson]':>26} {'F1 [bootstrap]':>24} "
        f"{'F2 [bootstrap]':>24} {'Accuracy [Wilson]':>26}"
    )
    print(h2)
    print("-" * len(h2))
    for label, m in (("Current system", r), ("Never-route baseline", nr)):
        print(
            f"{label:<24} {m['tp']:>3} {m['fp']:>3} {m['fn']:>3} {m['tn']:>3} "
            f"{_m(m['precision'], m.get('precision_ci')):>26} "
            f"{_m(m['recall'], m.get('recall_ci')):>26} "
            f"{_m(m['f1'], m.get('f1_ci')):>24} "
            f"{_m(m['f2'], m.get('f2_ci')):>24} "
            f"{_m(m['accuracy'], m.get('accuracy_ci')):>26}"
        )
    print(
        f"Review rate: {r.get('review_count', r['tp'] + r['fp'])} of {r['total']} held-out records "
        f"({_pct(r.get('review_rate'), r.get('review_rate_ci'))}) - share of records sent to human review."
    )
    print("")
    print("Routing confusion matrix (current system):")
    print(f"  Actual problem & routed          (TP): {r['tp']}")
    print(f"  Actual clean   & routed          (FP): {r['fp']}")
    print(f"  Actual problem & auto-accepted   (FN): {r['fn']}")
    print(f"  Actual clean   & auto-accepted   (TN): {r['tn']}")
    print("")
    print(
        "Accuracy paradox: the never-route baseline catches 0 problem records "
        f"(recall {format_metric(nr['recall'])}) yet scores accuracy "
        f"{format_metric(nr['accuracy'])} on n={nr['total']} held-out records; "
        f"the current system scores accuracy {format_metric(r['accuracy'])}. "
        "Accuracy alone rewards predicting 'clean' and must not replace recall/F2."
    )

    se = summary["silent_errors"]
    print("")
    print(
        f"SILENT ERRORS (headline): {se['count']} of {se['heldout_records']} held-out records "
        f"({_pct(se['rate'], se.get('rate_ci'))}) - auto-accepted with >= 1 wrong value"
        + (f" - {', '.join(se['record_ids'])}" if se["record_ids"] else "")
    )
    print(
        f"  Secondary rate among auto-accepted: {se['count']} of {se['auto_accepted']} "
        f"({_pct(se.get('rate_among_auto_accepted'), se.get('rate_among_auto_accepted_ci'))}). "
        "This can fall merely because the auto-accepted denominator grew; it is not the headline."
    )

    det = summary["determinism"]
    print(
        f"Determinism share: {det['resolved_by_rule']} / {det['total_fields']} fields resolved by promoted rules "
        f"({_pct(det.get('share'), det.get('share_ci'))}); model-resolved {det['resolved_by_model']}; "
        f"rule-resolved accuracy: {_m(det.get('rule_resolved_accuracy'), det.get('rule_resolved_accuracy_ci'))} "
        f"({det['rule_fields_correct']}/{det['resolved_by_rule']})"
    )

    drift = summary.get("format_drift") or {}
    if drift.get("targeted_slots", 0) > 0:
        print(
            f"Format drift slice (held-out, {drift['record_count']} records, "
            f"{drift['rule_count']} promoted extraction rules): "
            f"rule coverage under drift = {drift['resolved_by_promoted_rule']}/{drift['targeted_slots']} "
            f"({_pct(drift.get('rule_coverage_under_drift'), drift.get('rule_coverage_under_drift_ci'))}; "
            f"Wilson 95%); "
            f"routed to review={drift['records_routed_to_review']}; fell back to model={drift['records_fell_back_to_model']}"
        )
        for pr in drift.get("per_rule", []):
            print(
                f"  {pr['rule_id']} ({pr['field']}): fires={pr['fires']}, correct={pr['correct']}, "
                f"slots={pr['slots']}, coverage={format_metric(pr.get('coverage'))} "
                f"[Wilson approx {_fmt_ci(pr.get('wilson_ci'))}]"
            )
        for ex in drift.get("examples", []):
            fields = ", ".join(
                f"{field}: extracted={info['raw']!r}->{info['normalized']!r} gold={info['gold']!r} origin={info['origin']}"
                for field, info in ex.get("fields", {}).items()
            )
            print(
                f"  Example {ex['record_id']} route={ex['route']} fired={ex['rule_ids_fired']}: {fields}"
            )
    else:
        print("Format drift slice: no promoted extraction rules are active in this summary.")

    residual = summary.get("residual") or {}
    if residual.get("record_count", 0) > 0:
        print(
            f"Residual slice (errors no rule can catch): {residual['record_count']} held-out records; "
            f"routed={residual['routed_to_review']}; silent_errors={residual['silent_errors']} "
            f"- {', '.join(residual.get('silent_error_record_ids', []))}"
        )
    r6_drift = summary.get("r6_format_drift") or {}
    if r6_drift.get("record_count", 0) > 0:
        print(
            f"R6 format-drift slice ('Note N' instead of 'Footnote N'): {r6_drift['record_count']} held-out records; "
            f"detected_by_r6={r6_drift.get('detected_by_r6', 0)}; missed_by_r6={r6_drift.get('missed_by_r6', 0)}; "
            f"silent_errors={r6_drift['silent_errors']} - R6 targets the synthetic 'Footnote N - ...' format."
        )


def main() -> None:
    print(BANNER)
    print(RESULTS_LABEL + " - " + SYNTHETIC_NOTE)
    golden = load_golden_data()
    split = golden.get("split", {})
    learning = split.get("learning", [])
    heldout = split.get("heldout", [])
    print(
        f"Benchmark split: {len(learning)} learning records (scripted synthetic-reviewer corrections only); "
        f"{len(heldout)} held-out records (all gates and all reported numbers)."
    )
    print(
        "The 40-record walkthrough set (28 learning + 12 held-out) is disjoint and is used only by "
        "the Walkthrough and Review queue pages."
    )

    before = evaluate_baseline()
    after = evaluate_active()
    print_summary(before, "BEFORE learning loop - reproducible baseline (mock-v1, no promoted rules)")
    print_summary(after, "AFTER learning loop - live active state (mock config + enabled promoted rules)")

    active_rules = enabled_rules(load_registry())
    if any(r.get("id") == "R6" for r in active_rules):
        records = load_golden("heldout")
        no_r6 = evaluate_system(
            MockExtractor.active(),
            [r for r in active_rules if r.get("id") != "R6"],
            records,
            include_intervals=False,
        )
        print("")
        print(
            "R6 validator effect on routing (held-out; synthetic demo results). "
            "R6 targets the synthetic 'Footnote N - ...' format; the r6_format_drift slice is missed."
        )
        print(
            f"  Without R6: precision={format_metric(no_r6['routing']['precision'])} "
            f"recall={format_metric(no_r6['routing']['recall'])} "
            f"TP={no_r6['routing']['tp']} FP={no_r6['routing']['fp']} FN={no_r6['routing']['fn']}"
        )
        print(
            f"  With R6:    precision={format_metric(after['routing']['precision'])} "
            f"recall={format_metric(after['routing']['recall'])} "
            f"TP={after['routing']['tp']} FP={after['routing']['fp']} FN={after['routing']['fn']}"
        )

    report_path = reports_dir() / "learn_latest.json"
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        live_note = (
            "live state was applied with --reset"
            if report.get("live_state_overwritten")
            else "live state was NOT overwritten by that run; use `make learn RESET=1` to apply"
        )
        print("")
        print(f"Latest learn report: {report_path} (generated {report.get('generated_at')}; {live_note}).")
    else:
        print("")
        print("No learn report yet. Run `make learn` to evaluate candidates on the held-out split.")


if __name__ == "__main__":
    main()
