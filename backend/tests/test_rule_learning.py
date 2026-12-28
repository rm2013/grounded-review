import copy
import json
from pathlib import Path

import pytest

from app.config import mock_baseline_path
from app.core import FIELDS
from app.eval_runner import evaluate_system, load_golden
from app.extractors.mock import MockExtractor
from app.learning import run_learning
from app.models import ExtractedField, ExtractionResult, SourceSpan
from app.rule_learning import (
    apply_soft_proposals,
    cluster_corrections,
    evaluate_rule_promotion,
    evaluate_soft_candidate,
    generate_candidate_rule,
    load_corrections,
    load_soft_proposals,
)
from app.rules_engine import (
    apply_rules_to_extraction,
    enabled_rules,
    save_registry,
    set_rule_enabled,
)

ROOT = Path(__file__).resolve().parents[2]
HELDOUT = load_golden("heldout")
LEARNING = load_golden("learning")
BASE_CONFIG = json.loads(mock_baseline_path().read_text())
PROPOSALS = {p["proposal_id"]: p for p in load_soft_proposals()}


def _run_isolated(tmp_path, monkeypatch, *, reset=False):
    import app.learning as learning_module

    monkeypatch.setattr(learning_module, "runs_dir", lambda: tmp_path / "runs")
    monkeypatch.setattr(learning_module, "reports_dir", lambda: tmp_path / "reports")
    prompts = tmp_path / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    prompt_v1 = prompts / "llm_extract_v1.md"
    if not prompt_v1.exists():
        prompt_v1.write_text(
            (ROOT / "prompts" / "llm_extract_v1.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    monkeypatch.setattr(learning_module, "prompts_dir", lambda: prompts)
    monkeypatch.setattr(
        learning_module, "mock_active_path", lambda: tmp_path / "live" / "mock_active.json"
    )
    monkeypatch.setattr(
        learning_module, "rules_registry_path", lambda: tmp_path / "live" / "registry.json"
    )
    return learning_module.run_learning(reset=reset)


@pytest.fixture()
def report(tmp_path, monkeypatch):
    return _run_isolated(tmp_path, monkeypatch, reset=False)


def test_corrections_come_only_from_learning_split():
    learning_ids = {r["record_id"] for r in LEARNING}
    heldout_ids = {r["record_id"] for r in HELDOUT}
    corrections = load_corrections()
    assert corrections
    assert all(c["record_id"] in learning_ids for c in corrections)
    assert not any(c["record_id"] in heldout_ids for c in corrections)


def test_cluster_threshold_is_configurable_and_grouped_by_field_and_pattern():
    corrections = load_corrections()[:3]  # all: facility_amount / made available ...
    below = cluster_corrections(corrections[:2], min_count=3)
    assert len(below) == 1 and below[0]["count"] == 2 and below[0]["eligible"] is False

    at = cluster_corrections(corrections, min_count=3)
    assert len(at) == 1 and at[0]["count"] == 3 and at[0]["eligible"] is True

    at_two = cluster_corrections(corrections[:2], min_count=2)
    assert at_two[0]["eligible"] is True

    # Same correction text on a different field is a different cluster.
    mixed = corrections[:2] + [
        dict(corrections[0], correction_id="X", field="governing_law")
    ]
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
    assert rule["origin"]["cluster_count"] == 3
    assert len(rule["origin"]["correction_ids"]) == 3


def test_generate_lookup_and_normalization_candidates_and_apply_them():
    base_rule = {
        "id": "DR-LOOK",
        "version": 1,
        "kind": "lookup",
        "field": "currency",
        "lookup": {"US$": "USD"},
        "enabled": True,
        "status": "promoted",
    }
    extraction = ExtractionResult(
        extractor="mock",
        extractor_version="test",
        fields={
            "currency": ExtractedField(
                value="US$", confidence=0.96, source_span=SourceSpan(quote="Currency: US$", section="S")
            )
        },
    )
    out = apply_rules_to_extraction(extraction, "Currency: US$", [base_rule])
    assert out.fields["currency"].value == "USD"
    assert out.fields["currency"].provenance.origin == "rule"
    assert out.fields["currency"].provenance.rule_id == "DR-LOOK"

    norm_rule = {
        "id": "DR-NORM",
        "version": 1,
        "kind": "normalization",
        "field": "maturity_date",
        "regex": r"^(\d{2})/(\d{2})/(\d{4})$",
        "replacement": r"\3-\2-\1",
        "enabled": True,
        "status": "promoted",
    }
    extraction2 = ExtractionResult(
        extractor="mock",
        extractor_version="test",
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

    # Generator forms
    lookup_cluster = {
        "field": "currency", "pattern": "US dollars", "count": 3, "threshold": 3,
        "candidate_kind": "lookup",
        "examples": [{"before": "US dollars", "after": "USD", "correction_id": "C1"}],
    }
    lookup = generate_candidate_rule(lookup_cluster, "DR-L")
    assert lookup["kind"] == "lookup" and lookup["lookup"] == {"US dollars": "USD"}
    norm_cluster = {
        "field": "maturity_date", "pattern": "DD/MM/YYYY", "count": 3, "threshold": 3,
        "candidate_kind": "normalization", "regex": r"^(\d{2})/(\d{2})/(\d{4})$", "replacement": r"\3-\2-\1",
        "examples": [],
    }
    norm = generate_candidate_rule(norm_cluster, "DR-N")
    assert norm["kind"] == "normalization" and norm["regex"].startswith("^")


def test_good_rule_is_promoted_with_support_and_rollback_command(report):
    rules = {c["id"]: c for c in report["rules"]["candidates"]}
    good = rules["DR-001"]
    assert good["status"] == "promoted"
    assert good["enabled"] is True
    assert good["rollback_command"] == "make rule-rollback RULE=DR-001"
    assert good["evidence"]["learning_split"]["fires"] == 3
    assert good["evidence"]["learning_split"]["correct"] == 3
    assert good["evidence"]["heldout_split"]["fires"] == 5
    assert good["evidence"]["heldout_split"]["correct"] == 5
    assert good["evidence"]["heldout_split"]["precision"] == pytest.approx(1.0)
    assert good["blocking_checks"] == []
    assert "PROMOTED" in good["decision_reason"]


def test_bad_rule_looks_good_on_learning_set_but_fails_heldout_gate(report):
    rules = {c["id"]: c for c in report["rules"]["candidates"]}
    bad = rules["DR-002"]
    assert bad["status"] == "rejected"
    assert bad["enabled"] is False
    # On the learning corrections it is perfect: the trap is only in held-out data.
    assert bad["evidence"]["learning_split"]["fires"] == 3
    assert bad["evidence"]["learning_split"]["correct"] == 3
    assert bad["evidence"]["learning_split"]["precision"] == pytest.approx(1.0)
    # On held-out it fires twice, gets the regression guard wrong, and misses support.
    held = bad["evidence"]["heldout_split"]
    assert held["fires"] == 2
    assert held["correct"] == 1
    assert held["precision"] == pytest.approx(0.5)
    assert "rule_precision" in bad["blocking_checks"]
    assert "min_support" in bad["blocking_checks"]
    assert "no_previously_correct_record_regresses" in bad["blocking_checks"]
    assert [r["record_id"] for r in bad["evidence"]["regressions"]] == [
        "record_heldout_original_vs_current"
    ]


def test_min_support_gate_blocks_an_otherwise_precise_rule(report):
    rules = {c["id"]: c for c in report["rules"]["candidates"]}
    good = rules["DR-001"]
    active_config = apply_soft_proposals(
        BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]]
    )
    extractor = MockExtractor(active_config)
    base_summary = evaluate_system(extractor, [], HELDOUT)
    candidate_summary = evaluate_system(extractor, [good], HELDOUT)
    heldout_eval = good["evidence"]["heldout_split"]
    decision = evaluate_rule_promotion(
        good,
        base_summary,
        candidate_summary,
        heldout_eval,
        min_precision=0.98,
        min_support=6,  # good rule has 5 held-out fires
    )
    assert decision["promoted"] is False
    assert decision["blocking_checks"] == ["min_support"]
    assert "fires=5" in decision["reason"]


def test_rule_promotion_gate_routing_recall_and_regression_are_independent():
    base = {
        "field_metrics": {"micro": {"f1": 0.8}},
        "routing": {"recall": 0.8},
        "determinism": {"share": 0.0, "rule_resolved_accuracy": None},
        "records": {
            "r1": {
                "title": "R1",
                "record_correct": True,
                "predicted_values": {f: "ok" for f in FIELDS},
                "gold_values": {f: "ok" for f in FIELDS},
                "route": "auto_accept",
            }
        },
    }
    rule = {"id": "DR-X", "field": "facility_amount", "proposal_id": "x"}
    rule_eval = {"fires": 5, "correct": 5, "precision": 1.0, "coverage": 0.5, "evidence": []}

    # Routing recall drop only
    cand_recall = copy.deepcopy(base)
    cand_recall["routing"]["recall"] = 0.7
    cand_recall["field_metrics"]["micro"]["f1"] = 0.85
    d = evaluate_rule_promotion(rule, base, cand_recall, rule_eval, min_precision=0.98, min_support=5)
    assert d["blocking_checks"] == ["routing_recall_not_dropped"]

    # Regression only: synthetic record had all fields correct, candidate changes one
    cand_reg = copy.deepcopy(base)
    cand_reg["field_metrics"]["micro"]["f1"] = 0.9
    cand_reg["records"]["r1"]["record_correct"] = False
    cand_reg["records"]["r1"]["predicted_values"]["facility_amount"] = "wrong"
    d2 = evaluate_rule_promotion(rule, base, cand_reg, rule_eval, min_precision=0.98, min_support=5)
    assert d2["blocking_checks"] == ["no_previously_correct_record_regresses"]
    assert d2["regressions"][0]["record_id"] == "r1"

    # Low precision only
    low_p = dict(rule_eval, precision=0.9)
    d3 = evaluate_rule_promotion(rule, base, copy.deepcopy(base), low_p, min_precision=0.98, min_support=5)
    assert d3["blocking_checks"] == ["rule_precision"]


def _summary(f1, route_recall, records=None):
    return {
        "field_metrics": {"micro": {"f1": f1, "precision": f1, "recall": f1}},
        "routing": {"recall": route_recall},
        "determinism": {"share": 0.0, "rule_resolved_accuracy": None},
        "records": records or {},
    }


def test_soft_gate_blocks_each_condition_independently():
    proposal = {"proposal_id": "p"}
    # micro-F1 drop
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.79, 0.5))
    assert d["blocking_checks"] == ["micro_f1_not_dropped"]
    # routing recall drop
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.8, 0.49))
    assert d["blocking_checks"] == ["routing_recall_not_dropped"]
    # regression only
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
    # all pass
    d = evaluate_soft_candidate(proposal, _summary(0.8, 0.5), _summary(0.81, 0.5))
    assert d["accepted"] is True and d["blocking_checks"] == []


