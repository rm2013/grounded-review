import json
from pathlib import Path

import pytest

from app.core import FIELDS, NormalizationError, normalize_field
from app.extractors.mock import MockExtractor
from app.models import ExtractionResult, ExtractedField, ExtractedValue, SourceSpan
from app.rules import RULES, validate_extraction

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = json.loads((ROOT / "data" / "golden_set.json").read_text())["records"]
BY_ID = {r["record_id"]: r for r in GOLDEN}
BENCH_GOLDEN = json.loads(
    (ROOT / "data" / "benchmark" / "golden_set.json").read_text()
)["records"]
BENCH_BY_ID = {r["record_id"]: r for r in BENCH_GOLDEN}


def test_rule_catalog_has_ids_and_plain_english_descriptions():
    assert [r.rule_id for r in RULES] == ["R1", "R2", "R3", "R4", "R5", "R6"]
    for rule in RULES:
        assert rule.name
        assert len(rule.description) > 20


def _record(record_id):
    rec = BY_ID.get(record_id) or BENCH_BY_ID[record_id]
    doc = (ROOT / rec["document"]).read_text()
    return doc, MockExtractor.baseline().extract(doc)


def test_r6_is_off_by_default_and_fires_on_silent_footnote():
    doc, result = _record("bench_h_silent_leverage_01")
    assert validate_extraction(doc, result).rule_ids_fired == []
    validation = validate_extraction(doc, result, include_r6=True)
    assert validation.rule_ids_fired == ["R6"]
    check = next(c for c in validation.checks if c.rule_id == "R6")
    assert check.passed is False
    assert "Footnote 1" in check.details
    assert check.affected_fields == []


def test_r6_fires_on_benign_numeric_footnote_false_positive():
    doc, result = _record("bench_h_benign_footnote_01")
    assert validate_extraction(doc, result).rule_ids_fired == []
    assert validate_extraction(doc, result, include_r6=True).rule_ids_fired == ["R6"]


def test_r6_does_not_fire_on_clean_document():
    doc, result = _good_result()
    validation = validate_extraction(doc, result, include_r6=True)
    assert validation.rule_ids_fired == []
    assert next(c for c in validation.checks if c.rule_id == "R6").passed is True


def test_normalization_variants():
    assert normalize_field("currency", "US$") == "USD"
    assert normalize_field("currency", "€") == "EUR"
    assert normalize_field("currency", "£") == "GBP"
    assert normalize_field("maturity_date", "September 30, 2030") == "2030-09-30"
    assert normalize_field("maturity_date", "30 September 2031") == "2031-09-30"
    assert normalize_field("maturity_date", "09/30/2030") == "2030-09-30"
    assert normalize_field("facility_amount", "US$ 250,000,000") == "250000000.00"
    assert normalize_field("interest_rate_margin", "3.25%") == "3.25"
    assert normalize_field("financial_covenant_leverage_max", "3.50x") == "3.50"
    assert normalize_field("governing_law", "the State of New York.") == "New York"
    with pytest.raises(NormalizationError):
        normalize_field("maturity_date", "30/09/2030")
    with pytest.raises(NormalizationError):
        normalize_field("currency", "XBT")


def _good_result():
    doc = (ROOT / BY_ID["record_complete"]["document"]).read_text()
    return doc, MockExtractor.baseline().extract(doc)


def test_r1_required_field_present_fails_when_any_field_missing():
    doc, result = _good_result()
    result.fields["governing_law"] = ExtractedField(value=None, confidence=0.0)
    validation = validate_extraction(doc, result)
    check = next(c for c in validation.checks if c.rule_id == "R1")
    assert check.passed is False
    assert check.affected_fields == ["governing_law"]
    assert validation.rule_ids_fired == ["R1"]


