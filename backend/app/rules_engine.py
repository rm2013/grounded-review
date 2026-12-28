"""Apply promoted deterministic rules on top of an extractor result.

Rules can be regexes that read a value directly from the document, or lookup /
normalization transformations that refine a model-extracted raw value. Any
field resolved by an enabled promoted rule carries rule provenance, not model
provenance.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import rules_registry_path
from app.core import FIELDS, normalize_field
from app.models import (
    ExtractedField,
    ExtractionResult,
    ExtractedValue,
    FieldProvenance,
    SourceSpan,
)
from app.spans import excerpt_line, section_for

DEFAULT_REGISTRY: dict[str, Any] = {
    "registry_version": 0,
    "ruleset_label": "rules-v0",
    "updated_at": None,
    "rules": [],
    "cycles": [],
    "history": [],
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_registry(path: Path | str | None = None, *, tolerate_missing: bool = True) -> dict[str, Any]:
    target = Path(path) if path else rules_registry_path()
    if not target.exists():
        if tolerate_missing:
            return deepcopy(DEFAULT_REGISTRY)
        raise FileNotFoundError(target)
    registry = json.loads(target.read_text(encoding="utf-8"))
    for key, value in DEFAULT_REGISTRY.items():
        registry.setdefault(key, deepcopy(value))
    return registry


def save_registry(registry: dict[str, Any], path: Path | str | None = None) -> Path:
    target = Path(path) if path else rules_registry_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def enabled_rules(registry: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not registry:
        return []
    return [
        rule
        for rule in registry.get("rules", [])
        if rule.get("status") == "promoted" and rule.get("enabled", False)
    ]


def _distinct_key(field: str, raw: str) -> str:
    try:
        normalized = normalize_field(field, raw)
    except ValueError:
        normalized = None
    return normalized if normalized is not None else raw.strip().lower()


def _regex_observations(rule: dict[str, Any], document: str) -> list[dict[str, Any]]:
    pattern = re.compile(rule["pattern"], re.IGNORECASE | re.MULTILINE)
    observations: list[dict[str, Any]] = []
    for match in pattern.finditer(document):
        groups = match.groupdict()
        raw = groups.get("value") if groups.get("value") is not None else match.group(0)
        raw = " ".join(str(raw).split())
        if not raw:
            continue
        observations.append(
            {
                "value": raw,
                "source_span": SourceSpan(
                    quote=excerpt_line(document, match.start()),
                    section=section_for(document, match.start()),
                ),
            }
        )
    return observations


def _value_rule_observation(
    rule: dict[str, Any], field_data: ExtractedField | None
) -> dict[str, Any] | None:
    if field_data is None or field_data.value is None:
        return None
    raw = field_data.value
    kind = rule.get("kind")
    if kind == "lookup":
        mapping = {str(k): str(v) for k, v in (rule.get("lookup") or {}).items()}
        mapped = mapping.get(raw)
        if mapped is None:
            mapped = mapping.get(raw.strip())
        if mapped is None:
            upper = raw.strip().upper()
            mapped = next((v for k, v in mapping.items() if k.upper() == upper), None)
        if mapped is None or mapped == raw:
            return None
        return {"value": mapped, "source_span": field_data.source_span}
    if kind == "normalization":
        regex = rule.get("regex")
        replacement = rule.get("replacement", "")
        if not regex:
            return None
        new_value = re.sub(regex, replacement, raw, flags=re.IGNORECASE)
        if new_value == raw or not new_value.strip():
            return None
        return {"value": new_value.strip(), "source_span": field_data.source_span}
    return None


def apply_rules_to_extraction(
    model_extraction: ExtractionResult | dict[str, Any],
    document: str,
    rules: list[dict[str, Any]] | None = None,
) -> ExtractionResult:
    """Overlay deterministic rules on a copy of the extractor output."""
    if isinstance(model_extraction, dict):
        extraction = ExtractionResult.model_validate(model_extraction)
    else:
        extraction = model_extraction.model_copy(deep=True)
    if not rules:
        return extraction

    observations: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for rule in rules:
        field = rule.get("field")
        if field not in FIELDS:
            continue
        kind = rule.get("kind", "regex")
        if kind == "regex":
            for obs in _regex_observations(rule, document):
                observations.setdefault(field, []).append((rule, obs))
        else:
            obs = _value_rule_observation(rule, extraction.fields.get(field))
            if obs is not None:
                observations.setdefault(field, []).append((rule, obs))

    applied_ids: list[str] = []
    for field, items in observations.items():
        primary_rule, primary_obs = items[0]
        primary_key = _distinct_key(field, primary_obs["value"])
        alternatives: list[ExtractedValue] = []
        seen_keys = {primary_key}
        for other_rule, other_obs in items[1:]:
            key = _distinct_key(field, other_obs["value"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            alternatives.append(
                ExtractedValue(value=other_obs["value"], source_span=other_obs.get("source_span"))
            )
        extraction.fields[field] = ExtractedField(
            value=primary_obs["value"],
            confidence=1.0,
            source_span=primary_obs.get("source_span") or SourceSpan(quote="", section=""),
            alternatives=alternatives,
            provenance=FieldProvenance(
                origin="rule",
                rule_id=primary_rule["id"],
                rule_version=int(primary_rule.get("version", 1)),
            ),
        )
        for rule, _obs in items:
            if rule["id"] not in applied_ids:
                applied_ids.append(rule["id"])
    extraction.rules_applied = applied_ids
    return extraction


def set_rule_enabled(
    rule_id: str,
    enabled: bool,
    *,
    actor: str = "ui",
    reason: str | None = None,
    path: Path | str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Enable or disable a promoted rule and bump the registry version."""
    registry = load_registry(path)
    rule = next((r for r in registry["rules"] if r.get("id") == rule_id), None)
    if rule is None:
        raise KeyError(f"Unknown rule: {rule_id}")
    if rule.get("status") != "promoted":
        raise ValueError(f"Rule {rule_id} was not promoted and cannot be enabled")
    if bool(rule.get("enabled", False)) == bool(enabled):
        return registry
    timestamp = now or utc_now_iso()
    rule["enabled"] = bool(enabled)
    rule.setdefault("history", []).append(
        {
            "event": "enabled" if enabled else "disabled",
            "at": timestamp,
            "actor": actor,
            "reason": reason or ("rollback" if not enabled else "toggle"),
            "registry_version": int(registry.get("registry_version", 0)) + 1,
        }
    )
    if not enabled:
        rule["disabled_at"] = timestamp
        rule["disabled_by"] = actor
    else:
        rule["disabled_at"] = None
        rule["disabled_by"] = None
    registry["registry_version"] = int(registry.get("registry_version", 0)) + 1
    registry["updated_at"] = timestamp
    registry.setdefault("history", []).append(
        {
            "event": "rule_enabled" if enabled else "rule_disabled",
            "rule_id": rule_id,
            "at": timestamp,
            "actor": actor,
            "registry_version": registry["registry_version"],
        }
    )
    save_registry(registry, path)
    return registry
