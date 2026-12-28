#!/usr/bin/env python3
"""Run the learning loop on the 300-record benchmark.

Corrections and candidates come only from the benchmark learning split
(scripted synthetic reviewer). Every gate and reported number uses the
benchmark held-out split. `make learn` writes a run directory and the UI
report; only `make learn RESET=1` overwrites live state.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER, RESULTS_LABEL, SYNTHETIC_NOTE  # noqa: E402
from app.learning import run_learning  # noqa: E402
from app.metrics import (  # noqa: E402
    format_metric,
    format_metric_with_ci,
    format_percent,
    format_percent_with_ci,
)


def _m(value, ci=None):
    return format_metric_with_ci(value, ci)


def _pct(value, ci=None):
    return format_percent_with_ci(value, ci)


def print_report(report: dict) -> None:
    print("")
    print(
        f"Dataset: benchmark | learning split: {report['learning_split']['count']} records "
        f"(scripted synthetic-reviewer corrections only) | held-out split: "
        f"{report['heldout_split']['count']} records, {report['final']['field_slots']} field slots. "
        "Every gate and reported number below uses the held-out split."
    )
    print(
        "The 40-record walkthrough set is disjoint and is used only by the Walkthrough and Review queue pages."
    )
    print(
        f"Cluster threshold: {report['cluster_threshold']} | min rule precision: "
        f"{report['min_rule_precision']:.2f} | min support: {report['min_rule_support']} held-out fires"
    )
    print(
        "Intervals: Wilson 95% (Clopper-Pearson exact fallback) for every proportion - routing "
        "precision/recall/accuracy, review rate, silent-error rates, per-field precision/recall, "
        "rule precision/coverage, format-drift coverage, determinism share and rule-resolved accuracy. "
        "Seeded record-level bootstrap 95% (1,000 resamples, seed 20260214) for F1, F2 and macro "
        "averages (point-inclusive; exact component fallback if degenerate)."
    )

    print("")
    print("=== Part 1 - Soft extractor candidates (benchmark held-out) ===")
    header = (
        f"{'Candidate':<40} {'Micro-F1 before':>26} {'Micro-F1 after':>26} "
        f"{'Route recall before':>26} {'Route recall after':>26} {'Decision':<10}"
    )
    print(header)
    print("-" * len(header))
    for item in report["soft"]["candidates"]:
        print(
            f"{item['proposal_id']:<40} "
            f"{_m(item['before']['micro_f1'], item['before'].get('micro_f1_ci')):>26} "
            f"{_m(item['after']['micro_f1'], item['after'].get('micro_f1_ci')):>26} "
            f"{_m(item['before']['routing_recall'], item['before'].get('routing_recall_ci')):>26} "
            f"{_m(item['after']['routing_recall'], item['after'].get('routing_recall_ci')):>26} "
            f"{item['decision'].upper():<10}"
        )
        print(f"  -> {item['reason']}")

    print("")
    print("=== Part 2 - Rule promotion clusters (benchmark learning corrections only) ===")
    for cluster in report["rules"]["clusters"]:
        print(
            f"  {cluster['field']} / \"{cluster['pattern']}\": {cluster['count']} corrections "
            f"(threshold {cluster['threshold']}) -> {'candidate generated' if cluster['eligible'] else 'below threshold'}"
        )

    print("")
    print("=== Part 3 - Rule promotion candidates and R6 validator (gates on benchmark held-out) ===")
    print(
        "For a rejected candidate, before->candidate columns show what would happen if it were applied; "
        "it is NOT applied."
    )
    h = (
        f"{'Rule':<7} {'Field / validator':<40} {'Fires':>5} {'Correct':>7} "
        f"{'Precision [Wilson]':>26} {'Coverage [Wilson]':>26} {'Decision':<9}"
    )
    print(h)
    print("-" * len(h))
    for item in report["rules"]["candidates"]:
        ev = item.get("evidence") or {}
        rm = ev.get("heldout_split") or {}
        field_label = item.get("field") or str(item.get("validator") or "record-level validator")
        print(
            f"{item['id']:<7} {field_label:<40} {rm.get('fires', 0):>5} {rm.get('correct', 0):>7} "
            f"{_m(rm.get('precision'), rm.get('precision_ci')):>26} "
            f"{_m(rm.get('coverage'), rm.get('coverage_ci')):>26} {item['decision'].upper():<9}"
        )
        before = ev.get("before") or {}
        after = ev.get("after") or {}
        print(
            f"  -> micro-F1 {_m(before.get('micro_f1'), before.get('micro_f1_ci'))} -> "
            f"{_m(after.get('micro_f1'), after.get('micro_f1_ci'))}; "
            f"routing precision [Wilson] {_m(before.get('routing_precision'), before.get('routing_precision_ci'))} -> "
            f"{_m(after.get('routing_precision'), after.get('routing_precision_ci'))}; "
            f"routing recall [Wilson] {_m(before.get('routing_recall'), before.get('routing_recall_ci'))} -> "
            f"{_m(after.get('routing_recall'), after.get('routing_recall_ci'))}"
        )
        learning_ev = ev.get("learning_split") or {}
        print(
            f"  -> learning-set fires={learning_ev.get('fires', 0)}, "
            f"correct={learning_ev.get('correct', 0)}; held-out fires={rm.get('fires', 0)}, "
            f"correct={rm.get('correct', 0)}"
        )
        print(f"  -> {item.get('decision_reason')}")
        for check in item.get("checks", []):
            if not check.get("passed"):
                print(f"     FAILED {check['name']}: {check['detail']}")
        marginal = ev.get("marginal") or {}
        print(
            f"  -> marginal (if applied): micro-F1 delta={marginal.get('micro_f1_delta')}, "
            f"routing precision delta={marginal.get('routing_precision_delta')}, "
            f"routing recall delta={marginal.get('routing_recall_delta')}, "
            f"determinism share delta={marginal.get('determinism_share_delta')}, "
            f"rule-resolved fields delta={marginal.get('resolved_by_rule_delta')}"
        )
        if ev.get("marginal_note"):
            print(f"     {ev['marginal_note']}")
        if ev.get("support_records_note"):
            print(f"  -> {ev['support_records_note']}")
        if ev.get("guard_records_note"):
            print(f"  -> {ev['guard_records_note']}")
        if item.get("kind") == "validator":
            new_clean = ev.get("newly_routed_clean") or []
            print(
                f"  -> newly routed clean records (false-positive budget): {len(new_clean)} "
                f"{[r['record_id'] for r in new_clean]}"
            )

    print("")
    selection = report.get("threshold_selection") or {}
    print(
        f"R4 confidence threshold selection: selected {float(report.get('selected_r4_threshold', 0.0)):.2f} "
        f"on the {selection.get('split', 'learning')} split; baseline/default "
        f"{float(report.get('confidence_threshold', 0.0)):.2f}; criterion: {selection.get('criterion')}"
    )
    print(f"  {selection.get('note')}")
    criteria = selection.get("criteria") or {}
    for key in ("max_f2", "min_review_rate_recall_090"):
        item = criteria.get(key)
        if not item:
            continue
        row = item.get("selected_row") or {}
        extra = (
            f"; recall constraint >= {float(item.get('min_recall', 0.9)):.2f}"
            + ("" if item.get("feasible", True) else " (not feasible; fell back to max recall)")
            if key == "min_review_rate_recall_090"
            else ""
        )
        print(
            f"  criterion {key} ({item.get('label')}{extra}): selects {float(item.get('selected_threshold', 0.0)):.2f} "
            f"- precision={format_metric(row.get('precision'))} recall={format_metric(row.get('recall'))} "
            f"F2={format_metric(row.get('f2'))} review_rate={format_percent(row.get('review_rate'))}"
            + (" [active]" if item.get("selected") else "")
        )
    frontier = selection.get("learning_frontier") or []
    if frontier:
        print("  Learning-split efficient frontier:")
        for point in frontier:
            thresholds = ", ".join(f"{float(t):.2f}" for t in point.get("thresholds", [point.get("threshold")]))
            print(
                f"    thresholds {thresholds}: precision={format_metric(point.get('precision'))} "
                f"recall={format_metric(point.get('recall'))} F2={format_metric(point.get('f2'))} "
                f"review_rate={format_percent(point.get('review_rate'))}"
            )
    else:
        print("  Learning-split efficient frontier: (none)")
    print("")
    print("=== Part 4 - Determinism share across learning cycles (benchmark held-out) ===")
    h4 = (
        f"{'Cycle':<5} {'Label':<32} {'Rule fields':>11} {'Model fields':>12} "
        f"{'Determinism share [Wilson]':>32} {'Rule-resolved accuracy [Wilson]':>36} "
        f"{'Micro-F1 [boot]':>27} {'Route recall [Wilson]':>27}"
    )
    print(h4)
    print("-" * len(h4))
    for cycle in report["rules"]["registry"]["cycles"]:
        print(
            f"{cycle['cycle']:<5} {cycle['label']:<32} {cycle['resolved_by_rule']:>11} "
            f"{cycle['resolved_by_model']:>12} "
            f"{_pct(cycle.get('determinism_share'), cycle.get('determinism_share_ci')):>32} "
            f"{_m(cycle.get('rule_resolved_accuracy'), cycle.get('rule_resolved_accuracy_ci')):>36} "
            f"{_m(cycle.get('micro_f1'), cycle.get('micro_f1_ci')):>27} "
            f"{_m(cycle.get('routing_recall'), cycle.get('routing_recall_ci')):>27}"
        )

    final = report["final"]
    print("")
    print("=== Final benchmark held-out summary after accepted changes ===")
    print(
        f"R4 confidence threshold: {float(final.get('threshold', 0.0)):.2f} "
        f"(selected on the learning split; baseline {float(report.get('confidence_threshold', 0.0)):.2f})"
    )
    fm = final["field_metrics"]
    print(
        f"Micro precision / recall / F1: "
        f"{_m(fm['micro']['precision'], fm['micro'].get('precision_ci'))} / "
        f"{_m(fm['micro']['recall'], fm['micro'].get('recall_ci'))} / "
        f"{_m(fm['micro']['f1'], fm['micro'].get('f1_ci'))}"
    )
    print(
        f"Macro precision / recall / F1: "
        f"{_m(fm['macro']['precision'], fm['macro'].get('precision_ci'))} / "
        f"{_m(fm['macro']['recall'], fm['macro'].get('recall_ci'))} / "
        f"{_m(fm['macro']['f1'], fm['macro'].get('f1_ci'))}"
    )
    r = final["routing"]
    print(
        f"Routing precision [Wilson] / recall [Wilson] / F1 [boot] / F2 [boot] / accuracy [Wilson]: "
        f"{_m(r['precision'], r.get('precision_ci'))} / {_m(r['recall'], r.get('recall_ci'))} / "
        f"{_m(r['f1'], r.get('f1_ci'))} / {_m(r['f2'], r.get('f2_ci'))} / "
        f"{_m(r['accuracy'], r.get('accuracy_ci'))}"
    )
    print(f"Routing confusion matrix: TP={r['tp']} FP={r['fp']} FN={r['fn']} TN={r['tn']}")
    se = final["silent_errors"]
    print(
        f"SILENT ERRORS (headline): {se['count']} of {se['heldout_records']} held-out records "
        f"({_pct(se['rate'], se.get('rate_ci'))})"
    )
    print(
        f"  Secondary: {se['count']} of {se['auto_accepted']} auto-accepted records "
        f"({_pct(se.get('rate_among_auto_accepted'), se.get('rate_among_auto_accepted_ci'))}); "
        "this can fall merely because the auto-accepted denominator grew."
    )
    det = final["determinism"]
    print(
        f"Determinism share: {det['resolved_by_rule']} / {det['total_fields']} "
        f"({_pct(det.get('share'), det.get('share_ci'))}); model-resolved {det['resolved_by_model']}; "
        f"rule-resolved accuracy: {_m(det.get('rule_resolved_accuracy'), det.get('rule_resolved_accuracy_ci'))} "
        f"({det['rule_fields_correct']}/{det['resolved_by_rule']}); interval method: {det.get('interval_method')}"
    )
    drift = final.get("format_drift") or {}
    if drift.get("targeted_slots", 0) > 0:
        print(
            f"Format drift: rule coverage under drift = {drift['resolved_by_promoted_rule']}/{drift['targeted_slots']} "
            f"({_pct(drift.get('rule_coverage_under_drift'), drift.get('rule_coverage_under_drift_ci'))}); "
            f"routed to review={drift['records_routed_to_review']}; fell back to model={drift['records_fell_back_to_model']}"
        )

    print("")
    print(f"Run directory: {report['run_dir']}")
    print("Learn report for the UI: reports/learn_latest.json")
    if report["live_state_overwritten"]:
        print(
            "Live state WAS overwritten (--reset): extractor_config/mock_active.json and rules/registry.json now match this run."
        )
    else:
        print(
            "Live state was NOT overwritten (no --reset). Re-run `make learn RESET=1` to apply the accepted mock config and promoted rules."
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Learn from the benchmark learning split and gate on the benchmark held-out split."
    )
    parser.add_argument(
        "--reset", action="store_true", help="overwrite live mock_active.json and rules/registry.json"
    )
    parser.add_argument(
        "--threshold-criterion",
        choices=("max_f2", "min_review_rate_recall_090"),
        default=None,
        help=(
            "R4 threshold selection criterion on the learning split (default: "
            "R4_THRESHOLD_CRITERION env var or max_f2)"
        ),
    )
    args = parser.parse_args()
    print(BANNER)
    print(RESULTS_LABEL + " - " + SYNTHETIC_NOTE)
    report = run_learning(reset=args.reset, threshold_criterion=args.threshold_criterion)
    print_report(report)


if __name__ == "__main__":
    main()
