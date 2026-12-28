import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import app.learning as learning_module
from app.config import mock_baseline_path, rule_min_support
from app.core import FIELDS
from app.eval_runner import evaluate_baseline, evaluate_system, load_golden
from app.extractors.mock import MockExtractor
from app.metrics import determinism_share
from app.models import ExtractedField, ExtractionResult, SourceSpan
from app.rule_learning import (
    apply_soft_proposals,
    choose_r4_threshold_row,
    cluster_corrections,
    evaluate_r6_promotion,
    evaluate_rule_promotion,
    evaluate_soft_candidate,
    generate_candidate_rule,
    load_corrections,
    load_soft_proposals,
    select_r4_threshold,
)
from app.rules_engine import (
    apply_rules_to_extraction,
    enabled_rules,
    save_registry,
    set_rule_enabled,
)

ROOT = Path(__file__).resolve().parents[2]
HELDOUT = load_golden("heldout", dataset="benchmark")
LEARNING = load_golden("learning", dataset="benchmark")
BASE_CONFIG = json.loads(mock_baseline_path().read_text())
PROPOSALS = {p["proposal_id"]: p for p in load_soft_proposals()}


@pytest.fixture(scope="module")
def learned(tmp_path_factory):
    """Run the benchmark learning loop once for all read-only tests in this module."""
    base = tmp_path_factory.mktemp("learned")
    prompts = base / "prompts"
    prompts.mkdir()
    (prompts / "llm_extract_v1.md").write_text(
        (ROOT / "prompts" / "llm_extract_v1.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    mp = pytest.MonkeyPatch()
    mp.setattr(learning_module, "reports_dir", lambda: base / "reports")
    mp.setattr(learning_module, "prompts_dir", lambda: prompts)
    report = learning_module.run_learning(
        reset=False,
        run_dir=base / "run",
        now=datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc),
    )
    mp.undo()
    return report


def _rules_by_id(report):
    return {c["id"]: c for c in report["rules"]["candidates"]}


def _isolated_run(tmp_path, monkeypatch, *, reset=False):
    monkeypatch.setattr(learning_module, "runs_dir", lambda: tmp_path / "runs")
    monkeypatch.setattr(learning_module, "reports_dir", lambda: tmp_path / "reports")
    prompts = tmp_path / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    if not (prompts / "llm_extract_v1.md").exists():
        (prompts / "llm_extract_v1.md").write_text(
            (ROOT / "prompts" / "llm_extract_v1.md").read_text(encoding="utf-8"), encoding="utf-8"
        )
    monkeypatch.setattr(learning_module, "prompts_dir", lambda: prompts)
    monkeypatch.setattr(learning_module, "mock_active_path", lambda: tmp_path / "live" / "mock_active.json")
    monkeypatch.setattr(learning_module, "rules_registry_path", lambda: tmp_path / "live" / "registry.json")
    return learning_module.run_learning(reset=reset)


# ---------------------------------------------------------------------------
# Corpus, split and clustering
# ---------------------------------------------------------------------------


def test_benchmark_split_is_300_with_110_heldout():
    assert len(HELDOUT) + len(LEARNING) == 300
    assert len(LEARNING) == 190
    assert len(HELDOUT) == 110
    assert all(r["dataset"] == "benchmark" for r in HELDOUT + LEARNING)
    assert not ({r["record_id"] for r in HELDOUT} & {r["record_id"] for r in LEARNING})


def test_walkthrough_40_set_is_disjoint_from_benchmark():
    walk = load_golden(dataset="walkthrough")
    bench = load_golden(dataset="benchmark")
    assert len(walk) == 40
    assert {r["record_id"] for r in walk}.isdisjoint({r["record_id"] for r in bench})
    assert {r["document"] for r in walk}.isdisjoint({r["document"] for r in bench})


def test_corrections_come_only_from_benchmark_learning_split_and_are_scripted():
    learning_ids = {r["record_id"] for r in LEARNING}
    heldout_ids = {r["record_id"] for r in HELDOUT}
    corrections = load_corrections()
    assert corrections
    assert all(c["record_id"] in learning_ids for c in corrections)
    assert not any(c["record_id"] in heldout_ids for c in corrections)
    assert all(c["reviewer"] == "synthetic-reviewer" for c in corrections)
    assert all(c["scripted"] is True for c in corrections)
    assert all(c["origin"] == "scripted_synthetic_reviewer" for c in corrections)


def test_cluster_threshold_is_configurable_and_grouped_by_field_and_pattern():
    corrections = load_corrections()[:3]  # facility_amount / made available ...
    below = cluster_corrections(corrections[:2], min_count=3)
    assert len(below) == 1 and below[0]["count"] == 2 and below[0]["eligible"] is False
    at = cluster_corrections(corrections, min_count=3)
    assert len(at) == 1 and at[0]["count"] == 3 and at[0]["eligible"] is True
    at_two = cluster_corrections(corrections[:2], min_count=2)
    assert at_two[0]["eligible"] is True

    mixed = corrections[:2] + [dict(corrections[0], correction_id="X", field="governing_law")]
    clusters = cluster_corrections(mixed, min_count=3)
    assert {c["field"] for c in clusters} == {"facility_amount", "governing_law"}
    assert all(c["eligible"] is False for c in clusters)


def test_generate_regex_candidate_has_id_description_and_rollback():
    cluster = cluster_corrections(load_corrections(), min_count=3)[0]
    rule = generate_candidate_rule(cluster, "DR-001")
    assert rule["id"] == "DR-001"
    assert rule["version"] == 1
    assert rule["kind"] == "regex"
    assert rule["field"] == "facility_amount"
    assert "(?P<value>" in rule["pattern"]
    assert "made available in the principal amount of" in rule["description"]
    assert rule["rollback_command"] == "make rule-rollback RULE=DR-001"
    assert rule["origin"]["cluster_count"] == 6
    assert len(rule["origin"]["correction_ids"]) == 6


def test_generate_lookup_and_normalization_candidates_and_apply_them():
    lookup_rule = {
        "id": "DR-LOOK", "version": 1, "kind": "lookup", "field": "currency",
        "lookup": {"US$": "USD"}, "enabled": True, "status": "promoted",
    }
    extraction = ExtractionResult(
        extractor="mock", extractor_version="test",
        fields={
            "currency": ExtractedField(
                value="US$", confidence=0.96,
                source_span=SourceSpan(quote="Currency: US$", section="S"),
            )
        },
    )
    out = apply_rules_to_extraction(extraction, "Currency: US$", [lookup_rule])
    assert out.fields["currency"].value == "USD"
    assert out.fields["currency"].provenance.origin == "rule"
    assert out.fields["currency"].provenance.rule_id == "DR-LOOK"

    norm_rule = {
        "id": "DR-NORM", "version": 1, "kind": "normalization", "field": "maturity_date",
        "regex": r"^(\d{2})/(\d{2})/(\d{4})$", "replacement": r"\3-\2-\1",
        "enabled": True, "status": "promoted",
    }
    extraction2 = ExtractionResult(
        extractor="mock", extractor_version="test",
        fields={
            "maturity_date": ExtractedField(
                value="30/09/2030", confidence=0.96,
                source_span=SourceSpan(quote="Maturity Date: 30/09/2030", section="S"),
            )
        },
    )
    out2 = apply_rules_to_extraction(extraction2, "Maturity Date: 30/09/2030", [norm_rule])
    assert out2.fields["maturity_date"].value == "2030-09-30"
    assert out2.fields["maturity_date"].provenance.rule_id == "DR-NORM"

    lookup_cluster = {
        "field": "currency", "pattern": "US dollars", "count": 3, "threshold": 3,
        "candidate_kind": "lookup",
        "examples": [{"before": "US dollars", "after": "USD", "correction_id": "C1"}],
    }
    lookup = generate_candidate_rule(lookup_cluster, "DR-L")
    assert lookup["kind"] == "lookup" and lookup["lookup"] == {"US dollars": "USD"}
    norm_cluster = {
        "field": "maturity_date", "pattern": "DD/MM/YYYY", "count": 3, "threshold": 3,
        "candidate_kind": "normalization", "regex": r"^(\d{2})/(\d{2})/(\d{4})$",
        "replacement": r"\3-\2-\1", "examples": [],
    }
    norm = generate_candidate_rule(norm_cluster, "DR-N")
    assert norm["kind"] == "normalization" and norm["regex"].startswith("^")


# ---------------------------------------------------------------------------
# Rule promotion gates
# ---------------------------------------------------------------------------


def test_good_rule_is_promoted_with_support_and_rollback_command(learned):
    good = _rules_by_id(learned)["DR-001"]
    ev = good["evidence"]["heldout_split"]
    assert good["status"] == "promoted"
    assert good["enabled"] is True
    assert good["rollback_command"] == "make rule-rollback RULE=DR-001"
    assert ev["fires"] == 14
    assert ev["correct"] == 14
    assert ev["precision"] == pytest.approx(1.0)
    assert ev["precision_ci"][0] > 0.7
    assert good["blocking_checks"] == []
    support_check = next(c for c in good["checks"] if c["name"] == "insufficient_support")
    assert support_check["passed"] is True
    assert support_check["sample_size"] == 14


def test_bad_rule_looks_good_on_learning_set_but_fails_heldout_gate(learned):
    bad = _rules_by_id(learned)["DR-002"]
    learning_ev = bad["evidence"]["learning_split"]
    held = bad["evidence"]["heldout_split"]
    assert bad["status"] == "rejected" and bad["enabled"] is False
    # Perfect on every learning-set fire; the trap exists only in held-out data.
    assert learning_ev["fires"] == 5
    assert learning_ev["correct"] == 5
    assert learning_ev["precision"] == pytest.approx(1.0)
    # Fails held-out precision and regresses the three guard records.
    assert held["fires"] == 12
    assert held["correct"] == 9
    assert held["precision"] == pytest.approx(0.75)
    assert "rule_precision" in bad["blocking_checks"]
    assert "no_previously_correct_record_regresses" in bad["blocking_checks"]
    assert "insufficient_support" not in bad["blocking_checks"]  # 12 >= 10
    assert [r["record_id"] for r in bad["evidence"]["regressions"]] == [
        "bench_h_original_guard_001", "bench_h_original_guard_002", "bench_h_original_guard_003"
    ]


def test_support_only_candidate_is_rejected_with_distinct_insufficient_support_reason(learned):
    support_only = _rules_by_id(learned)["DR-005"]
    ev = support_only["evidence"]["heldout_split"]
    assert support_only["field"] == "maturity_date"
    assert ev["fires"] == 5
    assert ev["correct"] == 5
    assert ev["precision"] == pytest.approx(1.0)
    assert support_only["blocking_checks"] == ["insufficient_support"]
    assert "insufficient support" in support_only["decision_reason"]
    assert support_only["status"] == "rejected"
    check = next(c for c in support_only["checks"] if c["name"] == "insufficient_support")
    assert check["passed"] is False
    assert check["sample_size"] == 5
    assert check["required"] == 10
    # It passed every other gate.
    assert all(c["passed"] for c in support_only["checks"] if c["name"] != "insufficient_support")


def test_min_support_default_is_ten():
    assert rule_min_support() == 10


def test_min_support_gate_can_block_an_otherwise_precise_rule(learned):
    good = _rules_by_id(learned)["DR-001"]
    active_config = apply_soft_proposals(BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]])
    extractor = MockExtractor(active_config)
    base_summary = evaluate_system(extractor, [], HELDOUT)
    candidate_summary = evaluate_system(extractor, [good], HELDOUT)
    decision = evaluate_rule_promotion(
        good,
        base_summary,
        candidate_summary,
        good["evidence"]["heldout_split"],
        min_precision=0.98,
        min_support=15,  # DR-001 has 14 held-out fires
    )
    assert decision["promoted"] is False
    assert decision["blocking_checks"] == ["insufficient_support"]
    assert "insufficient support" in decision["reason"]


