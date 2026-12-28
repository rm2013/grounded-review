import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import app.extractors.mock as mock_module
import app.learning as learning_module
from app import service
from app.main import app
from app.rules_engine import save_registry

ROOT = Path(__file__).resolve().parents[2]
FIELDS = [
    "borrower_name",
    "facility_amount",
    "currency",
    "maturity_date",
    "interest_rate_margin",
    "governing_law",
    "financial_covenant_leverage_max",
]


@pytest.fixture(scope="module")
def base_report(tmp_path_factory):
    base = tmp_path_factory.mktemp("api-learn")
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


@pytest.fixture()
def api_env(tmp_path, monkeypatch, base_report):
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("REVIEWS_PATH", str(tmp_path / "reviews.json"))
    monkeypatch.setenv("CORRECTIONS_RUNTIME_PATH", str(tmp_path / "corrections_runtime.json"))
    monkeypatch.setattr(mock_module, "mock_active_path", lambda: tmp_path / "no_active.json")

    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    (report_dir / "learn_latest.json").write_text(
        json.dumps(base_report, indent=2), encoding="utf-8"
    )
    monkeypatch.setattr(service, "reports_dir", lambda: report_dir)

    registry_path = tmp_path / "live_registry.json"
    save_registry(base_report["rules"]["registry"], registry_path)
    monkeypatch.setenv("RULES_REGISTRY_PATH", str(registry_path))

    with TestClient(app) as client:
        yield {
            "client": client,
            "tmp": tmp_path,
            "report": base_report,
            "registry_path": registry_path,
        }


def test_walkthrough_page_data_shows_two_outcomes_and_changing_rule(api_env):
    client = api_env["client"]
    response = client.get("/api/walkthrough")
    assert response.status_code == 200
    data = response.json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert data["dataset"]["name"] == "walkthrough"
    assert data["dataset"]["label"] == "Dataset: 40-record walkthrough set"
    assert data["dataset"]["chip_label"] == "40-record walkthrough set"
    assert "28 learning" not in data["dataset"]["label"]
    assert "12 held-out" not in data["dataset"]["label"]
    assert data["question"] == "What happens when a financial review is missing a source?"
    by_id = {r["record_id"]: r for r in data["records"]}
    complete = by_id["record_complete"]
    missing = by_id["record_missing_source"]
    assert complete["route"] == "auto_accept"
    assert complete["rule_ids_fired"] == []
    assert missing["route"] == "human_review"
    assert missing["rule_ids_fired"] == ["R1"]
    assert missing["evidence_gaps"][0]["rule_id"] == "R1"
    assert missing["fields"]["financial_covenant_leverage_max"]["value"] is None
    assert missing["fields"]["financial_covenant_leverage_max"]["status"] == "missing"
    assert missing["fields"]["financial_covenant_leverage_max"]["source_span"] is None
    assert "R1" in data["outcome_caption"]
    assert "record_complete" in data["outcome_caption"]
    # R6 cost per true catch (flags / correct) is shared with the Walkthrough panel.
    r6 = data["r6_summary"]
    assert r6["available"] is True
    assert r6["fires"] == 21
    assert r6["correct"] == 15
    assert r6["false_positives"] == 6
    assert r6["cost_per_true_catch"] == pytest.approx(21 / 15)
    # Doubled punctuation fix: the rule description's own period is stripped
    # before it is embedded in the callout sentence.
    assert ".)." not in data["outcome_caption"]
    assert ".." not in data["outcome_caption"]
    for view in data["records"]:
        for field in FIELDS:
            assert view["fields"][field]["provenance"]["origin"] in {"model", "rule"}
    # Walkthrough extractor confidence is varied rather than one constant.
    confidences = [f["confidence"] for f in complete["fields"].values() if f["value"] is not None]
    assert len(set(confidences)) >= 4
    assert all(c >= complete["validation"]["threshold"] for c in confidences)


