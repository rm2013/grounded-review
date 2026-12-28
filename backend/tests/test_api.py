import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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


@pytest.fixture()
def api_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("REVIEWS_PATH", str(tmp_path / "reviews.json"))
    monkeypatch.setenv("CORRECTIONS_RUNTIME_PATH", str(tmp_path / "corrections_runtime.json"))

    import app.learning as learning_module

    monkeypatch.setattr(learning_module, "runs_dir", lambda: tmp_path / "runs")
    monkeypatch.setattr(learning_module, "reports_dir", lambda: tmp_path / "reports")
    monkeypatch.setattr(learning_module, "mock_active_path", lambda: tmp_path / "unused_active.json")
    monkeypatch.setattr(learning_module, "rules_registry_path", lambda: tmp_path / "unused_registry.json")
    report = learning_module.run_learning(reset=False)
    monkeypatch.setattr(service, "reports_dir", lambda: tmp_path / "reports")

    registry_path = tmp_path / "live_registry.json"
    save_registry(report["rules"]["registry"], registry_path)
    monkeypatch.setenv("RULES_REGISTRY_PATH", str(registry_path))

    with TestClient(app) as client:
        yield {"client": client, "tmp": tmp_path, "report": report, "registry_path": registry_path}


def test_walkthrough_page_data_shows_two_outcomes_and_changing_rule(api_env):
    client = api_env["client"]
    response = client.get("/api/walkthrough")
    assert response.status_code == 200
    data = response.json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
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
    # Every field records its provenance.
    for view in data["records"]:
        for field in FIELDS:
            assert view["fields"][field]["provenance"]["origin"] in {"model", "rule"}


def test_queue_lists_only_human_review_records(api_env):
    client = api_env["client"]
    data = client.get("/api/queue").json()
    assert data["total_records"] == 40
    assert data["pending_count"] == len(data["queue"])
    assert data["pending_count"] >= 1
    for item in data["queue"]:
        assert item["route"] == "human_review"
        assert item["rule_ids_fired"]
        assert item["evidence_gaps"]
        assert all(
            g["rule_id"] in {"R1", "R2", "R3", "R4", "R5"} for g in item["evidence_gaps"]
        )


def test_review_submission_records_before_after_and_an_audit_event(api_env):
    client = api_env["client"]
    record_id = "record_conflicting_amount"
    detail = client.get(f"/api/records/{record_id}").json()
    assert detail["route"] == "human_review"
    assert detail["awaiting_review"] is True
    alt = detail["fields"]["facility_amount"]["alternatives"][0]["value"]
    assert alt == "USD 175,000,000"

    decisions = {}
    for field in FIELDS:
        fv = detail["fields"][field]
        if field == "facility_amount":
            decisions[field] = {"action": "edit", "value": alt}
        elif fv["value"] is None:
            decisions[field] = {"action": "not_stated"}
        else:
            decisions[field] = {"action": "accept"}
    response = client.post(
        f"/api/records/{record_id}/review",
        json={"reviewer": "api-test-reviewer", "field_decisions": decisions},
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
        "before": "USD 150,000,000",
        "after": "USD 175,000,000",
    }
    assert body["review"]["status"] == "completed"

    audit = client.get("/api/audit").json()
    assert audit["entries"][0]["event_type"] == "reviewer_decision"
    assert audit["entries"][0]["record_id"] == record_id

    # Completed records leave the queue and cannot be reviewed twice.
    queue = client.get("/api/queue").json()
    assert record_id not in {q["record_id"] for q in queue["queue"]}
    assert queue["completed_count"] == 1
    second = client.post(
        f"/api/records/{record_id}/review",
        json={"reviewer": "api-test-reviewer", "field_decisions": decisions},
    )
    assert second.status_code == 409


def test_cannot_review_auto_accepted_record(api_env):
    client = api_env["client"]
    response = client.post(
        "/api/records/record_complete/review",
        json={
            "reviewer": "api-test-reviewer",
            "field_decisions": {
                field: {"action": "not_stated"} for field in FIELDS
            },
        },
    )
    assert response.status_code == 422
    assert "not awaiting human review" in response.json()["detail"]