def test_rule_promotion_gate_checks_are_independent():
    base = {
        "field_metrics": {"micro": {"f1": 0.8}},
        "routing": {"recall": 0.8, "precision": 0.8, "tp": 2, "fn": 0, "total": 10},
        "n_records": 10,
        "determinism": {"share": 0.0, "resolved_by_rule": 0, "rule_resolved_accuracy": None},
        "records": {
            "r1": {
                "title": "R1", "record_correct": True, "route": "auto_accept", "needs_review": False,
                "predicted_values": {f: "ok" for f in FIELDS},
                "gold_values": {f: "ok" for f in FIELDS},
            }
        },
    }
    rule = {"id": "DR-X", "field": "facility_amount", "proposal_id": "x"}
    rule_eval = {"fires": 5, "correct": 5, "precision": 1.0, "coverage": 0.5, "evidence": []}

    cand_recall = copy.deepcopy(base)
    cand_recall["routing"].update({"recall": 0.7, "precision": 0.7})
    cand_recall["field_metrics"]["micro"]["f1"] = 0.85
    d = evaluate_rule_promotion(rule, base, cand_recall, rule_eval, min_precision=0.98, min_support=5)
    assert d["blocking_checks"] == ["routing_recall_not_dropped"]

    cand_reg = copy.deepcopy(base)
    cand_reg["field_metrics"]["micro"]["f1"] = 0.9
    cand_reg["records"]["r1"]["record_correct"] = False
    cand_reg["records"]["r1"]["predicted_values"]["facility_amount"] = "wrong"
    d2 = evaluate_rule_promotion(rule, base, cand_reg, rule_eval, min_precision=0.98, min_support=5)
    assert d2["blocking_checks"] == ["no_previously_correct_record_regresses"]

    low_p = dict(rule_eval, precision=0.9)
    d3 = evaluate_rule_promotion(rule, base, copy.deepcopy(base), low_p, min_precision=0.98, min_support=5)
    assert d3["blocking_checks"] == ["rule_precision"]