def test_queue_lists_only_human_review_records_from_40_record_set(api_env):
    client = api_env["client"]
    data = client.get("/api/queue").json()
    assert data["dataset"]["name"] == "walkthrough"
    assert data["dataset"]["label"] == "Dataset: 40-record walkthrough set"
    assert data["total_records"] == 40
    assert data["pending_count"] == len(data["queue"])
    assert data["pending_count"] >= 1
    for item in data["queue"]:
        assert item["route"] == "human_review"
        assert not item["record_id"].startswith("bench_")
        assert item["rule_ids_fired"]
        assert item["evidence_gaps"]


def test_review_requires_explicit_decision_for_flagged_field(api_env):
    client = api_env["client"]
    record_id = "record_conflicting_amount"
    detail = client.get(f"/api/records/{record_id}").json()
    flagged = [f for f in FIELDS if detail["fields"][f]["rule_ids"]]
    assert flagged == ["facility_amount"]
    # Omit the flagged field: 422 even though every other field is supplied.
    decisions = {
        f: {"action": "not_stated" if detail["fields"][f]["value"] is None else "accept"}
        for f in FIELDS
        if f not in flagged
    }
    response = client.post(
        f"/api/records/{record_id}/review",
        json={"reviewer": "api-test-reviewer", "field_decisions": decisions},
    )
    assert response.status_code == 422
    assert "facility_amount" in response.json()["detail"]