def test_unknown_record_is_404(api_env):
    assert api_env["client"].get("/api/records/nope").status_code == 404


def test_rules_endpoint_lists_promoted_and_rejected_evidence(api_env):
    data = api_env["client"].get("/api/rules").json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert data["cluster_threshold"] == 3
    assert data["min_rule_precision"] == 0.98
    assert data["min_rule_support"] == 5
    by_id = {r["id"]: r for r in data["rules"]}
    assert by_id["DR-001"]["status"] == "promoted"
    assert by_id["DR-002"]["status"] == "rejected"
    assert by_id["DR-002"]["evidence"]["learning_split"]["correct"] == 3
    assert by_id["DR-002"]["evidence"]["heldout_split"]["precision"] == pytest.approx(0.5)
    assert by_id["DR-001"]["rollback_command"] == "make rule-rollback RULE=DR-001"
    assert data["live_drift"]["differs"] is False
    # Determinism-share chart cycles include the rejected flat step.
    states = [c["resolved_by_rule"] for c in data["cycles"]]
    assert states[0] == 0
    assert states[1] == states[2]  # rejected DR-002 does not change the share
    assert states[-1] > states[1]


def test_rule_toggle_disables_rule_and_shows_live_drift_banner(api_env):
    client = api_env["client"]
    before = client.get("/api/rules").json()
    start_version = before["live_registry_version"]
    target = next(r for r in before["rules"] if r["id"] == "DR-001")
    assert target["enabled"] is True
    assert target["live_present"] is True
    before_det = before["live_determinism"]["resolved_by_rule"]

    off = client.post("/api/rules/DR-001/toggle", json={"enabled": False})
    assert off.status_code == 200, off.text
    off_data = off.json()
    after_rule = next(r for r in off_data["rules"] if r["id"] == "DR-001")
    assert after_rule["enabled"] is False
    assert off_data["registry_version"] == start_version + 1
    assert off_data["live_determinism"]["resolved_by_rule"] == before_det - 5
    assert off_data["live_drift"]["differs"] is True
    assert "DR-001" in off_data["live_drift"]["banner"]
    assert "make learn RESET=1" in off_data["live_drift"]["banner"]

    on = client.post("/api/rules/DR-001/toggle", json={"enabled": True})
    on_data = on.json()
    assert next(r for r in on_data["rules"] if r["id"] == "DR-001")["enabled"] is True
    assert on_data["live_drift"]["differs"] is False

    rejected = client.post("/api/rules/DR-002/toggle", json={"enabled": True})
    assert rejected.status_code == 409
    unknown = client.post("/api/rules/DR-999/toggle", json={"enabled": True})
    assert unknown.status_code == 404


def test_eval_endpoint_includes_field_metrics_routing_silent_errors_and_curves(api_env):
    data = api_env["client"].get("/api/eval").json()
    assert data["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert data["results_label"] == "Synthetic demo results"
    assert data["evaluation_split"] == {"name": "held-out", "count": 12, "field_slots": 84}
    for section in ("before", "after"):
        summary = data[section]
        assert set(summary["field_metrics"]["per_field"]) == set(FIELDS)
        assert "micro" in summary["field_metrics"] and "macro" in summary["field_metrics"]
        assert summary["routing"]["total"] == 12
        assert "f2" in summary["routing"]
        assert "accuracy" in summary["routing"]
        assert "silent_errors" in summary
        assert "rule_resolved_accuracy" in summary["determinism"]
        assert summary["determinism"]["resolved_by_rule"] + summary["determinism"]["resolved_by_model"] == 84
    curves = data["pr_curves"]
    assert curves["current_threshold"] == pytest.approx(0.8)
    assert "step-like" in curves["caption"].lower()
    assert "non-R4" in curves["caption"]
    for key in ("baseline", "after"):
        pts = curves[key]["points"]
        thresholds = [p["threshold"] for p in pts]
        assert thresholds == sorted(thresholds)
        assert 0.0 in thresholds and 0.8 in thresholds and 1.0 in thresholds
        assert curves[key]["non_r4_recall_floor"] == pts[0]["recall"]
    assert data["learn_report"]["synthetic"] is True
    assert len(data["learn_report"]["rules"]["candidates"]) == 4