# ---------------------------------------------------------------------------
# Soft candidate gates
# ---------------------------------------------------------------------------


def _summary(f1, route_recall, records=None):
    return {
        "field_metrics": {"micro": {"f1": f1, "precision": f1, "recall": f1}},
        "routing": {"recall": route_recall},
        "determinism": {"share": 0.0, "resolved_by_rule": 0, "rule_resolved_accuracy": None},
        "records": records or {},
    }


def test_soft_gate_blocks_each_condition_independently():
    proposal = {"proposal_id": "p"}
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.79, 0.5))
    assert d["blocking_checks"] == ["micro_f1_not_dropped"]
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.8, 0.49))
    assert d["blocking_checks"] == ["routing_recall_not_dropped"]
    base_records = {
        "r": {
            "title": "R", "record_correct": True,
            "predicted_values": {f: "ok" for f in FIELDS},
            "gold_values": {f: "ok" for f in FIELDS},
            "route": "auto_accept",
        }
    }
    cand_records = copy.deepcopy(base_records)
    cand_records["r"]["record_correct"] = False
    cand_records["r"]["predicted_values"]["facility_amount"] = "wrong"
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5, base_records), _summary(0.8, 0.5, cand_records))
    assert d["blocking_checks"] == ["no_previously_correct_record_regresses"]
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.81, 0.5))
    assert d["accepted"] is True and d["blocking_checks"] == []


