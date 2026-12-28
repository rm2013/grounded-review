import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_corpus_is_complete_and_synthetic():
    golden = json.loads((ROOT / "data" / "golden_set.json").read_text())
    records = golden["records"]
    assert golden["synthetic"] is True
    assert golden["banner"] == "SYNTHETIC DEMO - NOT REAL DATA"
    assert len(records) == 40
    docs = sorted((ROOT / "data" / "agreements").glob("*.txt"))
    assert len(docs) == 40
    for rec in records:
        text = (ROOT / rec["document"]).read_text()
        assert text.startswith("SYNTHETIC DEMO - NOT REAL DATA")
        assert len(text.split()) >= 280


def test_named_records_and_gold_outcomes():
    records = {
        r["record_id"]: r
        for r in json.loads((ROOT / "data" / "golden_set.json").read_text())["records"]
    }
    assert records["record_complete"]["needs_review"] is False
    assert all(v is not None for v in records["record_complete"]["expected_fields"].values())
    assert records["record_missing_source"]["needs_review"] is True
    assert records["record_missing_source"]["expected_fields"]["financial_covenant_leverage_max"] is None
    assert records["record_missing_source"]["expected_rule_ids"] == ["R1"]


def test_at_least_three_gold_positives_have_no_r1_r5_trigger_by_design():
    """The 'silent error' records: clean by every rule but the model misses a phrase."""
    records = json.loads((ROOT / "data" / "golden_set.json").read_text())["records"]
    silent = [
        r
        for r in records
        if r["needs_review"] is False and r["record_id"] in {
            "record_applicable_rate_alpha",
            "record_original_amount_alpha",
            "record_phrase_alpha",
            "record_prose_law_alpha",
        }
    ]
    assert len(silent) == 4
    assert all(r["expected_rule_ids"] == [] for r in silent)