def test_soft_candidates_actual_accept_and_reject(report):
    soft = {c["proposal_id"]: c for c in report["soft"]["candidates"]}
    good = soft["soft_accept_applicable_rate"]
    bad = soft["soft_reject_original_principal_amount"]
    assert good["accepted"] is True and good["blocking_checks"] == []
    assert bad["accepted"] is False
    assert "no_previously_correct_record_regresses" in bad["blocking_checks"]
    assert bad["regressions"][0]["record_id"] == "record_heldout_original_vs_current"
    # Accepted few-shot example is rendered into the next versioned prompt file.
    assert report["llm_prompt"]["version"] == "llm_extract_v2.md"
    assert report["llm_prompt"]["accepted_few_shots"] == ["soft_accept_applicable_rate"]
    prompt_v2 = Path(report["run_dir"]) / "llm_extract_v2.md"
    assert prompt_v2.exists()
    prompt_text = prompt_v2.read_text()
    assert "soft_accept_applicable_rate" in prompt_text
    assert "soft_reject_original_principal_amount" not in prompt_text


def test_determinism_share_cycles(report):
    cycles = report["rules"]["registry"]["cycles"]
    assert [c["resolved_by_rule"] for c in cycles] == [0, 5, 5, 10, 15]
    assert [c["resolved_by_model"] for c in cycles] == [84, 79, 79, 74, 69]
    assert cycles[0]["determinism_share"] == pytest.approx(0.0)
    assert cycles[0]["rule_resolved_accuracy"] is None
    for cycle in cycles[1:]:
        assert cycle["determinism_share"] == pytest.approx(cycle["resolved_by_rule"] / 84)
        assert cycle["rule_resolved_accuracy"] == pytest.approx(1.0)
    final = report["final"]["determinism"]
    assert final["resolved_by_rule"] == 15
    assert final["resolved_by_model"] == 69
    assert final["share"] == pytest.approx(15 / 84)
    assert final["rule_resolved_accuracy"] == pytest.approx(1.0)