def test_soft_candidates_actual_accept_and_reject(learned):
    soft = {c["proposal_id"]: c for c in learned["soft"]["candidates"]}
    good = soft["soft_accept_applicable_rate"]
    bad = soft["soft_reject_original_principal_amount"]
    assert good["accepted"] is True and good["blocking_checks"] == []
    assert good["after"]["micro_f1"] > good["before"]["micro_f1"]
    assert bad["accepted"] is False
    # Net micro-F1 still rises (fixes 9, breaks 3), so only the regression gate blocks it.
    assert bad["blocking_checks"] == ["no_previously_correct_record_regresses"]
    assert bad["after"]["micro_f1"] > bad["before"]["micro_f1"]
    assert bad["regressions"][0]["record_id"] == "bench_h_original_guard_001"
    assert learned["llm_prompt"]["version"] == "llm_extract_v2.md"
    assert learned["llm_prompt"]["accepted_few_shots"] == ["soft_accept_applicable_rate"]


# ---------------------------------------------------------------------------
# R6 validator
# ---------------------------------------------------------------------------


def test_r6_validator_is_promoted_with_its_own_gate_and_raises_routing_recall(learned):
    r6 = _rules_by_id(learned)["R6"]
    ev = r6["evidence"]
    checks = {c["name"]: c for c in r6["checks"]}
    assert r6["status"] == "promoted" and r6["enabled"] is True
    assert r6["rollback_command"] == "make rule-rollback RULE=R6"
    assert r6["kind"] == "validator"
    assert ev["heldout_split"]["fires"] == 21
    assert ev["heldout_split"]["correct"] == 15
    assert ev["heldout_split"]["wrong"] == 6
    assert ev["heldout_split"]["precision"] == pytest.approx(15 / 21)
    assert checks["at_least_10_heldout_flags"]["passed"] is True
    assert checks["routing_recall_rises_or_holds"]["passed"] is True
    assert checks["routing_recall_rises_or_holds"]["before"] == pytest.approx(21 / 46)
    assert checks["routing_recall_rises_or_holds"]["after"] == pytest.approx(36 / 46)
    assert checks["routing_precision_minimum"]["passed"] is True
    assert checks["routing_precision_minimum"]["after"] == pytest.approx(36 / 66)
    assert checks["newly_routed_clean_within_budget"]["passed"] is True
    assert checks["newly_routed_clean_within_budget"]["value"] == 6
    assert checks["newly_routed_clean_within_budget"]["required"] == 8
    assert len(ev["newly_routed_clean"]) == 6
    assert all(
        r["record_id"].startswith("bench_h_benign_footnote_") for r in ev["newly_routed_clean"]
    )


def test_r6_does_not_change_determinism_share(learned):
    cycles = learned["rules"]["registry"]["cycles"]
    assert [c["resolved_by_rule"] for c in cycles] == [0, 14, 14, 28, 42, 42, 42]
    assert [c["resolved_by_model"] for c in cycles] == [770, 756, 756, 742, 728, 728, 728]
    assert cycles[-1]["determinism_share"] == pytest.approx(cycles[-2]["determinism_share"])
    assert cycles[-1]["rule_resolved_accuracy"] == pytest.approx(1.0)
    assert cycles[0]["rule_resolved_accuracy"] is None
    assert cycles[0]["determinism_share"] == pytest.approx(0.0)
    assert cycles[-1]["routing_recall"] == pytest.approx(36 / 46)
    assert cycles[-2]["routing_recall"] == pytest.approx(21 / 46)


def test_r6_rollback_restores_lower_routing_recall_and_keeps_determinism(learned, tmp_path):
    registry = copy.deepcopy(learned["rules"]["registry"])
    registry_path = tmp_path / "registry.json"
    save_registry(registry, registry_path)
    active_config = apply_soft_proposals(BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]])
    extractor = MockExtractor(active_config)

    before = evaluate_system(extractor, enabled_rules(registry), HELDOUT)
    assert before["routing"]["recall"] == pytest.approx(36 / 46)
    assert before["determinism"]["resolved_by_rule"] == 42

    updated = set_rule_enabled(
        "R6", False, actor="test-rollback", path=registry_path, now="2026-03-01T00:00:00Z"
    )
    r6_live = next(r for r in updated["rules"] if r["id"] == "R6")
    assert r6_live["enabled"] is False
    assert r6_live["history"][-1]["event"] == "disabled"

    after = evaluate_system(extractor, enabled_rules(updated), HELDOUT)
    assert after["routing"]["recall"] == pytest.approx(21 / 46)
    assert after["routing"]["fn"] == 25
    assert after["determinism"]["resolved_by_rule"] == 42
    assert after["determinism"]["share"] == pytest.approx(42 / 770)
    rec = after["records"]["bench_h_silent_leverage_01"]
    assert rec["route"] == "auto_accept"
    assert rec["rule_ids_fired"] == []
    assert rec["silent_error"] is True


