"""Offline deterministic mock extractor.

The extractor is deliberately imperfect and pattern-based. It never returns a
route or approval: validation rules decide routing. Promoted deterministic
rules are applied later by rules_engine, not here.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.config import mock_active_path, mock_baseline_path
from app.core import FIELDS, normalize_field
from app.models import ExtractedField, ExtractionResult, ExtractedValue, FieldProvenance, SourceSpan
from app.spans import excerpt_line as _excerpt_line
from app.spans import section_for

DEFAULT_CONFIG: dict[str, Any] = {
    "version": "mock-v1",
    "base_confidence": 0.96,
    "ambiguous_confidence": 0.55,
    "ambiguous_markers": ["approximately", "about", "up to", "estimated", "as amended"],
    "field_phrases": {
        "borrower_name": ["Borrower Name", "Borrower"],
        "facility_amount": ["Facility Amount", "Total Commitments", "principal amount of the Loan"],
        "currency": ["Currency"],
        "maturity_date": ["Maturity Date", "Stated Maturity"],
        "interest_rate_margin": ["Interest Rate Margin", "Applicable Margin"],
        "governing_law": ["Governing Law"],
        "financial_covenant_leverage_max": [
            "Financial Covenant Leverage Maximum",
            "Maximum Total Leverage Ratio",
            "Maximum Leverage Ratio",
        ],
    },
    "phrase_mappings": [],
}


def field_pattern(field: str, phrase: str) -> re.Pattern[str]:
    label = re.escape(phrase)
    flags = re.IGNORECASE | re.MULTILINE
    if field in {"borrower_name", "governing_law"}:
        pattern = rf"{label}\s*(?::|\|)\s*(?P<value>[^|\n]+?)\s*(?:\||$)"
    elif field == "currency":
        pattern = (
            rf"{label}\s*(?::|\|)\s*"
            r"(?P<value>U\.S\. dollars|US dollars|US\$|USD|Euros?|EUR|€|GBP|£|\$)"
        )
    elif field == "maturity_date":
        pattern = (
            rf"{label}\s*(?::|\|)\s*"
            r"(?P<value>\d{4}-\d{2}-\d{2}|[A-Za-z]+\s+\d{1,2},\s+\d{4}|"
            r"\d{1,2}\s+[A-Za-z]+\s+\d{4}|\d{1,2}/\d{1,2}/\d{4})"
        )
    elif field == "interest_rate_margin":
        pattern = rf"{label}\s*(?::|\|)\s*(?P<value>\d+(?:\.\d+)?\s*%)"
    elif field == "facility_amount":
        pattern = (
            rf"{label}(?:\s*(?::|\|)\s*|\s+(?:is|of)\s+|\s+)"
            r"(?:(?:approximately|about|up to|estimated)\s+)?"
            r"(?P<value>(?:US\$|USD|EUR|€|GBP|£|\$)\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?|"
            r"\d{1,3}(?:,\d{3})*(?:\.\d+)?)"
        )
    elif field == "financial_covenant_leverage_max":
        pattern = (
            rf"{label}(?:\s*(?::|\|)\s*|\s+(?:is|of)\s+|\s+)"
            r"(?P<value>\d+(?:\.\d+)?\s*(?:x|:1\.00|to 1\.00))"
        )
    else:
        raise ValueError(f"unknown field {field}")
    return re.compile(pattern, flags)


class MockExtractor:
    name = "mock"

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = json.loads(json.dumps(config or DEFAULT_CONFIG))
        self.version = str(self.config.get("version", "mock-v1"))
        self.base_confidence = float(self.config.get("base_confidence", 0.96))
        self.ambiguous_confidence = float(self.config.get("ambiguous_confidence", 0.55))
        markers = self.config.get("ambiguous_markers") or DEFAULT_CONFIG["ambiguous_markers"]
        self.ambiguous_re = re.compile(
            r"\b(?:" + "|".join(re.escape(m) for m in markers) + r")\b", re.IGNORECASE
        )

    @classmethod
    def from_file(cls, path: Path | str) -> "MockExtractor":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def baseline(cls) -> "MockExtractor":
        path = mock_baseline_path()
        if path.exists():
            return cls.from_file(path)
        return cls()

    @classmethod
    def active(cls) -> "MockExtractor":
        path = mock_active_path()
        if path.exists():
            return cls.from_file(path)
        return cls.baseline()

    def _phrases_for(self, field: str) -> list[str]:
        base = list((self.config.get("field_phrases") or {}).get(field, []))
        for mapping in self.config.get("phrase_mappings") or []:
            if mapping.get("field") == field and mapping.get("phrase"):
                base.append(str(mapping["phrase"]))
        # Longest first avoids a shorter label shadowing a longer one.
        return sorted(dict.fromkeys(base), key=len, reverse=True)

    # Deterministic per-field offsets plus a stable hash-based jitter make the
    # mock confidence realistic rather than one constant for every field.
    FIELD_CONFIDENCE_OFFSETS: dict[str, float] = {
        "borrower_name": -0.02,
        "facility_amount": -0.01,
        "currency": 0.01,
        "maturity_date": -0.02,
        "interest_rate_margin": -0.01,
        "governing_law": -0.05,
        "financial_covenant_leverage_max": -0.03,
    }

    def _confidence(self, field: str, quote: str) -> float:
        if self.ambiguous_re.search(quote):
            return self.ambiguous_confidence
        digest = int(
            hashlib.sha256(f"{field}|{quote}".encode("utf-8")).hexdigest()[:8], 16
        )
        jitter = ((digest % 9) - 4) * 0.01
        value = (
            self.base_confidence
            + self.FIELD_CONFIDENCE_OFFSETS.get(field, 0.0)
            + jitter
        )
        return round(max(0.84, min(0.99, value)), 2)

    def _matches_for(self, field: str, document: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen: set[tuple[int, str]] = set()
        for phrase in self._phrases_for(field):
            pattern = field_pattern(field, phrase)
            for match in pattern.finditer(document):
                raw = " ".join(match.group("value").split())
                if not raw:
                    continue
                key = (match.start("value"), raw)
                if key in seen:
                    continue
                seen.add(key)
                quote = _excerpt_line(document, match.start("value"))
                found.append(
                    {
                        "start": match.start("value"),
                        "value": raw,
                        "confidence": self._confidence(field, quote),
                        "source_span": {
                            "quote": quote,
                            "section": section_for(document, match.start("value")),
                        },
                    }
                )
        found.sort(key=lambda c: c["start"])
        return found

    def extract(self, document: str) -> ExtractionResult:
        fields: dict[str, ExtractedField] = {}
        provenance = FieldProvenance(origin="model", extractor=self.name, version=self.version)
        for field in FIELDS:
            matches = self._matches_for(field, document)
            if not matches:
                fields[field] = ExtractedField(
                    value=None,
                    confidence=0.0,
                    source_span=None,
                    alternatives=[],
                    provenance=provenance,
                )
                continue
            primary = matches[0]
            try:
                primary_norm = normalize_field(field, primary["value"])
            except ValueError:
                primary_norm = primary["value"].strip().lower()
            alternatives: list[ExtractedValue] = []
            for other in matches[1:]:
                try:
                    other_norm = normalize_field(field, other["value"])
                except ValueError:
                    other_norm = other["value"].strip().lower()
                if other_norm != primary_norm:
                    alternatives.append(
                        ExtractedValue(
                            value=other["value"],
                            source_span=SourceSpan(**other["source_span"]),
                        )
                    )
            fields[field] = ExtractedField(
                value=primary["value"],
                confidence=primary["confidence"],
                source_span=SourceSpan(**primary["source_span"]),
                alternatives=alternatives,
                provenance=provenance,
            )
        return ExtractionResult(
            extractor=self.name,
            extractor_version=self.version,
            fields=fields,
        )