def test_rollback_falls_back_to_model_and_reports_registry_drift(tmp_path, report):
    registry = copy.deepcopy(report["rules"]["registry"])
    registry_path = tmp_path / "registry.json"
    save_registry(registry, registry_path)

    active_config = apply_soft_proposals(
        BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]]
    )
    extractor = MockExtractor(active_config)
    before = evaluate_system(extractor, enabled_rules(registry), HELDOUT)
    assert before["determinism"]["resolved_by_rule"] == 15

    updated = set_rule_enabled(
        "DR-001", False, actor="test-rollback", path=registry_path, now="2026-03-01T00:00:00Z"
    )
    assert updated["registry_version"] == registry["registry_version"] + 1
    dr1 = next(r for r in updated["rules"] if r["id"] == "DR-001")
    assert dr1["enabled"] is False
    assert dr1["history"][-1]["event"] == "disabled"
    assert dr1["history"][-1]["actor"] == "test-rollback"

    after = evaluate_system(extractor, enabled_rules(updated), HELDOUT)
    assert after["determinism"]["resolved_by_rule"] == 10
    assert after["determinism"]["share"] == pytest.approx(10 / 84)
    # facility_amount on a held-out good record falls back to the model (which misses it).
    rec = after["records"]["record_heldout_phrase_alpha"]
    assert rec["provenance"]["facility_amount"]["origin"] == "model"
    assert rec["predicted_values"]["facility_amount"] is None
    # Other promoted rules still supply their fields.
    assert after["records"]["record_heldout_phrase_alpha"]["provenance"]["governing_law"]["origin"] == "rule"

    with pytest.raises(ValueError):
        set_rule_enabled("DR-002", True, path=registry_path)