def test_extraction_rule_rollback_falls_back_to_model(learned, tmp_path):
    registry = copy.deepcopy(learned["rules"]["registry"])
    registry_path = tmp_path / "registry.json"
    save_registry(registry, registry_path)
    active_config = apply_soft_proposals(BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]])
    extractor = MockExtractor(active_config)
    updated = set_rule_enabled("DR-001", False, actor="test", path=registry_path)
    after = evaluate_system(extractor, enabled_rules(updated), HELDOUT)
    assert after["determinism"]["resolved_by_rule"] == 28
    assert after["determinism"]["share"] == pytest.approx(28 / 770)
    rec = after["records"]["bench_h_support_001"]
    assert rec["provenance"]["facility_amount"]["origin"] == "model"
    assert rec["predicted_values"]["facility_amount"] is None
    assert rec["provenance"]["governing_law"]["origin"] == "rule"
    assert rec["route"] == "human_review"


# ---------------------------------------------------------------------------
# Determinism share, silent errors, drift
# ---------------------------------------------------------------------------


def test_determinism_share_pure_function():
    d = determinism_share(42, 728)
    assert d["total_fields"] == 770
    assert d["share"] == pytest.approx(42 / 770)
    assert determinism_share(0, 0)["share"] is None


def test_silent_error_headline_uses_all_heldout_records(learned):
    base = evaluate_baseline()
    final = learned["final"]
    assert base["silent_errors"]["count"] == 25
    assert base["silent_errors"]["heldout_records"] == 110
    assert base["silent_errors"]["rate"] == pytest.approx(25 / 110)
    assert base["silent_errors"]["auto_accepted"] == 51
    assert base["silent_errors"]["rate_among_auto_accepted"] == pytest.approx(25 / 51)
    assert "denominator grew" in base["silent_errors"]["rate_among_auto_accepted_note"]
    assert final["silent_errors"]["count"] == 10
    assert final["silent_errors"]["heldout_records"] == 110
    assert final["silent_errors"]["rate"] == pytest.approx(10 / 110)
    assert final["silent_errors"]["rate_ci"][0] > 0.0
    assert final["silent_errors"]["auto_accepted"] == 44


def test_format_drift_slice_shows_promoted_rules_failing_and_model_fallback(learned):
    drift = learned["final"]["format_drift"]
    assert drift["record_count"] == 20
    assert drift["rule_count"] == 3
    assert drift["targeted_slots"] == 60
    assert drift["resolved_by_promoted_rule"] == 0
    assert drift["rule_coverage_under_drift"] == pytest.approx(0.0)
    assert drift["records_routed_to_review"] == 10
    assert drift["records_fell_back_to_model"] == 20
    for rule in drift["per_rule"]:
        assert rule["fires"] == 0
        assert rule["slots"] == 20
        assert rule["coverage"] == pytest.approx(0.0)
    examples = {e["route"]: e for e in drift["examples"]}
    assert set(examples) == {"human_review", "auto_accept"}
    unseen = examples["human_review"]
    assert unseen["record_id"].startswith("bench_h_drift_unseen_")
    assert unseen["rule_ids_fired"] == ["R1"]
    assert all(v["origin"] == "model" for v in unseen["fields"].values())
    fallback = examples["auto_accept"]
    assert fallback["record_id"].startswith("bench_h_drift_model_")
    assert fallback["rule_ids_fired"] == []
    assert all(v["origin"] == "model" for v in fallback["fields"].values())
    assert all(v["normalized"] == v["gold"] for v in fallback["fields"].values())


# ---------------------------------------------------------------------------
# Run directory / reset semantics
# ---------------------------------------------------------------------------


def test_learn_writes_run_directory_without_overwriting_live_unless_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_SAMPLES", "40")  # speed only; semantics are unchanged
    report = _isolated_run(tmp_path, monkeypatch, reset=False)
    live_active = tmp_path / "live" / "mock_active.json"
    live_registry = tmp_path / "live" / "registry.json"
    assert report["live_state_overwritten"] is False
    assert not live_active.exists()
    assert not live_registry.exists()
    run_dir = tmp_path / report["run_dir"]
    assert (run_dir / "learn_report.json").exists()
    assert (run_dir / "mock_active.json").exists()
    assert (run_dir / "registry.json").exists()
    assert (run_dir / "llm_extract_v2.md").exists()
    assert (tmp_path / "reports" / "learn_latest.json").exists()

    report2 = _isolated_run(tmp_path, monkeypatch, reset=True)
    assert report2["live_state_overwritten"] is True
    assert live_active.exists()
    assert live_registry.exists()
    assert json.loads(live_registry.read_text())["ruleset_label"] == "rules-v1"


def test_benchmark_learning_never_writes_audit_log(tmp_path, monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_SAMPLES", "20")
    audit = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(audit))
    _isolated_run(tmp_path, monkeypatch, reset=False)
    assert not audit.exists()


