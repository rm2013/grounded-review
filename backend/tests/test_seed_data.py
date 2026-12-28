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


def test_seeded_learning_heldout_split_is_28_12():
    golden = json.loads((ROOT / "data" / "golden_set.json").read_text())
    assert len(golden["split"]["learning"]) == 28
    assert len(golden["split"]["heldout"]) == 12
    assert {r["record_id"] for r in golden["records"] if r["split"] == "learning"} == set(
        golden["split"]["learning"]
    )


def test_at_least_three_gold_positives_have_no_r1_r5_trigger_by_design():
    """Held-out silent errors: the document needs review, yet R1-R5 all pass."""
    from app.extractors.mock import MockExtractor
    from app.rules import validate_extraction

    golden = json.loads((ROOT / "data" / "benchmark" / "golden_set.json").read_text())
    heldout = [r for r in golden["records"] if r["split"] == "heldout"]
    extractor = MockExtractor.baseline()
    silent = []
    for rec in heldout:
        doc = (ROOT / rec["document"]).read_text()
        validation = validate_extraction(doc, extractor.extract(doc))
        if rec["needs_review"] and validation.rule_ids_fired == []:
            silent.append(rec)
    assert len(silent) >= 3
    assert all(r["expected_rule_ids"] == [] for r in silent)


def test_benchmark_is_300_records_with_190_learning_and_110_heldout():
    golden = json.loads((ROOT / "data" / "benchmark" / "golden_set.json").read_text())
    records = golden["records"]
    assert golden["dataset"] == "benchmark"
    assert len(records) == 300
    assert len(golden["split"]["learning"]) == 190
    assert len(golden["split"]["heldout"]) == 110
    docs = sorted((ROOT / "data" / "benchmark" / "agreements").glob("*.txt"))
    assert len(docs) == 300
    for rec in records:
        assert rec["dataset"] == "benchmark"
        text = (ROOT / rec["document"]).read_text()
        assert text.startswith("SYNTHETIC DEMO - NOT REAL DATA")


def test_walkthrough_and_benchmark_sets_are_disjoint():
    walk = json.loads((ROOT / "data" / "golden_set.json").read_text())["records"]
    bench = json.loads((ROOT / "data" / "benchmark" / "golden_set.json").read_text())["records"]
    assert {r["record_id"] for r in walk}.isdisjoint({r["record_id"] for r in bench})
    assert {r["document"] for r in walk}.isdisjoint({r["document"] for r in bench})


def test_benchmark_checksums_detect_generator_drift():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "seed_data.py"), "--check"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SYNTHETIC DEMO - NOT REAL DATA" in result.stdout
    assert "Benchmark check OK" in result.stdout
    sums = ROOT / "data" / "benchmark" / "SHA256SUMS"
    lines = sums.read_text().strip().splitlines()
    assert len(lines) == 303  # 300 documents + golden_set + reviewer_corrections + proposals
    assert any(line.endswith("  golden_set.json") for line in lines)
    assert (ROOT / "data" / "benchmark" / "CHECKSUM").exists()