def test_learn_writes_run_directory_without_overwriting_live_unless_reset(tmp_path, monkeypatch):
    report = _run_isolated(tmp_path, monkeypatch, reset=False)
    live_active = tmp_path / "live" / "mock_active.json"
    live_registry = tmp_path / "live" / "registry.json"
    assert report["live_state_overwritten"] is False
    assert not live_active.exists()
    assert not live_registry.exists()
    run_dir = tmp_path / report["run_dir"]
    assert (run_dir / "learn_report.json").exists()
    assert (run_dir / "mock_active.json").exists()
    assert (run_dir / "registry.json").exists()
    assert (tmp_path / "reports" / "learn_latest.json").exists()

    report2 = _run_isolated(tmp_path, monkeypatch, reset=True)
    assert report2["live_state_overwritten"] is True
    assert live_active.exists()
    assert live_registry.exists()
    assert json.loads(live_registry.read_text())["ruleset_label"] == "rules-v1"


def test_heldout_eval_has_three_silent_gold_positives_with_no_r1_r5_fires(report):
    final = report["final"]
    silent_ids = final["silent_errors"]["record_ids"]
    assert len(silent_ids) >= 3
    active_config = apply_soft_proposals(
        BASE_CONFIG, [PROPOSALS["soft_accept_applicable_rate"]]
    )
    active = evaluate_system(
        MockExtractor(active_config), enabled_rules(report["rules"]["registry"]), HELDOUT
    )
    for rid in silent_ids:
        rec = active["records"][rid]
        assert rec["needs_review"] is True
        assert rec["route"] == "auto_accept"
        assert rec["rule_ids_fired"] == []
        assert rec["wrong_fields"]
    assert final["routing"]["fn"] == 3
    assert final["silent_errors"]["count"] >= 3