def test_review_submission_can_edit_flagged_and_omit_non_flagged(api_env):
    client = api_env["client"]
    record_id = "record_conflicting_amount"
    detail = client.get(f"/api/records/{record_id}").json()
    alt = detail["fields"]["facility_amount"]["alternatives"][0]["value"]
    assert alt == "USD 175,000,000"
    # Non-flagged fields are omitted on purpose: they default to accept.
    response = client.post(
        f"/api/records/{record_id}/review",
        json={
            "reviewer": "api-test-reviewer",
            "field_decisions": {"facility_amount": {"action": "edit", "value": alt}},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    entry = body["audit_entry"]
    assert entry["event_type"] == "reviewer_decision"
    assert entry["record_id"] == record_id
    assert entry["rule_ids_fired"] == ["R3"]
    assert entry["reviewer"] == "api-test-reviewer"
    assert entry["before_values"]["facility_amount"] == "USD 150,000,000"
    assert entry["after_values"]["facility_amount"] == "USD 175,000,000"
    assert entry["changed_fields"]["facility_amount"] == {
        "before": "USD 150,000,000", "after": "USD 175,000,000",
    }
    assert entry["after_values"]["borrower_name"] == detail["fields"]["borrower_name"]["value"]

    audit = client.get("/api/audit").json()
    assert audit["dataset"]["name"] == "walkthrough"
    assert audit["entries"][0]["event_type"] == "reviewer_decision"
    assert audit["entries"][0]["record_id"] == record_id

    # Live corrections go to the audit log only: no runtime corrections file,
    # and the scripted benchmark correction history is unchanged.
    assert not (api_env["tmp"] / "corrections_runtime.json").exists()
    from app.rule_learning import load_corrections

    assert len(load_corrections()) == 28
    assert all(not e["record_id"].startswith("bench_") for e in audit["entries"])

    queue = client.get("/api/queue").json()
    assert record_id not in {q["record_id"] for q in queue["queue"]}
    assert queue["completed_count"] == 1
    second = client.post(
        f"/api/records/{record_id}/review",
        json={"reviewer": "api-test-reviewer", "field_decisions": {"facility_amount": {"action": "accept"}}},
    )
    assert second.status_code == 409


def test_cannot_review_auto_accepted_record(api_env):
    client = api_env["client"]
    response = client.post(
        "/api/records/record_complete/review",
        json={
            "reviewer": "api-test-reviewer",
            "field_decisions": {field: {"action": "not_stated"} for field in FIELDS},
        },
    )
    assert response.status_code == 422
    assert "not awaiting human review" in response.json()["detail"]


def test_unknown_record_is_404(api_env):
    assert api_env["client"].get("/api/records/nope").status_code == 404


def test_rules_endpoint_lists_promoted_rejected_and_support_only_candidates(api_env):
    data = api_env["client"].get("/api/rules").json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert data["dataset"]["name"] == "benchmark"
    assert data["dataset"]["chip_label"] == "300-record benchmark"
    assert "300-record benchmark" in data["dataset_label"]
    assert data["cluster_threshold"] == 3
    assert data["min_rule_precision"] == 0.98
    assert data["min_rule_support"] == 10
    assert data["r6_min_heldout_flags"] == 10
    assert data["r6_min_routing_precision"] == 0.50
    assert data["r6_fp_budget"] == 8
    assert data["benchmark_checksum"]
    by_id = {r["id"]: r for r in data["rules"]}
    assert by_id["DR-001"]["status"] == "promoted"
    assert by_id["DR-002"]["status"] == "rejected"
    assert by_id["DR-002"]["evidence"]["learning_split"]["correct"] == 5
    assert by_id["DR-002"]["evidence"]["heldout_split"]["precision"] == pytest.approx(0.75)
    assert by_id["DR-005"]["blocking_checks"] == ["insufficient_support"]
    assert by_id["R6"]["status"] == "promoted"
    assert by_id["R6"]["kind"] == "validator"
    assert by_id["DR-001"]["rollback_command"] == "make rule-rollback RULE=DR-001"
    assert data["live_drift"]["differs"] is False
    assert [c["resolved_by_rule"] for c in data["cycles"]] == [0, 14, 14, 28, 42, 42, 42]
    assert data["live_determinism"]["resolved_by_rule"] == 42
    assert data["live_determinism"]["interval_method"] == "wilson"
    assert all(c["interval_method"] == "wilson" for c in data["cycles"])
    assert data["cycles"][-1]["label"].startswith("R6")


def test_rule_toggles_update_determinism_drift_and_r6_without_changing_determinism(api_env):
    client = api_env["client"]
    before = client.get("/api/rules").json()
    start_version = before["live_registry_version"]
    target = next(r for r in before["rules"] if r["id"] == "DR-001")
    assert target["enabled"] is True and target["live_present"] is True
    before_det = before["live_determinism"]["resolved_by_rule"]

    off = client.post("/api/rules/DR-001/toggle", json={"enabled": False})
    assert off.status_code == 200, off.text
    off_data = off.json()
    after_rule = next(r for r in off_data["rules"] if r["id"] == "DR-001")
    assert after_rule["enabled"] is False
    assert off_data["registry_version"] == start_version + 1
    assert off_data["live_determinism"]["resolved_by_rule"] == before_det - 14
    assert off_data["live_drift"]["differs"] is True
    assert "DR-001" in off_data["live_drift"]["banner"]

    on = client.post("/api/rules/DR-001/toggle", json={"enabled": True})
    on_data = on.json()
    assert next(r for r in on_data["rules"] if r["id"] == "DR-001")["enabled"] is True
    assert on_data["live_drift"]["differs"] is False

    # R6 is a validator: disabling it is visible in drift, but determinism share is unchanged.
    r6_off = client.post("/api/rules/R6/toggle", json={"enabled": False})
    assert r6_off.status_code == 200
    r6_data = r6_off.json()
    assert r6_data["live_determinism"]["resolved_by_rule"] == before_det
    assert r6_data["live_drift"]["differs"] is True
    assert "R6" in r6_data["live_drift"]["banner"]
    assert client.get("/api/eval").json()["after"]["routing"]["recall"] == pytest.approx(21 / 46)

    rejected = client.post("/api/rules/DR-005/toggle", json={"enabled": True})
    assert rejected.status_code == 409
    unknown = client.post("/api/rules/DR-999/toggle", json={"enabled": True})
    assert unknown.status_code == 404


def test_eval_endpoint_uses_benchmark_and_includes_intervals_drift_r6(api_env):
    data = api_env["client"].get("/api/eval").json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert data["results_label"] == "Synthetic demo results"
    assert data["dataset"]["name"] == "benchmark"
    assert data["evaluation_split"] == {"name": "held-out", "count": 110, "field_slots": 770}
    for section in ("before", "after"):
        summary = data[section]
        assert set(summary["field_metrics"]["per_field"]) == set(FIELDS)
        for metric in ("precision", "recall", "f1", "accuracy"):
            assert summary["field_metrics"]["micro"][f"{metric}_ci"] is not None
        for metric in ("precision", "recall", "f1"):
            assert summary["field_metrics"]["macro"][f"{metric}_ci"] is not None
        assert summary["routing"]["total"] == 110
        for key in ("precision_ci", "recall_ci", "f1_ci", "f2_ci", "accuracy_ci"):
            assert summary["routing"][key] is not None
        assert summary["silent_errors"]["heldout_records"] == 110
        assert summary["silent_errors"]["rate"] == pytest.approx(
            summary["silent_errors"]["count"] / 110
        )
        assert "denominator grew" in summary["silent_errors"]["rate_among_auto_accepted_note"]
        assert summary["determinism"]["resolved_by_rule"] + summary["determinism"]["resolved_by_model"] == 770
    assert data["before"]["silent_errors"]["count"] == 25
    assert data["after"]["silent_errors"]["count"] == 10
    assert data["before"]["routing"]["recall"] == pytest.approx(21 / 46)
    assert data["after"]["routing"]["recall"] == pytest.approx(36 / 46)
    assert data["after"]["format_drift"]["record_count"] == 20
    assert data["after"]["format_drift"]["rule_coverage_under_drift"] == pytest.approx(0.0)
    assert data["before"]["format_drift"]["targeted_slots"] == 0
    # Review rate and routing precision next to routing recall.
    for section in ("before", "after"):
        routing = data[section]["routing"]
        assert routing["review_count"] == routing["tp"] + routing["fp"]
        assert routing["review_rate"] == pytest.approx(routing["review_count"] / 110)
        assert routing["review_rate_ci"] is not None
        assert routing["precision_ci"] is not None
    assert data["before"]["routing"]["review_count"] == 59
    assert data["after"]["routing"]["review_count"] == 66
    # Proportion intervals use Wilson; F1/F2 use bootstrap.
    for section in ("before", "after"):
        fm = data[section]["field_metrics"]
        assert fm["micro"]["interval_method"]["precision"] == "wilson"
        assert fm["micro"]["interval_method"]["recall"] == "wilson"
        assert fm["micro"]["interval_method"]["f1"] == "record_bootstrap"
        assert data[section]["determinism"]["interval_method"] == "wilson"
    # Residual and R6 format-drift categories exist and stay silent.
    assert data["after"]["residual"]["record_count"] == 4
    assert data["after"]["residual"]["silent_errors"] == 4
    assert data["after"]["r6_format_drift"]["record_count"] == 6
    assert data["after"]["r6_format_drift"]["detected_by_r6"] == 0
    assert data["after"]["r6_format_drift"]["missed_by_r6"] == 6
    assert data["after"]["r6_format_drift"]["silent_errors"] == 6
    assert data["r6_effect"]["enabled_live"] is True
    assert data["r6_effect"]["routing_recall_without_r6"] == pytest.approx(21 / 46)
    assert data["r6_effect"]["routing_recall_with_r6"] == pytest.approx(36 / 46)
    assert data["r6_effect"]["false_positive_flags"] == 6
    assert data["r6_effect"]["cost_per_true_catch"] == pytest.approx(21 / 15)
    assert data["dataset"]["chip_label"] == "300-record benchmark"
    assert data["learning_split"]["count"] == 190
    curves = data["pr_curves"]
    assert curves["current_threshold"] == pytest.approx(0.9)
    assert data["baseline_threshold"] == pytest.approx(0.8)
    assert data["threshold"] == pytest.approx(0.9)
    assert "step-like" in curves["caption"].lower()
    assert "non-R4" in curves["caption"]
    for key in ("baseline", "after"):
        pts = curves[key]["points"]
        thresholds = [p["threshold"] for p in pts]
        assert thresholds == sorted(thresholds)
        assert 0.0 in thresholds and 1.0 in thresholds
        assert curves[key]["non_r4_recall_floor"] == pts[0]["recall"]
    assert 0.8 in [p["threshold"] for p in curves["baseline"]["points"]]
    assert 0.9 in [p["threshold"] for p in curves["after"]["points"]]
    assert curves["baseline"]["current_threshold"] == pytest.approx(0.8)
    assert curves["after"]["current_threshold"] == pytest.approx(0.9)
    assert len(data["learn_report"]["rules"]["candidates"]) == 6

    # Learning-split sweep is exposed for the side-by-side frontier.
    learning_curve = curves["learning"]
    assert learning_curve["current_threshold"] == pytest.approx(0.9)
    assert 0.8 in [p["threshold"] for p in learning_curve["points"]]
    assert 0.9 in [p["threshold"] for p in learning_curve["points"]]
    assert learning_curve["efficient_frontier"]
    for point in learning_curve["efficient_frontier"]:
        assert point["precision_ci"] is not None
        assert point["recall_ci"] is not None
        assert point["review_rate"] == pytest.approx(point["predicted_positive"] / 190)


def test_eval_report_is_public_safe_and_exposes_threshold_frontier_prevalence(api_env):
    from app.metrics import prevalence_projection

    data = api_env["client"].get("/api/eval").json()
    report = data["learn_report"]
    assert report is not None
    assert "run_dir" not in report
    assert report["threshold_selection"]["split"] == "learning"
    assert report["threshold_selection"]["selected_threshold"] == pytest.approx(0.9)

    assert data["before"]["threshold"] == pytest.approx(0.8)
    assert data["after"]["threshold"] == pytest.approx(0.9)
    assert data["threshold"] == pytest.approx(0.9)
    assert data["baseline_threshold"] == pytest.approx(0.8)
    assert data["after"]["routing"]["precision"] == pytest.approx(36 / 66)
    assert data["after"]["routing"]["recall"] == pytest.approx(36 / 46)
    assert data["after"]["silent_errors"]["count"] == 10

    # Efficient frontier: non-dominated (precision, recall) points with intervals.
    for key in ("baseline", "after"):
        frontier = data["pr_curves"][key]["efficient_frontier"]
        assert frontier
        for point in frontier:
            assert point["thresholds"]
            assert point["precision_ci"] is not None
            assert point["recall_ci"] is not None
            assert point["review_rate"] == pytest.approx(point["predicted_positive"] / 110)
            assert point["review_rate_ci"] is not None
        for a in frontier:
            for b in frontier:
                if a is b:
                    continue
                assert not (
                    b["precision"] >= a["precision"]
                    and b["recall"] >= a["recall"]
                    and (b["precision"] > a["precision"] or b["recall"] > a["recall"])
                )

    # Prevalence metadata and projection reproduce Level 2 at the observed prevalence.
    pv = data["prevalence_view"]
    assert pv["min"] == 0.01 and pv["max"] == 0.5
    assert pv["observed_prevalence"] == pytest.approx(46 / 110)
    assert "Illustrative only" in pv["note"]
    routing = data["after"]["routing"]
    projected = prevalence_projection(routing, pv["observed_prevalence"])
    assert projected["routing_precision"] == pytest.approx(routing["precision"])
    assert projected["review_rate"] == pytest.approx(routing["review_rate"])
    assert projected["silent_error_rate"] == pytest.approx(data["after"]["silent_errors"]["rate"])
    low = prevalence_projection(routing, 0.05)
    assert low["review_rate"] < projected["review_rate"]
    assert low["routing_precision"] < projected["routing_precision"]

    # Learning report carries support/guard/marginal/R6-card evidence.
    candidates = {c["id"]: c for c in report["rules"]["candidates"]}
    dr001 = candidates["DR-001"]
    support_check = next(c for c in dr001["checks"] if c["name"] == "insufficient_support")
    assert support_check["detail"] == "support met: fires=14 (required >= 10)"
    assert len(dr001["evidence"]["support_records"]) == 14
    assert len(dr001["evidence"]["guard_records"]) == 2
    assert all(g["rule_fired"] is False for g in dr001["evidence"]["guard_records"])
    dr004 = candidates["DR-004"]
    assert dr004["evidence"]["marginal"]["micro_f1_delta"] == pytest.approx(0.0)
    assert "soft_accept_applicable_rate" in dr004["evidence"]["marginal_note"]
    r6 = candidates["R6"]
    assert r6["kind"] == "validator"
    assert "Footnote" in r6["detection_logic"]
    assert r6["origin"]["cluster_count"] == 0


def test_rules_endpoint_exposes_r6_detection_logic_and_guard_evidence(api_env):
    data = api_env["client"].get("/api/rules").json()
    by_id = {r["id"]: r for r in data["rules"]}
    r6 = by_id["R6"]
    assert r6["detection_logic"]
    assert "modifier cue" in r6["detection_logic"]
    assert r6["detection_cues"]
    assert r6["origin"]["cluster_count"] == 0
    assert r6["origin"]["threshold"] == 3
    assert len(r6["evidence"]["guard_records"]) == 6
    assert all(g["rule_fired"] is True for g in r6["evidence"]["guard_records"])

    dr001 = by_id["DR-001"]
    check = next(c for c in dr001["checks"] if c["name"] == "insufficient_support")
    assert check["detail"] == "support met: fires=14 (required >= 10)"
    assert dr001["evidence"]["guard_records"]
    assert all(g["rule_fired"] is False for g in dr001["evidence"]["guard_records"])

    dr005 = by_id["DR-005"]
    assert dr005["decision_reason"].count("insufficient support") == 1
    assert "fires=5 on held-out (required >= 10)" in dr005["decision_reason"]
    assert by_id["R6"]["evidence"]["heldout_split"]["cost_per_true_catch"] == pytest.approx(21 / 15)
    assert by_id["R6"]["evidence"]["heldout_split"]["false_positives"] == 6


def test_interval_method_metadata_matches_frontend_badges(api_env):
    """Every UI badge is backed by the method metadata the API reports."""
    eval_data = api_env["client"].get("/api/eval").json()
    expected_field = {
        "precision": "wilson",
        "recall": "wilson",
        "f1": "record_bootstrap",
        "accuracy": "wilson",
    }
    for section in ("before", "after"):
        summary = eval_data[section]
        for metric in summary["field_metrics"]["per_field"].values():
            assert metric["interval_method"] == expected_field
        assert summary["field_metrics"]["micro"]["interval_method"] == expected_field
        assert summary["field_metrics"]["macro"]["interval_method"] == {
            "precision": "record_bootstrap",
            "recall": "record_bootstrap",
            "f1": "record_bootstrap",
        }
        assert summary["routing"]["interval_method"] == {
            "precision": "wilson",
            "recall": "wilson",
            "f1": "record_bootstrap",
            "f2": "record_bootstrap",
            "accuracy": "wilson",
        }
        assert summary["routing"]["review_rate_interval_method"] == "wilson"
        assert summary["determinism"]["interval_method"] == "wilson"

    rules_data = api_env["client"].get("/api/rules").json()
    assert rules_data["live_determinism"]["interval_method"] == "wilson"
    assert all(c["interval_method"] == "wilson" for c in rules_data["cycles"])


def test_eval_threshold_selection_reports_both_criteria_and_learning_frontier(api_env):
    data = api_env["client"].get("/api/eval").json()
    selection = data["learn_report"]["threshold_selection"]
    assert selection["criterion_key"] == "max_f2"
    assert selection["criteria"]["max_f2"]["selected_threshold"] == pytest.approx(0.9)
    constrained = selection["criteria"]["min_review_rate_recall_090"]
    assert constrained["min_recall"] == pytest.approx(0.90)
    assert constrained["feasible"] is True
    assert constrained["selected_threshold"] == pytest.approx(0.9)
    assert constrained["selected_row"]["review_rate"] == pytest.approx(51 / 190)
    assert selection["learning_frontier"]
    assert all("thresholds" in point for point in selection["learning_frontier"])
