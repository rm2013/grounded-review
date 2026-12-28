import json
from pathlib import Path

import pytest

from app.audit import read_audit_log
from app.extractors.mock import MockExtractor
from app.models import ReviewDecisionError
from app.pipeline import PIPELINE_GRAPH, run_pipeline
from app.rules import validate_extraction

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = json.loads((ROOT / "data" / "golden_set.json").read_text())["records"]
BY_ID = {r["record_id"]: r for r in GOLDEN}


def doc_for(record_id):
    return (ROOT / BY_ID[record_id]["document"]).read_text()


def test_graph_contains_expected_nodes():
    nodes = set(PIPELINE_GRAPH.get_graph().nodes)
    for name in [
        "ingest",
        "extract",
        "validate",
        "route",
        "auto_accept",
        "human_review",
        "record_decision",
    ]:
        assert name in nodes


def test_router_auto_accepts_when_no_rule_fails():
    rec = BY_ID["record_complete"]
    out = run_pipeline(
        record_id=rec["record_id"], title=rec["title"], document=doc_for("record_complete"), rules=[]
    )
    assert out["rule_ids_fired"] == []
    assert out["route"] == "auto_accept"
    assert out["audit_entry"]["event_type"] == "auto_accept_decision"


def test_router_sends_any_failed_rule_to_human_review():
    rec = BY_ID["record_missing_source"]
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_missing_source"),
        rules=[],
    )
    assert out["rule_ids_fired"] == ["R1"]
    assert out["route"] == "human_review"
    assert out["awaiting_review"] is True
    assert out.get("audit_entry") is None


def test_high_confidence_model_cannot_self_approve():
    rec = BY_ID["record_conflicting_amount"]
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_conflicting_amount"),
        rules=[],
    )
    assert all(f["confidence"] >= 0.8 for f in out["extraction"]["fields"].values() if f["value"])
    assert out["route"] == "human_review"
    assert out["rule_ids_fired"] == ["R3"]


def test_human_review_accept_edit_and_not_stated():
    rec = BY_ID["record_missing_source"]
    decision = {
        "reviewer": "test-reviewer",
        "field_decisions": {
            "financial_covenant_leverage_max": {"action": "not_stated"},
            "borrower_name": {"action": "edit", "value": "Example Borrower Holdings LLC"},
        },
    }
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_missing_source"),
        rules=[],
        reviewer_decision=decision,
    )
    assert out["awaiting_review"] is False
    assert out["reviewer"] == "test-reviewer"
    assert out["audit_entry"]["event_type"] == "reviewer_decision"
    assert out["audit_entry"]["after_values"]["financial_covenant_leverage_max"] is None
    assert "not stated in document" in out["audit_entry"]["reviewer_action"]


def test_accepting_missing_extraction_is_rejected():
    rec = BY_ID["record_missing_source"]
    with pytest.raises(ReviewDecisionError):
        run_pipeline(
            record_id=rec["record_id"],
            title=rec["title"],
            document=doc_for("record_missing_source"),
            rules=[],
            reviewer_decision={
                "reviewer": "test-reviewer",
                "field_decisions": {"financial_covenant_leverage_max": {"action": "accept"}},
            },
        )


def test_routing_and_decision_events_are_separate_and_seeded_marked(tmp_path, monkeypatch):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(log))
    rec = BY_ID["record_complete"]
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_complete"),
        rules=[],
        persist=True,
        system_generated=True,
        clock="2026-02-14T09:00:00Z",
    )
    entries = read_audit_log(log)
    assert [e["event_type"] for e in entries] == ["routing", "auto_accept_decision"]
    assert all(e["system_generated"] is True for e in entries)
    assert all(e["timestamp"] == "2026-02-14T09:00:00Z" for e in entries)
    assert entries[0]["rule_ids_fired"] == []
    assert entries[0]["route"] == "auto_accept"
    assert out["audit_entry"]["event_type"] == "auto_accept_decision"


def test_human_review_routing_event_is_separate_from_later_decision(tmp_path, monkeypatch):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(log))
    rec = BY_ID["record_missing_source"]
    first = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_missing_source"),
        rules=[],
        persist=True,
        system_generated=True,
        clock="2026-02-14T09:00:00Z",
    )
    assert first["route"] == "human_review"
    entries = read_audit_log(log)
    assert [e["event_type"] for e in entries] == ["routing"]
    assert entries[0]["rule_ids_fired"] == ["R1"]
    assert entries[0]["system_generated"] is True
    assert entries[0]["timestamp"] == "2026-02-14T09:00:00Z"

    second = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_missing_source"),
        rules=[],
        reviewer_decision={
            "reviewer": "test-reviewer",
            "field_decisions": {"financial_covenant_leverage_max": {"action": "not_stated"}},
        },
        precomputed_extraction=first["extraction"],
        persist=True,
        skip_routing_event=True,
        system_generated=False,
        clock="2026-03-01T12:30:00Z",
    )
    entries = read_audit_log(log)
    assert [e["event_type"] for e in entries] == ["routing", "reviewer_decision"]
    assert entries[1]["system_generated"] is False
    assert entries[1]["origin"] == "runtime"
    assert entries[1]["timestamp"] == "2026-03-01T12:30:00Z"
    assert entries[1]["reviewer"] == "test-reviewer"
    assert entries[1]["rule_ids_fired"] == ["R1"]
    assert second["audit_entry"]["event_type"] == "reviewer_decision"


def test_human_review_continuation_writes_only_decision_event(tmp_path, monkeypatch):
    log = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(log))
    rec = BY_ID["record_conflicting_amount"]
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_conflicting_amount"),
        rules=[],
        reviewer_decision={
            "reviewer": "test-reviewer",
            "field_decisions": {"facility_amount": {"action": "edit", "value": "USD 175,000,000"}},
        },
        persist=True,
        skip_routing_event=True,
    )
    entries = read_audit_log(log)
    assert [e["event_type"] for e in entries] == ["reviewer_decision"]
    assert out["audit_entry"]["before_values"]["facility_amount"] == "USD 150,000,000"
    assert out["audit_entry"]["after_values"]["facility_amount"] == "USD 175,000,000"
    assert out["audit_entry"]["rule_ids_fired"] == ["R3"]


def test_human_review_can_request_source_document_and_keeps_value():
    rec = BY_ID["record_conflicting_amount"]
    out = run_pipeline(
        record_id=rec["record_id"],
        title=rec["title"],
        document=doc_for("record_conflicting_amount"),
        rules=[],
        reviewer_decision={
            "reviewer": "test-reviewer",
            "field_decisions": {
                "facility_amount": {"action": "request_source_document"},
            },
        },
    )
    assert out["awaiting_review"] is False
    assert out["requested_source_documents"] == ["facility_amount"]
    entry = out["audit_entry"]
    assert entry["event_type"] == "reviewer_decision"
    assert entry["requested_source_documents"] == ["facility_amount"]
    assert entry["before_values"]["facility_amount"] == "USD 150,000,000"
    assert entry["after_values"]["facility_amount"] == "USD 150,000,000"
    assert "facility_amount" not in entry["changed_fields"]
    assert entry["field_actions"]["facility_amount"] == {
        "action": "request_source_document",
        "before": "USD 150,000,000",
        "after": "USD 150,000,000",
        "source_document_requested": True,
    }
    assert "requested source document for facility_amount" in entry["reviewer_action"]
    assert "accepted remaining 6 fields" in entry["reviewer_action"]
