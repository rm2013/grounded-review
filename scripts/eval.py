#!/usr/bin/env python3
"""Evaluate the held-out split and print field + routing metrics before/after learning."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER, RESULTS_LABEL, SYNTHETIC_NOTE  # noqa: E402
from app.config import reports_dir  # noqa: E402
from app.core import FIELDS  # noqa: E402
from app.eval_runner import evaluate_active, evaluate_baseline  # noqa: E402
from app.metrics import format_metric, format_percent  # noqa: E402
from app.rule_learning import load_golden_data  # noqa: E402


def _metric(value):
    return format_metric(value)


def _pct(value):
    return format_percent(value)


def print_summary(summary: dict, heading: str) -> None:
    print("")
    print(f"=== {heading} ===")
    print(
        f"Evaluation set: {summary['split']} split - {summary['n_records']} records, "
        f"{summary['field_slots']} field slots"
    )
    fm = summary["field_metrics"]
    print(f"{RESULTS_LABEL} - held-out split only")
    print("")
    print("Level 1 - Field extraction (strict match; wrong non-null = FP and FN)")
    header = f"{'Field':<34} {'TP':>3} {'FP':>3} {'FN':>3} {'TN':>3} {'Precision':>10} {'Recall':>10} {'F1':>10}"
    print(header)
    print("-" * len(header))
    for field in FIELDS:
        m = fm["per_field"][field]
        print(
            f"{field:<34} {m['tp']:>3} {m['fp']:>3} {m['fn']:>3} {m['tn']:>3} "
            f"{_metric(m['precision']):>10} {_metric(m['recall']):>10} {_metric(m['f1']):>10}"
        )
    mic = fm["micro"]
    print("-" * len(header))
    print(
        f"{'MICRO (pooled counts)':<34} {mic['tp']:>3} {mic['fp']:>3} {mic['fn']:>3} {mic['tn']:>3} "
        f"{_metric(mic['precision']):>10} {_metric(mic['recall']):>10} {_metric(mic['f1']):>10}"
    )
    mac = fm["macro"]
    print(
        f"{'MACRO (mean of defined fields)':<34} {'':>3} {'':>3} {'':>3} {'':>3} "
        f"{_metric(mac['precision']):>10} {_metric(mac['recall']):>10} {_metric(mac['f1']):>10}"
    )
    notes = []
    for name in ("precision", "recall", "f1"):
        excluded = mac["excluded"].get(name) or []
        if excluded:
            notes.append(f"{name}: excluded {len(excluded)} undefined field(s) [{', '.join(excluded)}]")
    if notes:
        print("Macro note: " + "; ".join(notes))
    else:
        print("Macro note: all 7 fields defined for precision, recall and F1; none excluded.")
    print(
        f"Micro field accuracy ((TP+TN)/all {mic['tp'] + mic['fp'] + mic['fn'] + mic['tn']} slots): "
        f"{_metric(mic['accuracy'])} ({mic['tp'] + mic['tn']} correct)"
    )

    r = summary["routing"]
    nr = summary["never_route_baseline"]
    print("")
    print("Level 2 - Routing (positive gold = needs_review; predicted positive = sent to human_review)")
    h2 = f"{'System':<28} {'TP':>3} {'FP':>3} {'FN':>3} {'TN':>3} {'Precision':>10} {'Recall':>10} {'F1':>10} {'F2':>10} {'Accuracy':>10}"
    print(h2)
    print("-" * len(h2))
    print(
        f"{'Current system':<28} {r['tp']:>3} {r['fp']:>3} {r['fn']:>3} {r['tn']:>3} "
        f"{_metric(r['precision']):>10} {_metric(r['recall']):>10} {_metric(r['f1']):>10} "
        f"{_metric(r['f2']):>10} {_metric(r['accuracy']):>10}"
    )
    print(
        f"{'Never-route baseline':<28} {nr['tp']:>3} {nr['fp']:>3} {nr['fn']:>3} {nr['tn']:>3} "
        f"{_metric(nr['precision']):>10} {_metric(nr['recall']):>10} {_metric(nr['f1']):>10} "
        f"{_metric(nr['f2']):>10} {_metric(nr['accuracy']):>10}"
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
        f"(recall {_metric(nr['recall'])}) yet scores accuracy {_metric(nr['accuracy'])}; "
        f"the current system scores accuracy {_metric(r['accuracy'])}. "
        "Accuracy alone rewards predicting 'clean' and must not replace recall/F2."
    )
    se = summary["silent_errors"]
    print("")
    print(
        f"Silent errors (auto-accepted records with >= 1 wrong value): {se['count']} "
        f"of {se['auto_accepted']} auto-accepted records ({_pct(se['rate'])})"
        + (f" - {', '.join(se['record_ids'])}" if se["record_ids"] else "")
    )
    det = summary["determinism"]
    print(
        f"Determinism share: {det['resolved_by_rule']} / {det['total_fields']} fields resolved by promoted rules "
        f"({_pct(det['share'])}); model-resolved {det['resolved_by_model']}; "
        f"rule-resolved accuracy: {_metric(det['rule_resolved_accuracy'])} "
        f"({det['rule_fields_correct']}/{det['resolved_by_rule']})"
    )


def main() -> None:
    print(BANNER)
    print(RESULTS_LABEL + " - " + SYNTHETIC_NOTE)
    golden = load_golden_data()
    heldout = golden.get("split", {}).get("heldout", [])
    learning = golden.get("split", {}).get("learning", [])
    print(
        f"Split: {len(learning)} learning records (corrections/candidates only); "
        f"{len(heldout)} held-out records (all gates and all reported numbers)."
    )

    before = evaluate_baseline()
    after = evaluate_active()
    print_summary(before, "BEFORE learning loop - reproducible baseline (mock-v1, no promoted rules)")
    print_summary(after, "AFTER learning loop - live active state (mock config + enabled promoted rules)")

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