def test_r6_validator_rejection_checks_fp_budget_and_routing_precision():
    base = {
        "routing": {"precision": 0.5, "recall": 0.5, "tp": 1, "fn": 1, "total": 4},
        "field_metrics": {"micro": {"f1": 0.8}},
        "determinism": {"share": 0.0, "resolved_by_rule": 0, "rule_resolved_accuracy": None},
        "n_records": 4,
        "records": {
            "clean": {"title": "Clean", "route": "auto_accept", "needs_review": False},
            "problem_routed": {"title": "P1", "route": "human_review", "needs_review": True},
            "problem_silent": {"title": "P2", "route": "auto_accept", "needs_review": True},
            "clean_routed": {"title": "C2", "route": "human_review", "needs_review": False},
        },
    }
    cand = copy.deepcopy(base)
    cand["records"]["clean"]["route"] = "human_review"
    cand["records"]["problem_silent"]["route"] = "human_review"
    cand["routing"] = {"precision": 0.5, "recall": 1.0, "tp": 2, "fn": 0, "total": 4}
    cand["field_metrics"]["micro"]["f1"] = 0.8
    cand["determinism"]["share"] = 0.0
    cand["determinism"]["rule_resolved_accuracy"] = None
    rule = {"id": "R6", "proposal_id": "validator", "description": "test"}
    detection = {"fires": 10, "correct": 9, "wrong": 1}
    d = evaluate_r6_promotion(
        rule, base, cand, detection, min_routing_precision=0.5, fp_budget=0
    )
    assert d["promoted"] is False
    assert d["blocking_checks"] == ["newly_routed_clean_within_budget"]
    d2 = evaluate_r6_promotion(
        rule, base, cand, detection, min_routing_precision=0.6, fp_budget=1
    )
    assert d2["blocking_checks"] == ["routing_precision_minimum"]


def _assert_contains(container, point_key, ci_key, context):
    ci = container.get(ci_key)
    if ci is None:
        return
    point = container.get(point_key)
    assert point is not None, f"{context}: point is None but interval is {ci}"
    assert ci[0] <= point <= ci[1], f"{context}: point {point} not in [{ci[0]}, {ci[1]}]"
    assert ci[1] - ci[0] > 1e-12, f"{context}: zero-width interval {ci}"


def test_every_reported_point_estimate_lies_inside_its_interval(learned):
    for label, summary in [("baseline", learned["baseline"]), ("final", learned["final"])]:
        fm = summary["field_metrics"]
        for field, m in fm["per_field"].items():
            for metric in ("precision", "recall", "f1", "accuracy"):
                _assert_contains(m, metric, f"{metric}_ci", f"{label} field {field} {metric}")
        for metric in ("precision", "recall", "f1", "accuracy"):
            _assert_contains(fm["micro"], metric, f"{metric}_ci", f"{label} micro {metric}")
        for metric in ("precision", "recall", "f1"):
            _assert_contains(fm["macro"], metric, f"{metric}_ci", f"{label} macro {metric}")
        for metric in ("precision", "recall", "f1", "f2", "accuracy"):
            _assert_contains(summary["routing"], metric, f"{metric}_ci", f"{label} routing {metric}")
        se = summary["silent_errors"]
        for metric in ("rate", "rate_among_auto_accepted"):
            _assert_contains(se, metric, f"{metric}_ci", f"{label} silent {metric}")
        det = summary["determinism"]
        for metric in ("share", "rule_resolved_accuracy"):
            _assert_contains(det, metric, f"{metric}_ci", f"{label} determinism {metric}")
        drift = summary.get("format_drift") or {}
        if drift.get("targeted_slots", 0) > 0:
            _assert_contains(
                drift,
                "rule_coverage_under_drift",
                "rule_coverage_under_drift_ci",
                f"{label} drift coverage",
            )


def test_interval_methods_match_requirement(learned):
    final = learned["final"]
    fm = final["field_metrics"]
    # Per-field precision/recall are Wilson proportions; F1 is bootstrap.
    for m in fm["per_field"].values():
        assert m["interval_method"]["precision"] == "wilson"
        assert m["interval_method"]["recall"] == "wilson"
        assert m["interval_method"]["f1"] == "record_bootstrap"
    assert fm["micro"]["interval_method"]["precision"] == "wilson"
    assert fm["micro"]["interval_method"]["recall"] == "wilson"
    assert fm["micro"]["interval_method"]["f1"] == "record_bootstrap"
    # Rule-resolved accuracy and determinism share are proportions -> Wilson.
    det = final["determinism"]
    assert det["interval_method"] == "wilson"
    from app.metrics import wilson_interval

    assert det["share_ci"] == pytest.approx(wilson_interval(det["resolved_by_rule"], det["total_fields"]))
    assert det["rule_resolved_accuracy_ci"] == pytest.approx(
        wilson_interval(det["rule_fields_correct"], det["resolved_by_rule"])
    )
    # Routing precision/recall are Wilson; F1/F2 are bootstrap.
    routing = final["routing"]
    assert routing["precision_ci"] == pytest.approx(wilson_interval(routing["tp"], routing["tp"] + routing["fp"]))
    assert routing["recall_ci"] == pytest.approx(wilson_interval(routing["tp"], routing["tp"] + routing["fn"]))
    assert routing["f1_ci"] is not None and routing["f2_ci"] is not None


