"""Learning-loop orchestrator: soft candidates plus rule promotion.

The reproducible baseline is always the committed mock baseline with no
promoted rules. A run writes a timestamped directory under runs/ and the
UI-facing reports/learn_latest.json. Live state is overwritten only when
reset=True (the --reset CLI flag).
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.banner import BANNER, RESULTS_LABEL
from app.config import (
    configured_confidence_threshold,
    mock_active_path,
    mock_baseline_path,
    prompts_dir,
    r6_fp_budget,
    r6_min_heldout_flags,
    r6_min_routing_precision,
    reports_dir,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
    rules_registry_path,
    runs_dir,
)
from app.eval_runner import evaluate_system, load_golden
from app.extractors.mock import DEFAULT_CONFIG, MockExtractor
from app.rule_learning import (
    apply_llm_few_shots,
    apply_soft_proposals,
    cluster_corrections,
    evaluate_r6_detection,
    evaluate_r6_promotion,
    evaluate_rule,
    evaluate_rule_promotion,
    evaluate_soft_candidate,
    generate_candidate_rule,
    load_corrections,
    load_soft_proposals,
    make_r6_rule,
    select_r4_threshold,
)

ROOT = Path(__file__).resolve().parents[2]


def _compact(summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "split": summary["split"],
        "n_records": summary["n_records"],
        "field_slots": summary["field_slots"],
        "field_metrics": summary["field_metrics"],
        "routing": summary["routing"],
        "never_route_baseline": summary["never_route_baseline"],
        "threshold": summary.get("threshold"),
        "silent_errors": summary["silent_errors"],
        "determinism": summary["determinism"],
        "format_drift": summary.get("format_drift"),
        "residual": summary.get("residual"),
        "r6_format_drift": summary.get("r6_format_drift"),
    }


def _marginal(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    def delta(key: str):
        b, a = before.get(key), after.get(key)
        if b is None or a is None:
            return None
        return a - b

    return {
        "micro_f1_delta": delta("micro_f1"),
        "routing_precision_delta": delta("routing_precision"),
        "routing_recall_delta": delta("routing_recall"),
        "determinism_share_delta": delta("determinism_share"),
        "resolved_by_rule_delta": delta("resolved_by_rule"),
        "rule_resolved_accuracy_delta": delta("rule_resolved_accuracy"),
    }


def _marginal_note(
    rule: dict[str, Any],
    marginal: dict[str, Any],
    accepted_proposals: list[dict[str, Any]],
) -> str | None:
    f1_delta = marginal.get("micro_f1_delta")
    if f1_delta is None or abs(f1_delta) > 1e-12:
        return None
    field = rule.get("field")
    for proposal in accepted_proposals:
        change = proposal.get("mock_change") or {}
        if change.get("field") == field:
            return (
                f"Marginal F1 gain is 0 because accepted soft mapping "
                f"'{proposal.get('proposal_id')}' already captured {field}; this rule shifts "
                f"the same fields from model provenance to deterministic rule provenance "
                f"(determinism share +{marginal.get('determinism_share_delta', 0.0) * 100:.2f} pp)."
            )
    return "Marginal F1 gain on the held-out split is 0 for this candidate."


def _timestamp(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _run_directory(now: datetime | None = None) -> Path:
    base = runs_dir() / f"learn-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') if now is None else now.strftime('%Y%m%dT%H%M%SZ')}"
    candidate = base
    counter = 1
    while candidate.exists():
        candidate = Path(str(base) + f"-{counter}")
        counter += 1
    return candidate


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_learning(
    *,
    reset: bool = False,
    now: datetime | None = None,
    run_dir: Path | None = None,
    threshold_criterion: str | None = None,
) -> dict[str, Any]:
    """Run the reproducible learning loop and return the learn report."""
    timestamp = _timestamp(now)
    heldout = load_golden("heldout")
    learning = load_golden("learning")
    corrections = load_corrections()
    learning_ids = {r["record_id"] for r in learning}
    if any(c.get("record_id") not in learning_ids for c in corrections):
        raise ValueError("All corrections must come from the learning split")

    baseline_config = (
        json.loads(mock_baseline_path().read_text(encoding="utf-8"))
        if mock_baseline_path().exists()
        else json.loads(json.dumps(DEFAULT_CONFIG))
    )
    # R4 threshold for candidate gates stays at the configured baseline (0.80).
    # The threshold itself is selected later, on the learning split only, and
    # applied to the final held-out report.
    learning_threshold = configured_confidence_threshold()
    baseline_summary = evaluate_system(
        MockExtractor(baseline_config), [], heldout, threshold=learning_threshold
    )

    # ----- Soft extractor candidates --------------------------------------
    proposals = load_soft_proposals()
    soft_runs: list[dict[str, Any]] = []
    accepted_proposals: list[dict[str, Any]] = []
    for proposal in proposals:
        candidate_config = apply_soft_proposals(baseline_config, [proposal])
        cand_summary = evaluate_system(
            MockExtractor(candidate_config), [], heldout, threshold=learning_threshold
        )
        decision = evaluate_soft_candidate(proposal, baseline_summary, cand_summary)
        decision["candidate_config_version"] = candidate_config.get("version")
        soft_runs.append(decision)
        if decision["accepted"]:
            accepted_proposals.append(proposal)

    active_config = apply_soft_proposals(baseline_config, accepted_proposals)
    after_soft_summary = evaluate_system(
        MockExtractor(active_config), [], heldout, threshold=learning_threshold
    )

    # Render accepted few-shot examples into the next versioned Claude prompt.
    # This does not call the Claude API; the optional extractor reads the latest
    # prompt version when EXTRACTOR=claude.
    llm_prompt_version = "llm_extract_v1.md"
    llm_prompt_text: str | None = None
    v1_prompt_path = prompts_dir() / "llm_extract_v1.md"
    if accepted_proposals and v1_prompt_path.exists():
        llm_prompt_version = "llm_extract_v2.md"
        llm_prompt_text = apply_llm_few_shots(
            v1_prompt_path.read_text(encoding="utf-8"), accepted_proposals
        )

    # ----- Rule promotion candidates ---------------------------------------
    threshold = rule_cluster_threshold()
    clusters = cluster_corrections(corrections, threshold)
    eligible_clusters = [c for c in clusters if c.get("eligible")]
    min_precision = rule_min_precision()
    min_support = rule_min_support()

    rules_baseline_summary = after_soft_summary
    current_summary = rules_baseline_summary
    promoted_rules: list[dict[str, Any]] = []
    registry_rules: list[dict[str, Any]] = []
    rule_decisions: list[dict[str, Any]] = []
    cycles: list[dict[str, Any]] = [
        {
            "cycle": 0,
            "label": "Baseline (no promoted rules)",
            "candidate_id": None,
            "decision": "baseline",
            "micro_f1": current_summary["field_metrics"]["micro"]["f1"],
            "micro_f1_ci": current_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": current_summary["routing"]["recall"],
            "routing_recall_ci": current_summary["routing"].get("recall_ci"),
            "resolved_by_rule": current_summary["determinism"]["resolved_by_rule"],
            "resolved_by_model": current_summary["determinism"]["resolved_by_model"],
            "total_fields": current_summary["determinism"]["total_fields"],
            "determinism_share": current_summary["determinism"]["share"],
            "determinism_share_ci": current_summary["determinism"].get("share_ci"),
            "determinism_percentage": current_summary["determinism"]["percentage"],
            "rule_resolved_accuracy": current_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": current_summary["determinism"].get("rule_resolved_accuracy_ci"),
            "interval_method": "wilson",
        }
    ]

    mock_after_soft = MockExtractor(active_config)
    for index, cluster in enumerate(eligible_clusters, start=1):
        rule = generate_candidate_rule(cluster, f"DR-{index:03d}")
        learning_eval = evaluate_rule(
            rule,
            learning,
            mock_after_soft,
            base_rules=promoted_rules,
            threshold=learning_threshold,
        )
        heldout_eval = evaluate_rule(
            rule,
            heldout,
            mock_after_soft,
            base_rules=promoted_rules,
            threshold=learning_threshold,
        )
        candidate_summary = evaluate_system(
            mock_after_soft,
            promoted_rules + [rule],
            heldout,
            threshold=learning_threshold,
        )
        promotion = evaluate_rule_promotion(
            rule,
            current_summary,
            candidate_summary,
            heldout_eval,
            min_precision=min_precision,
            min_support=min_support,
            learning_eval=learning_eval,
        )

        rule_record = json.loads(json.dumps(rule))
        rule_record["status"] = "promoted" if promotion["promoted"] else "rejected"
        rule_record["enabled"] = bool(promotion["promoted"])
        rule_record["decision"] = promotion["decision"]
        rule_record["decision_reason"] = promotion["reason"]
        rule_record["blocking_checks"] = promotion["blocking_checks"]
        rule_record["checks"] = promotion["checks"]
        rule_record["rollback_command"] = f"make rule-rollback RULE={rule_record['id']}"
        marginal = _marginal(promotion["before"], promotion["after"])
        marginal_note = _marginal_note(rule_record, marginal, accepted_proposals)
        fired_heldout = {e["record_id"] for e in heldout_eval.get("evidence", [])}
        support_records = [
            r["record_id"]
            for r in heldout
            if r.get("generation_purpose") == "support"
            and rule_record["id"] in (r.get("support_for") or [])
        ]
        guard_records = [
            {
                "record_id": r["record_id"],
                "title": r["title"],
                "guard_for": r.get("guard_for"),
                "rule_fired": r["record_id"] in fired_heldout,
                "gold_needs_review": bool(r.get("needs_review")),
            }
            for r in heldout
            if r.get("guard_for") == rule_record["id"]
        ]
        rule_record["evidence"] = {
            "learning_split": learning_eval,
            "heldout_split": heldout_eval,
            "regressions": promotion["regressions"],
            "before": promotion["before"],
            "after": promotion["after"],
            "marginal": marginal,
            "marginal_note": marginal_note,
            "support_records": support_records,
            "support_records_note": (
                f"Held-out support records generated specifically to meet min support: {len(support_records)}"
                + (
                    f" ({support_records[0]} .. {support_records[-1]})"
                    if support_records
                    else ""
                )
                + "."
                if support_records
                else "Not generated from support records."
            ),
            "guard_records": guard_records,
            "guard_records_note": (
                f"Guard records: {len(guard_records)} (rule fired on {sum(1 for g in guard_records if g['rule_fired'])})."
                if guard_records
                else "No guard records for this candidate."
            ),
        }
        rule_record["evaluated_at"] = timestamp
        rule_record["history"] = [
            {
                "event": "promoted" if promotion["promoted"] else "rejected",
                "at": timestamp,
                "registry_version": 1,
            }
        ]
        registry_rules.append(rule_record)
        rule_decisions.append(rule_record)

        if promotion["promoted"]:
            promoted_rules.append(rule_record)
            current_summary = candidate_summary

        cycles.append(
            {
                "cycle": index,
                "label": f"{rule_record['id']} {rule_record['decision']}",
                "candidate_id": rule_record["id"],
                "decision": rule_record["decision"],
                "micro_f1": current_summary["field_metrics"]["micro"]["f1"],
                "micro_f1_ci": current_summary["field_metrics"]["micro"].get("f1_ci"),
                "routing_recall": current_summary["routing"]["recall"],
                "routing_recall_ci": current_summary["routing"].get("recall_ci"),
                "resolved_by_rule": current_summary["determinism"]["resolved_by_rule"],
                "resolved_by_model": current_summary["determinism"]["resolved_by_model"],
                "total_fields": current_summary["determinism"]["total_fields"],
                "determinism_share": current_summary["determinism"]["share"],
                "determinism_share_ci": current_summary["determinism"].get("share_ci"),
                "determinism_percentage": current_summary["determinism"]["percentage"],
                "rule_resolved_accuracy": current_summary["determinism"]["rule_resolved_accuracy"],
                "rule_resolved_accuracy_ci": current_summary["determinism"].get("rule_resolved_accuracy_ci"),
                "interval_method": "wilson",
            }
        )

    # ----- R6 validator candidate: footnote-modified values -----------------
    r6_rule = make_r6_rule()
    r6_learning_eval = evaluate_r6_detection(learning)
    r6_heldout_eval = evaluate_r6_detection(heldout)
    r6_eval_rule = dict(r6_rule, status="promoted", enabled=True)
    r6_candidate_summary = evaluate_system(
        mock_after_soft,
        promoted_rules + [r6_eval_rule],
        heldout,
        threshold=learning_threshold,
    )
    r6_promotion = evaluate_r6_promotion(
        r6_rule,
        current_summary,
        r6_candidate_summary,
        r6_heldout_eval,
        min_routing_precision=r6_min_routing_precision(),
        fp_budget=r6_fp_budget(),
        learning_eval=r6_learning_eval,
    )
    r6_record = json.loads(json.dumps(r6_rule))
    r6_record["status"] = "promoted" if r6_promotion["promoted"] else "rejected"
    r6_record["enabled"] = bool(r6_promotion["promoted"])
    r6_record["decision"] = r6_promotion["decision"]
    r6_record["decision_reason"] = r6_promotion["reason"]
    r6_record["blocking_checks"] = r6_promotion["blocking_checks"]
    r6_record["checks"] = r6_promotion["checks"]
    r6_record["rollback_command"] = "make rule-rollback RULE=R6"
    r6_marginal = _marginal(r6_promotion["before"], r6_promotion["after"])
    r6_fired = {e["record_id"] for e in r6_heldout_eval.get("evidence", [])}
    r6_guard_records = [
        {
            "record_id": r["record_id"],
            "title": r["title"],
            "guard_for": r.get("guard_for"),
            "rule_fired": r["record_id"] in r6_fired,
            "gold_needs_review": bool(r.get("needs_review")),
        }
        for r in heldout
        if r.get("guard_for") == "R6"
    ]
    r6_record["evidence"] = {
        "learning_split": r6_learning_eval,
        "heldout_split": r6_heldout_eval,
        "regressions": r6_promotion["regressions"],
        "newly_routed_clean": r6_promotion["newly_routed_clean"],
        "before": r6_promotion["before"],
        "after": r6_promotion["after"],
        "marginal": r6_marginal,
        "marginal_note": (
            "R6 is a routing validator: micro-F1 is unchanged; its marginal effect is on routing "
            "recall/precision and newly routed clean records."
        ),
        "support_records": [],
        "support_records_note": (
            "R6 is a validator candidate, not generated from held-out support records; its held-out "
            "flags come from synthetic Footnote format cases."
        ),
        "guard_records": r6_guard_records,
        "guard_records_note": (
            f"Guard records: {len(r6_guard_records)} benign numeric footnotes "
            f"(R6 fired on {sum(1 for g in r6_guard_records if g['rule_fired'])}; these are the "
            "declared false positives counted against the FP budget)."
        ),
    }
    r6_record["evaluated_at"] = timestamp
    r6_record["history"] = [
        {
            "event": "promoted" if r6_promotion["promoted"] else "rejected",
            "at": timestamp,
            "registry_version": 1,
        }
    ]
    registry_rules.append(r6_record)
    rule_decisions.append(r6_record)
    if r6_promotion["promoted"]:
        promoted_rules.append(r6_record)
        current_summary = r6_candidate_summary
    cycles.append(
        {
            "cycle": len(cycles),
            "label": f"R6 {r6_record['decision']} (validator)",
            "candidate_id": "R6",
            "decision": r6_record["decision"],
            "micro_f1": current_summary["field_metrics"]["micro"]["f1"],
            "micro_f1_ci": current_summary["field_metrics"]["micro"].get("f1_ci"),
            "routing_recall": current_summary["routing"]["recall"],
            "routing_recall_ci": current_summary["routing"].get("recall_ci"),
            "resolved_by_rule": current_summary["determinism"]["resolved_by_rule"],
            "resolved_by_model": current_summary["determinism"]["resolved_by_model"],
            "total_fields": current_summary["determinism"]["total_fields"],
            "determinism_share": current_summary["determinism"]["share"],
            "determinism_share_ci": current_summary["determinism"].get("share_ci"),
            "determinism_percentage": current_summary["determinism"]["percentage"],
            "rule_resolved_accuracy": current_summary["determinism"]["rule_resolved_accuracy"],
            "rule_resolved_accuracy_ci": current_summary["determinism"].get("rule_resolved_accuracy_ci"),
            "interval_method": "wilson",
        }
    )

    # ----- Select the R4 threshold on the learning split only --------------
    threshold_selection = select_r4_threshold(
        learning,
        mock_after_soft,
        promoted_rules,
        default_threshold=learning_threshold,
        criterion=threshold_criterion,
    )
    selected_threshold = float(threshold_selection["selected_threshold"])
    final_summary = evaluate_system(
        mock_after_soft, promoted_rules, heldout, threshold=selected_threshold
    )
    # The last cycle reflects the final active state at the selected threshold.
    if cycles:
        cycles[-1].update(
            {
                "micro_f1": final_summary["field_metrics"]["micro"]["f1"],
                "micro_f1_ci": final_summary["field_metrics"]["micro"].get("f1_ci"),
                "routing_recall": final_summary["routing"]["recall"],
                "routing_recall_ci": final_summary["routing"].get("recall_ci"),
                "resolved_by_rule": final_summary["determinism"]["resolved_by_rule"],
                "resolved_by_model": final_summary["determinism"]["resolved_by_model"],
                "total_fields": final_summary["determinism"]["total_fields"],
                "determinism_share": final_summary["determinism"]["share"],
                "determinism_share_ci": final_summary["determinism"].get("share_ci"),
                "determinism_percentage": final_summary["determinism"]["percentage"],
                "rule_resolved_accuracy": final_summary["determinism"]["rule_resolved_accuracy"],
                "rule_resolved_accuracy_ci": final_summary["determinism"].get("rule_resolved_accuracy_ci"),
                "interval_method": "wilson",
                "selected_r4_threshold": selected_threshold,
            }
        )

    registry = {
        "registry_version": 1,
        "ruleset_label": "rules-v1",
        "generated_at": timestamp,
        "cluster_threshold": threshold,
        "min_rule_precision": min_precision,
        "min_rule_support": min_support,
        "r6_min_routing_precision": r6_min_routing_precision(),
        "r6_fp_budget": r6_fp_budget(),
        "selected_r4_threshold": selected_threshold,
        "default_r4_threshold": learning_threshold,
        "threshold_selection": threshold_selection,
        "evaluation_split": "heldout",
        "rules": registry_rules,
        "cycles": cycles,
        "history": [
            {
                "event": "learning_run",
                "at": timestamp,
                "promoted": [r["id"] for r in registry_rules if r["status"] == "promoted"],
                "rejected": [r["id"] for r in registry_rules if r["status"] == "rejected"],
            }
        ],
    }

    # ----- Write run artifacts --------------------------------------------
    target_dir = run_dir or _run_directory(now)
    target_dir.mkdir(parents=True, exist_ok=True)
    _write_json(target_dir / "mock_active.json", active_config)
    _write_json(target_dir / "registry.json", registry)
    if llm_prompt_text is not None:
        (target_dir / llm_prompt_version).write_text(llm_prompt_text, encoding="utf-8")

    report: dict[str, Any] = {
        "synthetic": True,
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "generated_at": timestamp,
        "extractor": "mock",
        "dataset": "benchmark",
        "dataset_note": (
            "All gates and reported numbers use the 300-record benchmark held-out split. "
            "The 40-record walkthrough set is disjoint and never feeds corrections or promotion."
        ),
        "learning_split": {"count": len(learning), "record_ids": [r["record_id"] for r in learning]},
        "heldout_split": {"count": len(heldout), "record_ids": [r["record_id"] for r in heldout]},
        "cluster_threshold": threshold,
        "min_rule_precision": min_precision,
        "min_rule_support": min_support,
        "r6_gate": {
            "min_heldout_flags": r6_min_heldout_flags(),
            "min_routing_precision": r6_min_routing_precision(),
            "false_positive_budget": r6_fp_budget(),
        },
        "confidence_threshold": learning_threshold,
        "selected_r4_threshold": selected_threshold,
        "threshold_selection": threshold_selection,
        "baseline": _compact(baseline_summary),
        "soft": {
            "candidates": soft_runs,
            "accepted_ids": [p["proposal_id"] for p in accepted_proposals],
            "after_summary": _compact(after_soft_summary),
            "active_config_version": active_config.get("version"),
        },
        "rules": {
            "clusters": [
                {
                    "field": c["field"],
                    "pattern": c["pattern"],
                    "count": c["count"],
                    "eligible": c["eligible"],
                    "threshold": c["threshold"],
                    "correction_ids": [e.get("correction_id") for e in c["examples"]],
                }
                for c in clusters
            ],
            "baseline_summary": _compact(rules_baseline_summary),
            "candidates": rule_decisions,
            "promoted_ids": [r["id"] for r in registry_rules if r["status"] == "promoted"],
            "rejected_ids": [r["id"] for r in registry_rules if r["status"] == "rejected"],
            "registry": registry,
        },
        "final": _compact(final_summary),
        "llm_prompt": {
            "version": llm_prompt_version,
            "accepted_few_shots": [p["proposal_id"] for p in accepted_proposals],
            "rendered": llm_prompt_text is not None,
        },
        "run_dir": str(target_dir.relative_to(ROOT)) if target_dir.is_relative_to(ROOT) else str(target_dir),
        "live_state_overwritten": bool(reset),
    }

    _write_json(target_dir / "learn_report.json", report)
    reports_dir().mkdir(parents=True, exist_ok=True)
    _write_json(reports_dir() / "learn_latest.json", report)

    if reset:
        active_path = mock_active_path()
        active_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target_dir / "mock_active.json", active_path)
        registry_path = rules_registry_path()
        registry_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(target_dir / "registry.json", registry_path)
        if llm_prompt_text is not None:
            (prompts_dir() / llm_prompt_version).write_text(llm_prompt_text, encoding="utf-8")

    return report