def test_r2_source_span_must_appear_literally():
    doc, result = _good_result()
    result.fields["borrower_name"].source_span = SourceSpan(
        quote="This sentence is not in the document.", section="Section 1.01 Parties"
    )
    validation = validate_extraction(doc, result)
    check = next(c for c in validation.checks if c.rule_id == "R2")
    assert check.passed is False
    assert check.affected_fields == ["borrower_name"]
    assert validation.rule_ids_fired == ["R2"]


def test_r2_passes_for_literal_span():
    doc, result = _good_result()
    validation = validate_extraction(doc, result)
    assert next(c for c in validation.checks if c.rule_id == "R2").passed is True


def test_r3_conflicting_duplicate_values():
    doc, result = _good_result()
    result.fields["facility_amount"].alternatives = [
        ExtractedValue(
            value="USD 999,000,000",
            source_span=SourceSpan(quote="Facility Amount: USD 999,000,000", section="Section 2"),
        )
    ]
    validation = validate_extraction(doc, result)
    check = next(c for c in validation.checks if c.rule_id == "R3")
    assert check.passed is False
    assert check.affected_fields == ["facility_amount"]
    assert "conflicting" in check.details.lower()


def test_r3_same_duplicate_value_is_not_a_conflict():
    doc, result = _good_result()
    result.fields["facility_amount"].alternatives = [
        ExtractedValue(
            value="USD 250,000,000",
            source_span=SourceSpan(quote="Facility Amount: USD 250,000,000", section="Section 2"),
        )
    ]
    validation = validate_extraction(doc, result)
    assert next(c for c in validation.checks if c.rule_id == "R3").passed is True


def test_r4_confidence_threshold():
    doc, result = _good_result()
    result.fields["facility_amount"].confidence = 0.55
    validation = validate_extraction(doc, result, threshold=0.80)
    check = next(c for c in validation.checks if c.rule_id == "R4")
    assert check.passed is False
    assert check.affected_fields == ["facility_amount"]
    assert "0.55" in check.details
    # A different configured threshold changes the result.
    assert validate_extraction(doc, result, threshold=0.50).rule_ids_fired == []


def test_r5_currency_and_date_normalize():
    doc, result = _good_result()
    result.fields["maturity_date"].value = "30/09/2030"
    validation = validate_extraction(doc, result)
    check = next(c for c in validation.checks if c.rule_id == "R5")
    assert check.passed is False
    assert check.affected_fields == ["maturity_date"]
    assert validation.rule_ids_fired == ["R5"]


def test_r5_currency_failure():
    doc, result = _good_result()
    result.fields["currency"].value = "XBT"
    validation = validate_extraction(doc, result)
    check = next(c for c in validation.checks if c.rule_id == "R5")
    assert check.passed is False
    assert check.affected_fields == ["currency"]


def test_golden_complete_passes_all_rules():
    doc, result = _good_result()
    validation = validate_extraction(doc, result)
    assert validation.rule_ids_fired == []
    assert all(c.passed for c in validation.checks)


def test_golden_missing_source_fires_r1_only():
    rec = BY_ID["record_missing_source"]
    doc = (ROOT / rec["document"]).read_text()
    validation = validate_extraction(doc, MockExtractor.baseline().extract(doc))
    assert validation.rule_ids_fired == ["R1"]
    assert validation.missing_fields == ["financial_covenant_leverage_max"]


@pytest.mark.parametrize(
    "record_id,expected_rules",
    [
        ("record_conflicting_amount", ["R3"]),
        ("record_conflicting_margin", ["R3"]),
        ("record_ambiguous_amount", ["R4"]),
        ("record_as_amended", ["R4"]),
        ("record_table_footnote", ["R3"]),
        ("record_ambiguous_date", ["R5"]),
        ("record_missing_governing_law", ["R1"]),
    ],
)
def test_golden_failure_modes_fire_declared_rules(record_id, expected_rules):
    rec = BY_ID[record_id]
    doc = (ROOT / rec["document"]).read_text()
    validation = validate_extraction(doc, MockExtractor.baseline().extract(doc))
    assert validation.rule_ids_fired == expected_rules