def test_residual_and_r6_format_drift_slices_remain_silent_errors(learned):
    final = learned["final"]
    residual = final["residual"]
    assert residual["record_count"] == 4
    assert residual["routed_to_review"] == 0
    assert residual["silent_errors"] == 4
    assert all(rid.startswith("bench_h_residual_") for rid in residual["silent_error_record_ids"])

    r6_drift = final["r6_format_drift"]
    assert r6_drift["record_count"] == 6
    assert r6_drift["detected_by_r6"] == 0
    assert r6_drift["missed_by_r6"] == 6
    assert r6_drift["silent_errors"] == 6
    assert all(rid.startswith("bench_h_r6_drift_") for rid in r6_drift["silent_error_record_ids"])

    # These are errors no rule can catch on the current extractor, so they are
    # part of the post-learning silent-error count (4 residual + 6 R6 drift).
    assert final["silent_errors"]["count"] == 10
    assert final["routing"]["fn"] == 10


# ---------------------------------------------------------------------------
# R4 threshold selection, marginal contribution, support/guard evidence
# ---------------------------------------------------------------------------


def test_r4_threshold_selected_on_learning_split_and_applied_to_final_eval(learned):
    assert learned["confidence_threshold"] == pytest.approx(0.8)
    assert learned["selected_r4_threshold"] == pytest.approx(0.9)
    selection = learned["threshold_selection"]
    assert selection["split"] == "learning"
    assert selection["selected_threshold"] == pytest.approx(0.9)
    assert selection["criterion"].startswith("maximize routing F2")
    assert 0.8 in selection["candidate_thresholds"]
    assert 1.0 in selection["candidate_thresholds"]
    assert "held-out split is not used" in selection["note"]
    assert "0.90 and 0.91" in selection["note"]
    assert selection["criterion_key"] == "max_f2"
    assert selection["criteria"]["max_f2"]["selected_threshold"] == pytest.approx(0.9)
    constrained = selection["criteria"]["min_review_rate_recall_090"]
    assert constrained["min_recall"] == pytest.approx(0.90)
    assert constrained["feasible"] is True
    assert constrained["selected_threshold"] == pytest.approx(0.9)
    assert selection["learning_frontier"]
    assert selection["learning_split_count"] == 190

    registry = learned["rules"]["registry"]
    assert registry["selected_r4_threshold"] == pytest.approx(0.9)
    assert registry["default_r4_threshold"] == pytest.approx(0.8)
    assert registry["threshold_selection"]["split"] == "learning"

    # Baseline (candidate gates) stays at the configured 0.80; final held-out
    # report uses the threshold selected on the learning split.
    assert learned["baseline"]["threshold"] == pytest.approx(0.8)
    assert learned["final"]["threshold"] == pytest.approx(0.9)
    assert learned["final"]["routing"]["recall"] == pytest.approx(36 / 46)
    assert learned["final"]["silent_errors"]["count"] == 10


def test_select_r4_threshold_depends_only_on_learning_records(learned):
    accepted = [
        PROPOSALS[c["proposal_id"]]
        for c in learned["soft"]["candidates"]
        if c["decision"] == "accepted"
    ]
    config = apply_soft_proposals(BASE_CONFIG, accepted)
    promoted = [c for c in learned["rules"]["candidates"] if c["status"] == "promoted"]
    selection = select_r4_threshold(LEARNING, MockExtractor(config), promoted)
    assert selection["selected_threshold"] == pytest.approx(0.9)
    assert selection["split"] == "learning"

    # The held-out split alone would pick a different threshold, showing the
    # two splits are not being mixed (the selected value comes from learning).
    heldout_selection = select_r4_threshold(HELDOUT, MockExtractor(config), promoted)
    assert heldout_selection["selected_threshold"] != pytest.approx(0.9)

    # The learning-split frontier is exposed on the selection result and is
    # computed from the learning rows only.
    assert selection["learning_frontier"][0]["thresholds"] == [0.8, 0.9]


def test_threshold_criteria_are_selectable_and_constraint_is_respected(learned):
    rows = [
        {"threshold": 0.6, "precision": 0.5, "recall": 0.80, "f2": 0.70, "review_rate": 0.10},
        {"threshold": 0.7, "precision": 0.9, "recall": 0.95, "f2": 0.94, "review_rate": 0.60},
        {"threshold": 0.8, "precision": 0.95, "recall": 0.91, "f2": 0.92, "review_rate": 0.40},
        {"threshold": 0.9, "precision": 0.98, "recall": 0.90, "f2": 0.92, "review_rate": 0.30},
    ]
    # F2 picks the highest F2 row.
    assert choose_r4_threshold_row(rows, "max_f2")["threshold"] == 0.7
    # Constraint (recall >= 0.90) picks the lowest review rate among feasible rows.
    assert choose_r4_threshold_row(rows, "min_review_rate_recall_090")["threshold"] == 0.9
    # If no row is feasible, fall back to the highest recall, then lowest review rate.
    infeasible = [dict(r, recall=0.5) for r in rows]
    assert choose_r4_threshold_row(infeasible, "min_review_rate_recall_090")["threshold"] == 0.6
    higher_recall = [dict(r, recall=0.60) for r in rows]
    higher_recall[2]["recall"] = 0.70
    assert choose_r4_threshold_row(higher_recall, "min_review_rate_recall_090")["threshold"] == 0.8
    with pytest.raises(ValueError):
        choose_r4_threshold_row(rows, "not_a_criterion")

    accepted = [
        PROPOSALS[c["proposal_id"]]
        for c in learned["soft"]["candidates"]
        if c["decision"] == "accepted"
    ]
    config = apply_soft_proposals(BASE_CONFIG, accepted)
    promoted = [c for c in learned["rules"]["candidates"] if c["status"] == "promoted"]
    constrained = select_r4_threshold(
        LEARNING,
        MockExtractor(config),
        promoted,
        criterion="min_review_rate_recall_090",
    )
    assert constrained["criterion_key"] == "min_review_rate_recall_090"
    assert constrained["selected_threshold"] == pytest.approx(0.9)
    assert constrained["criteria"]["min_review_rate_recall_090"]["selected"] is True
    assert constrained["criteria"]["max_f2"]["selected"] is False


