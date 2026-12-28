#!/usr/bin/env python3
"""Run the learning loop: soft extractor candidates and deterministic rule promotion."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER, RESULTS_LABEL, SYNTHETIC_NOTE  # noqa: E402
from app.learning import run_learning  # noqa: E402
from app.metrics import format_metric, format_percent  # noqa: E402


def _m(value):
    return format_metric(value)


def _pct(value):
    return format_percent(value)


def print_report(report: dict) -> None:
    print("")
    print(
        f"Split policy: corrections and candidate rules come only from the learning split "
        f"({report['learning_split']['count']} records). Every gate and reported number below uses the "
        f"held-out split ({report['heldout_split']['count']} records, "
        f"{report['final']['field_slots']} field slots)."
    )
    print(f"Cluster threshold: {report['cluster_threshold']} | min rule precision: {report['min_rule_precision']:.2f} | min support: {report['min_rule_support']} fires")

    print("")
    print("=== Part 1 - Soft extractor candidates (held-out evaluation) ===")
    header = f"{'Candidate':<40} {'Micro-F1 before':>17} {'Micro-F1 after':>16} {'Route recall before':>21} {'Route recall after':>20} {'Decision':<10}"
    print(header)
    print("-" * len(header))
    for item in report["soft"]["candidates"]:
        print(
            f"{item['proposal_id']:<40} {_m(item['before']['micro_f1']):>17} {_m(item['after']['micro_f1']):>16} "
            f"{_m(item['before']['routing_recall']):>21} {_m(item['after']['routing_recall']):>20} {item['decision'].upper():<10}"
        )
        print(f"  -> {item['reason']}")

    print("")
    print("=== Part 2 - Rule promotion clusters (learning-set corrections only) ===")
    for cluster in report["rules"]["clusters"]:
        print(
            f"  {cluster['field']} / \"{cluster['pattern']}\": {cluster['count']} corrections "
            f"(threshold {cluster['threshold']}) -> {'candidate generated' if cluster['eligible'] else 'below threshold'}"
        )

    print("")
    print("=== Part 3 - Rule promotion candidates (gates on held-out) ===")
    print("For a rejected candidate, the candidate columns show what would happen if it were promoted; it is NOT applied.")
    h = (
        f"{'Rule':<7} {'Field':<32} {'Fires':>5} {'Correct':>7} {'Rule prec':>9} {'Coverage':>8} "
        f"{'Micro-F1 before->candidate':>28} {'Route recall before->candidate':>31} {'Determinism before->candidate':>31} {'Decision':<9}"
    )
    print(h)
    print("-" * len(h))
    for item in report["rules"]["candidates"]:
        ev = item.get("evidence") or {}
        rm = ev.get("heldout_split") or {}
        le = ev.get("learning_split") or {}
        before = ev.get("before") or {}
        after = ev.get("after") or {}
        print(
            f"{item['id']:<7} {item['field']:<32} {rm.get('fires', 0):>5} {rm.get('correct', 0):>7} "
            f"{_m(rm.get('precision')):>9} {_m(rm.get('coverage')):>8} "
            f"{(str(_m(before.get('micro_f1'))) + ' -> ' + str(_m(after.get('micro_f1')))):>28} "
            f"{(str(_m(before.get('routing_recall'))) + ' -> ' + str(_m(after.get('routing_recall')))):>31} "
            f"{(str(_m(before.get('determinism_share'))) + ' -> ' + str(_m(after.get('determinism_share')))):>31} "
            f"{item['decision'].upper():<9}"
        )
        print(
            f"  -> learning-set fires={le.get('fires', 0)}, correct={le.get('correct', 0)}; "
            f"held-out fires={rm.get('fires', 0)}, correct={rm.get('correct', 0)}"
        )
        print(f"  -> {item.get('decision_reason')}")
        for check in item.get("checks", []):
            if not check.get("passed"):
                print(f"     FAILED {check['name']}: {check['detail']}")

    print("")
    print("=== Part 4 - Determinism share across learning cycles (held-out) ===")
    h4 = f"{'Cycle':<5} {'Label':<32} {'Rule fields':>11} {'Model fields':>12} {'Determinism share':>18} {'Rule-resolved accuracy':>23} {'Micro-F1':>9} {'Route recall':>12}"
    print(h4)
    print("-" * len(h4))
    for cycle in report["rules"]["registry"]["cycles"]:
        print(
            f"{cycle['cycle']:<5} {cycle['label']:<32} {cycle['resolved_by_rule']:>11} {cycle['resolved_by_model']:>12} "
            f"{_pct(cycle['determinism_share']):>18} {_m(cycle['rule_resolved_accuracy']):>23} "
            f"{_m(cycle['micro_f1']):>9} {_m(cycle['routing_recall']):>12}"
        )

    final = report["final"]
    print("")
    print("=== Final held-out summary after accepted changes ===")
    print(f"Micro precision / recall / F1: {_m(final['field_metrics']['micro']['precision'])} / {_m(final['field_metrics']['micro']['recall'])} / {_m(final['field_metrics']['micro']['f1'])}")
    print(f"Macro precision / recall / F1: {_m(final['field_metrics']['macro']['precision'])} / {_m(final['field_metrics']['macro']['recall'])} / {_m(final['field_metrics']['macro']['f1'])}")
    r = final["routing"]
    print(f"Routing precision / recall / F1 / F2 / accuracy: {_m(r['precision'])} / {_m(r['recall'])} / {_m(r['f1'])} / {_m(r['f2'])} / {_m(r['accuracy'])}")
    print(f"Routing confusion matrix: TP={r['tp']} FP={r['fp']} FN={r['fn']} TN={r['tn']}")
    se = final["silent_errors"]
    print(f"Silent errors (auto-accepted with >= 1 wrong value): {se['count']} of {se['auto_accepted']} ({_pct(se['rate'])})")
    det = final["determinism"]
    print(f"Determinism share: {det['resolved_by_rule']} / {det['total_fields']} ({_pct(det['share'])}); rule-resolved accuracy: {_m(det['rule_resolved_accuracy'])} ({det['rule_fields_correct']}/{det['resolved_by_rule']})")

    print("")
    print(f"Run directory: {report['run_dir']}")
    print("Learn report for the UI: reports/learn_latest.json")
    if report["live_state_overwritten"]:
        print("Live state WAS overwritten (--reset): extractor_config/mock_active.json and rules/registry.json now match this run.")
    else:
        print("Live state was NOT overwritten (no --reset). Re-run `make learn RESET=1` to apply the accepted mock config and promoted rules.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Learn from the synthetic learning split and gate on the held-out split.")
    parser.add_argument("--reset", action="store_true", help="overwrite live mock_active.json and rules/registry.json")
    args = parser.parse_args()
    print(BANNER)
    print(RESULTS_LABEL + " - " + SYNTHETIC_NOTE)
    report = run_learning(reset=args.reset)
    print_report(report)


if __name__ == "__main__":
    main()
