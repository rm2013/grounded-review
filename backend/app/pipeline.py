"""The complete LangGraph pipeline for grounded-review.

Nodes: ingest -> extract -> validate -> route -> (auto_accept | human_review)
       -> record_decision

The route is decided only by deterministic rule results. An extractor may
return values and confidence, but it has no route or approval input.
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.audit import append_audit_entry, utc_now_iso
from app.config import confidence_threshold, extractor_name as configured_extractor_name
from app.core import FIELDS
from app.extractors.mock import MockExtractor
from app.models import (
    ExtractedField,
    ExtractionResult,
    FieldDecision,
    ReviewDecision,
    ReviewDecisionError,
)
from app.rules import validate_extraction
from app.rules_engine import apply_rules_to_extraction, enabled_rules, load_registry

_UNSET = object()


class PipelineState(TypedDict, total=False):
    record_id: str
    title: str
    document: str
    extractor_name: str
    extractor: Any
    rules: Any
    threshold: float
    extraction: dict[str, Any]
    validation: dict[str, Any]
    route: str
    rule_ids_fired: list[str]
    final_values: dict[str, str | None]
    reviewer_decision: Any
    reviewer: str | None
    reviewer_action: str | None
    before_values: dict[str, str | None]
    changed_fields: dict[str, Any]
    field_actions: dict[str, Any]
    requested_source_documents: list[str]
    audit_entry: dict[str, Any] | None
    awaiting_review: bool
    persist: bool
    skip_routing_event: bool
    system_generated: bool
    clock: str | None
    enable_r6: bool | None


def _extract_fields(extraction: ExtractionResult) -> dict[str, str | None]:
    return {field: extraction.fields[field].value for field in FIELDS}


def ingest_node(state: PipelineState) -> dict[str, Any]:
    return {"record_id": state["record_id"], "title": state.get("title", state["record_id"])}


def extract_node(state: PipelineState) -> dict[str, Any]:
    if state.get("extraction"):
        return {"extraction": state["extraction"]}
    document = state["document"]
    extractor = state.get("extractor")
    if extractor is None:
        name = state.get("extractor_name") or configured_extractor_name()
        if name == "claude":
            from app.extractors.claude import ClaudeExtractor

            extractor = ClaudeExtractor()
        else:
            extractor = MockExtractor.active()
    model_extraction = extractor.extract(document)
    if "rules" in state:
        rules = state.get("rules") or []
    else:
        rules = enabled_rules(load_registry())
    extraction = apply_rules_to_extraction(model_extraction, document, rules)
    return {"extraction": extraction.model_dump()}


def r6_enabled_in_rules(rules: list[dict[str, Any]] | None) -> bool:
    return any(
        r.get("id") == "R6"
        and r.get("status") == "promoted"
        and bool(r.get("enabled", True))
        for r in (rules or [])
    )


def validate_node(state: PipelineState) -> dict[str, Any]:
    extraction = ExtractionResult.model_validate(state["extraction"])
    threshold = float(state.get("threshold", confidence_threshold()))
    if state.get("enable_r6") is not None:
        include_r6 = bool(state["enable_r6"])
    elif "rules" in state:
        include_r6 = r6_enabled_in_rules(state.get("rules") or [])
    else:
        include_r6 = r6_enabled_in_rules(enabled_rules(load_registry()))
    validation = validate_extraction(
        state["document"], extraction, threshold=threshold, include_r6=include_r6
    )
    return {"validation": validation.model_dump()}


def _audit_header(state: PipelineState, event_type: str) -> dict[str, Any]:
    timestamp = state.get("clock") or utc_now_iso()
    system_generated = bool(state.get("system_generated", False))
    return {
        "event_type": event_type,
        "timestamp": timestamp,
        "record_id": state["record_id"],
        "title": state.get("title", state["record_id"]),
        "system_generated": system_generated,
        "origin": "seeded_system" if system_generated else "runtime",
    }


def route_node(state: PipelineState) -> dict[str, Any]:
    fired = list(state["validation"]["rule_ids_fired"])
    route = "human_review" if fired else "auto_accept"
    if state.get("persist", False) and not state.get("skip_routing_event", False):
        entry = _audit_header(state, "routing")
        entry.update(
            {
                "rule_ids_fired": fired,
                "route": route,
                "reviewer": None,
                "reviewer_action": None,
                "before_values": None,
                "after_values": None,
                "changed_fields": {},
            }
        )
        append_audit_entry(entry)
    return {"route": route, "rule_ids_fired": fired}


def auto_accept_node(state: PipelineState) -> dict[str, Any]:
    extraction = ExtractionResult.model_validate(state["extraction"])
    values = _extract_fields(extraction)
    return {
        "final_values": values,
        "before_values": dict(values),
        "changed_fields": {},
        "field_actions": {},
        "reviewer": None,
        "reviewer_action": "auto_accept (deterministic: no rule failed)",
    }


def _describe_review_action(decision: ReviewDecision, changed: dict[str, Any]) -> str:
    parts: list[str] = []
    for field in FIELDS:
        fd = decision.field_decisions.get(field)
        if fd is None or fd.action == "accept":
            continue
        if fd.action == "edit":
            parts.append(f"edited {field} to '{fd.value}'")
        elif fd.action == "not_stated":
            parts.append(f"marked {field} as not stated in document")
        elif fd.action == "request_source_document":
            parts.append(f"requested source document for {field}")
    remaining = len(FIELDS) - sum(
        1
        for f in FIELDS
        if f in decision.field_decisions and decision.field_decisions[f].action != "accept"
    )
    if not parts:
        return "accepted all extracted values"
    if remaining:
        parts.append(f"accepted remaining {remaining} fields")
    return "; ".join(parts)


def human_review_node(state: PipelineState) -> dict[str, Any]:
    decision_payload = state.get("reviewer_decision")
    if not decision_payload:
        return {"awaiting_review": True}
    decision = (
        decision_payload
        if isinstance(decision_payload, ReviewDecision)
        else ReviewDecision.model_validate(decision_payload)
    )
    unknown = [f for f in decision.field_decisions if f not in FIELDS]
    if unknown:
        raise ReviewDecisionError("Unknown field(s): " + ", ".join(unknown))
    extraction = ExtractionResult.model_validate(state["extraction"])
    before = _extract_fields(extraction)
    final: dict[str, str | None] = {}
    changed: dict[str, Any] = {}
    field_actions: dict[str, Any] = {}
    requested_documents: list[str] = []
    for field in FIELDS:
        fd: FieldDecision = decision.field_decisions.get(field) or FieldDecision(action="accept")
        old = before.get(field)
        if fd.action == "accept":
            if old is None:
                raise ReviewDecisionError(
                    f"{field}: no extracted value to accept; edit it or mark it 'not stated in document'"
                )
            new = old
        elif fd.action == "edit":
            if not fd.value or not str(fd.value).strip():
                raise ReviewDecisionError(f"{field}: 'edit' requires a non-empty value")
            new = str(fd.value).strip()
        elif fd.action == "not_stated":
            new = None
        elif fd.action == "request_source_document":
            # Keep any extracted value in place, but record that the field is
            # unresolved until the source document is supplied.
            new = old
            requested_documents.append(field)
        else:  # pragma: no cover - Pydantic rejects unknown actions
            raise ReviewDecisionError(f"{field}: unsupported action {fd.action!r}")
        final[field] = new
        field_actions[field] = {
            "action": fd.action,
            "before": old,
            "after": new,
            "source_document_requested": fd.action == "request_source_document",
        }
        if new != old:
            changed[field] = {"before": old, "after": new}
    return {
        "awaiting_review": False,
        "final_values": final,
        "before_values": before,
        "changed_fields": changed,
        "field_actions": field_actions,
        "requested_source_documents": requested_documents,
        "reviewer": decision.reviewer,
        "reviewer_action": _describe_review_action(decision, changed),
    }


def record_decision_node(state: PipelineState) -> dict[str, Any]:
    if state.get("awaiting_review"):
        return {"audit_entry": None}
    route = state.get("route")
    if route == "human_review" and not state.get("reviewer_decision"):
        return {"audit_entry": None}
    extraction = ExtractionResult.model_validate(state["extraction"])
    raw_values = _extract_fields(extraction)
    before = state.get("before_values") if state.get("before_values") is not None else raw_values
    after = state.get("final_values") if state.get("final_values") is not None else raw_values
    event_type = "auto_accept_decision" if route == "auto_accept" else "reviewer_decision"
    entry = _audit_header(state, event_type)
    entry.update(
        {
            "rule_ids_fired": list(state.get("rule_ids_fired", [])),
            "route": route,
            "reviewer": state.get("reviewer") if route == "human_review" else None,
            "reviewer_action": state.get("reviewer_action"),
            "before_values": before,
            "after_values": after,
            "changed_fields": state.get("changed_fields") or {},
            "field_actions": state.get("field_actions") or {},
            "requested_source_documents": state.get("requested_source_documents") or [],
            "final_decision": "auto_accepted" if route == "auto_accept" else "review_completed",
        }
    )
    if state.get("persist", False):
        append_audit_entry(entry)
    return {"audit_entry": entry}


def _after_human_review(state: PipelineState) -> str:
    return "record_decision" if state.get("reviewer_decision") else "end"


def build_pipeline_graph():
    graph = StateGraph(PipelineState)
    graph.add_node("ingest", ingest_node)
    graph.add_node("extract", extract_node)
    graph.add_node("validate", validate_node)
    graph.add_node("route", route_node)
    graph.add_node("auto_accept", auto_accept_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("record_decision", record_decision_node)

    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "extract")
    graph.add_edge("extract", "validate")
    graph.add_edge("validate", "route")
    graph.add_conditional_edges(
        "route",
        lambda state: state["route"],
        {"auto_accept": "auto_accept", "human_review": "human_review"},
    )
    graph.add_edge("auto_accept", "record_decision")
    graph.add_conditional_edges(
        "human_review",
        _after_human_review,
        {"record_decision": "record_decision", "end": END},
    )
    graph.add_edge("record_decision", END)
    return graph.compile()


PIPELINE_GRAPH = build_pipeline_graph()


def run_pipeline(
    *,
    record_id: str,
    title: str,
    document: str,
    extractor: Any = None,
    extractor_name: str | None = None,
    rules: Any = _UNSET,
    reviewer_decision: ReviewDecision | dict[str, Any] | None = None,
    precomputed_extraction: ExtractionResult | dict[str, Any] | None = None,
    persist: bool = False,
    skip_routing_event: bool = False,
    system_generated: bool = False,
    clock: str | None = None,
    threshold: float | None = None,
    enable_r6: bool | None = None,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "record_id": record_id,
        "title": title,
        "document": document,
        "extractor": extractor,
        "extractor_name": extractor_name or configured_extractor_name(),
        "threshold": threshold if threshold is not None else confidence_threshold(),
        "persist": persist,
        "skip_routing_event": skip_routing_event,
        "system_generated": system_generated,
        "clock": clock,
    }
    if enable_r6 is not None:
        state["enable_r6"] = enable_r6
    if rules is not _UNSET:
        state["rules"] = rules
    if reviewer_decision is not None:
        state["reviewer_decision"] = reviewer_decision
    if precomputed_extraction is not None:
        state["extraction"] = (
            precomputed_extraction.model_dump()
            if isinstance(precomputed_extraction, ExtractionResult)
            else precomputed_extraction
        )
    return dict(PIPELINE_GRAPH.invoke(state))


def review_decision_from_payload(payload: dict[str, Any]) -> ReviewDecision:
    """Validate an API review payload and raise ReviewDecisionError on bad input."""
    try:
        decision = ReviewDecision.model_validate(payload)
    except Exception as exc:  # Pydantic validation error
        raise ReviewDecisionError(str(exc)) from exc
    for field, fd in decision.field_decisions.items():
        if field not in FIELDS:
            raise ReviewDecisionError(f"Unknown field: {field}")
        if fd.action == "edit" and (not fd.value or not str(fd.value).strip()):
            raise ReviewDecisionError(f"{field}: 'edit' requires a non-empty value")
    return decision