def test_support_gate_text_and_support_records_are_labelled(learned):
    by_id = _rules_by_id(learned)
    for rule_id in ("DR-001", "DR-003", "DR-004"):
        rule = by_id[rule_id]
        check = next(c for c in rule["checks"] if c["name"] == "insufficient_support")
        assert check["passed"] is True
        assert check["detail"] == "support met: fires=14 (required >= 10)"
        ev = rule["evidence"]
        assert len(ev["support_records"]) == 14
        assert ev["support_records"][0] == "bench_h_support_001"
        assert ev["support_records"][-1] == "bench_h_support_014"
        assert "generated specifically to meet min support" in ev["support_records_note"]
        assert "bench_h_support_001 .. bench_h_support_014" in ev["support_records_note"]

    support_only = by_id["DR-005"]
    check = next(c for c in support_only["checks"] if c["name"] == "insufficient_support")
    assert check["passed"] is False
    assert check["detail"] == "fires=5 on held-out (required >= 10)"
    # The rejection reason mentions "insufficient support" exactly once.
    reason = support_only["decision_reason"]
    assert reason.startswith("REJECTED: insufficient support.")
    assert reason.count("insufficient support") == 1
    assert "fires=5 on held-out (required >= 10)" in reason
    assert support_only["evidence"]["support_records"] == []
    assert support_only["evidence"]["support_records_note"] == "Not generated from support records."


def test_every_promoted_rule_has_guard_records(learned):
    by_id = _rules_by_id(learned)
    for rule_id in ("DR-001", "DR-003", "DR-004"):
        guards = by_id[rule_id]["evidence"]["guard_records"]
        assert len(guards) == 2
        assert all(g["guard_for"] == rule_id for g in guards)
        assert all(g["rule_fired"] is False for g in guards)
        assert all(g["gold_needs_review"] is False for g in guards)
        assert "Guard records: 2 (rule fired on 0)" in by_id[rule_id]["evidence"]["guard_records_note"]

    r6_guards = by_id["R6"]["evidence"]["guard_records"]
    assert len(r6_guards) == 6
    assert all(g["guard_for"] == "R6" for g in r6_guards)
    assert all(g["rule_fired"] is True for g in r6_guards)
    assert all(g["gold_needs_review"] is False for g in r6_guards)
    assert all(g["record_id"].startswith("bench_h_benign_footnote_") for g in r6_guards)
    assert "declared false positives" in by_id["R6"]["evidence"]["guard_records_note"]


def test_marginal_contribution_is_shown_per_candidate(learned):
    by_id = _rules_by_id(learned)
    for candidate in by_id.values():
        marginal = candidate["evidence"]["marginal"]
        assert set(marginal) == {
            "micro_f1_delta",
            "routing_precision_delta",
            "routing_recall_delta",
            "determinism_share_delta",
            "resolved_by_rule_delta",
            "rule_resolved_accuracy_delta",
        }

    dr004 = by_id["DR-004"]
    assert dr004["evidence"]["marginal"]["micro_f1_delta"] == pytest.approx(0.0)
    assert dr004["evidence"]["marginal"]["determinism_share_delta"] > 0
    note = dr004["evidence"]["marginal_note"]
    assert "soft_accept_applicable_rate" in note
    assert "already captured interest_rate_margin" in note

    for rule_id in ("DR-001", "DR-003"):
        assert by_id[rule_id]["evidence"]["marginal"]["micro_f1_delta"] > 0
        assert by_id[rule_id]["evidence"]["marginal_note"] is None

    r6 = by_id["R6"]
    assert r6["evidence"]["marginal"]["micro_f1_delta"] == pytest.approx(0.0)
    assert "routing validator" in r6["evidence"]["marginal_note"]


def test_r6_card_exposes_detection_logic_and_safe_learning_examples(learned):
    for candidate in learned["rules"]["candidates"]:
        learning_evidence = candidate["evidence"]["learning_split"]["evidence"]
        for entry in learning_evidence:
            if entry.get("detected"):
                assert entry.get("footnotes"), entry
            else:
                assert entry.get("normalized") is not None, entry

    r6 = _rules_by_id(learned)["R6"]
    assert r6["kind"] == "validator"
    assert "Footnote" in r6["detection_logic"]
    assert "modifier cue" in r6["detection_logic"]
    assert r6["detection_cues"]
    assert r6["origin"]["cluster_count"] == 0
    assert r6["origin"]["correction_count"] == 0
    assert r6["origin"]["threshold"] == 3
    assert "correction cluster" in r6["origin"]["note"]
    assert r6["evidence"]["learning_split"]["evidence"]
