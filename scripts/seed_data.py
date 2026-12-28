#!/usr/bin/env python3
"""Generate the synthetic 40-record corpus and the golden set.

Everything in this repository is fictional. This script uses a fixed seed and
fixed timestamps so that re-running it reproduces the committed data exactly.
"""
from __future__ import annotations

import json
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER  # noqa: E402
from app.core import FIELDS, normalize_field  # noqa: E402

SEED = 20260214
DATA_DIR = ROOT / "data"
DOC_DIR = DATA_DIR / "agreements"
RUNTIME_DIR = DATA_DIR / "runtime"
SEED_CLOCK = "2026-02-14T09:00:00Z"

BORROWERS = [
    "Example Borrower Holdings LLC",
    "Harborlight Manufacturing LLC",
    "Juniper Ridge Foods Inc.",
    "Alder and Finch Logistics LLC",
    "Blue Harbor Senior Care LLC",
    "Cedarline Software Corp.",
    "Marlowe Street Retail LLC",
    "Quarry Lane Energy Services LLC",
    "Summit Kettle Brewing Co.",
    "Willow Bend Medical Group LLC",
    "Lantern Bay Marine Supply LLC",
    "Orchard Gate Property Group LLC",
    "Sable Creek Textiles Inc.",
    "Tidewater Drafting Services LLC",
    "Kestrel Point Diagnostics LLC",
    "Juniper Lantern Studios LLC",
    "Copper Finch Hardware Co.",
    "Meadowline Transport LLC",
    "Pinecrest Sample Foods Inc.",
    "Brookmere Dental Partners LLC",
]

LENDERS = [
    "Northwind Lending Partners",
    "Fable Ridge Credit Union",
    "Meridian Sample Bank",
    "Cobalt Harbor Trust",
]

CURRENCY_AMOUNT_FORMS = {
    "USD": ["USD {n}", "US$ {n}", "$ {n}"],
    "EUR": ["EUR {n}", "€ {n}"],
    "GBP": ["GBP {n}", "£ {n}"],
}
CURRENCY_RAW_FORMS = {
    "USD": ["USD", "US$", "USD"],
    "EUR": ["EUR", "€", "EUR"],
    "GBP": ["GBP", "£", "GBP"],
}
DATES = [
    "September 30, 2030",
    "30 September 2031",
    "2030-12-31",
    "09/30/2030",
    "June 30, 2032",
    "31 December 2030",
    "2032-01-15",
    "12/31/2031",
]
LAWS = ["New York", "Delaware", "California", "Texas", "Oregon"]
MARGINS = [3.25, 2.75, 4.00, 3.10, 3.75, 4.25, 2.95]


def money(n: int) -> str:
    return f"{n:,}"


def field_values(
    index: int,
    *,
    seed_offset: int = 0,
    amount: int | None = None,
    currency: str | None = None,
    date: str | None = None,
    margin: float | None = None,
    law: str | None = None,
    leverage: float | None = None,
) -> dict:
    rng = random.Random(SEED + seed_offset + index * 97)
    ccy = currency or rng.choice(["USD", "USD", "USD", "EUR", "GBP"])
    borrower = BORROWERS[index % len(BORROWERS)]
    amount = amount if amount is not None else rng.choice(
        [45_000_000, 60_000_000, 75_000_000, 90_000_000, 110_000_000, 125_000_000, 140_000_000]
    )
    date = date or DATES[index % len(DATES)]
    margin = margin if margin is not None else MARGINS[index % len(MARGINS)]
    law = law or LAWS[index % len(LAWS)]
    leverage = leverage if leverage is not None else [3.00, 3.25, 3.50, 3.75, 4.00][index % 5]
    amount_form = CURRENCY_AMOUNT_FORMS[ccy][index % len(CURRENCY_AMOUNT_FORMS[ccy])]
    return {
        "borrower_name": borrower,
        "facility_amount_raw": amount_form.format(n=money(amount)),
        "currency_raw": CURRENCY_RAW_FORMS[ccy][index % len(CURRENCY_RAW_FORMS[ccy])],
        "currency": ccy,
        "maturity_date_raw": date,
        "interest_rate_margin_raw": f"{margin:.2f}%",
        "governing_law_raw": law,
        "leverage_raw": f"{leverage:.2f}x",
        "lender": LENDERS[index % len(LENDERS)],
        "closing_date": f"January {10 + (index % 18)}, 2026",
    }


def gold_from(fields: dict, overrides: dict | None = None) -> dict:
    gold = {}
    overrides = overrides or {}
    for field in FIELDS:
        if field in overrides:
            gold[field] = overrides[field]
            continue
        raw_key = {
            "borrower_name": "borrower_name",
            "facility_amount": "facility_amount_raw",
            "currency": "currency_raw",
            "maturity_date": "maturity_date_raw",
            "interest_rate_margin": "interest_rate_margin_raw",
            "governing_law": "governing_law_raw",
            "financial_covenant_leverage_max": "leverage_raw",
        }[field]
        gold[field] = normalize_field(field, fields[raw_key])
    if overrides:
        gold.update(overrides)
    return gold


def boilerplate(fields: dict, rng: random.Random) -> list[str]:
    borrower = fields["borrower_name"]
    lender = fields["lender"]
    clauses = [
        "General Provisions",
        (
            "1. This excerpt is a fictional illustration prepared for grounded-review. "
            "It does not create any obligation, is not legal advice, and does not describe any real transaction."
        ),
        (
            f"2. {borrower} shall deliver to {lender} the notices and compliance certificates described in this excerpt. "
            "No provision of this excerpt is a commitment to lend by any real person or entity."
        ),
        (
            "3. Capitalized terms that are not defined in this excerpt have the meanings given in the closing checklist. "
            "All amounts, dates and parties in this excerpt are stated solely for the fictional example."
        ),
        (
            "4. Notices to the Borrower shall be sent to the Borrower's principal office in Example City, State of Example. "
            "Notices to the Lender shall be sent to the Lender's credit administration office, Attention: Synthetic Facility Administrator."
        ),
        "Section 9.02 Counterparts and Electronic Signatures",
        (
            "5. This excerpt may be executed in counterparts, each of which is deemed an original. "
            "Delivery of a signed counterpart by electronic mail is effective for the fictional example."
        ),
        (
            "6. The Borrower shall maintain its books and records in accordance with generally accepted accounting principles "
            "applied on a consistent basis and shall permit the Lender to review those records upon reasonable notice."
        ),
        (
            "7. Notices, requests and demands under this excerpt must be in writing. A notice is deemed given when delivered "
            "to the address described above, and a copy must be sent to the Lender's credit administration office. "
            "The parties may agree to electronic delivery of routine correspondence."
        ),
        (
            "8. No waiver of any provision of this excerpt is effective unless it is in writing and signed by the party granting "
            "the waiver. No failure or delay in exercising any right operates as a waiver, and no single exercise prevents any "
            "further exercise of that right."
        ),
        "Section 9.03 Preservation of Records and Audit Cooperation",
        (
            "9. The Borrower shall keep its books and records in accordance with generally accepted accounting principles applied "
            "on a consistent basis, and shall permit the Lender to review those records upon reasonable notice and during normal "
            "business hours. The Borrower shall cooperate in good faith with any reasonable request for information about the "
            "records described in this excerpt."
        ),
        (
            "10. This excerpt is a synthetic illustration prepared solely for grounded-review. It is not a real credit "
            "agreement, does not create any obligation to lend, and must not be relied upon for any financial, legal or "
            "investment decision."
        ),
        (
            "11. The headings in this excerpt are for convenience only and do not affect its interpretation. If any provision is "
            "held unenforceable, the remaining provisions continue in full force and effect."
        ),
        "Signature Page",
        "IN WITNESS WHEREOF, the parties have executed this excerpt as of the date first written above.",
        borrower,
        "By: /s/ Synthetic Authorized Officer",
        lender,
        "By: /s/ Synthetic Authorized Signatory",
        "",
        f"[End of synthetic excerpt {rng.randint(1000, 9999)}]",
    ]
    return clauses


def render_document(spec: dict, index: int) -> str:
    rng = random.Random(SEED + index * 131)
    fields = spec["fields"]
    layout = spec.get("layout", "formal")
    lines: list[str] = [
        BANNER,
        "CREDIT AGREEMENT EXCERPT",
        f"{fields['borrower_name']} and {fields['lender']}",
        f"Dated as of {fields['closing_date']}",
        "",
    ]
    interest_label = "Applicable Rate" if spec.get("applicable_rate") else "Interest Rate Margin"
    facility_lines = spec.get("facility_lines") or [f"Facility Amount: {fields['facility_amount_raw']}"]
    interest_lines = spec.get("interest_lines") or [
        f"{interest_label}: {fields['interest_rate_margin_raw']} per annum"
    ]
    leverage_lines = spec.get("leverage_lines") or [
        f"Financial Covenant Leverage Maximum: {fields['leverage_raw']}"
    ]
    maturity_lines = spec.get("maturity_lines") or [
        f"Maturity Date: {fields['maturity_date_raw']}"
    ]
    governing_lines = spec.get("governing_lines") or [
        f"Governing Law: {fields['governing_law_raw']}"
    ]

    if layout == "table":
        lines += ["Summary Table", "| Term | Value |", "| --- | --- |"]
        lines.append(f"| Borrower | {fields['borrower_name']} |")
        if spec.get("table_facility_rows") is not None:
            lines += spec["table_facility_rows"]
        else:
            lines.append(f"| Facility Amount | {fields['facility_amount_raw']} |")
        lines.append(f"| Currency | {fields['currency_raw']} |")
        lines.append(f"| Maturity Date | {fields['maturity_date_raw']} |")
        if spec.get("table_interest_rows") is not None:
            lines += spec["table_interest_rows"]
        else:
            lines.append(f"| {interest_label} | {fields['interest_rate_margin_raw']} per annum |")
        if spec.get("table_leverage_rows") is not None:
            lines += spec["table_leverage_rows"]
        else:
            lines.append(
                f"| Financial Covenant Leverage Maximum | {fields['leverage_raw']} |"
            )
        if spec.get("table_governing_rows") is not None:
            lines += spec["table_governing_rows"]
        else:
            lines.append(f"| Governing Law | {fields['governing_law_raw']} |")
        lines.append("")
        if spec.get("table_footnote"):
            lines.append(spec["table_footnote"])
            lines.append("")
    else:
        prefix = ""
        lines += ["Section 1.01 Parties"]
        lines.append(f"{prefix}Borrower: {fields['borrower_name']}")
        lines += ["", "Section 2.01 Facility and Currency"]
        lines += facility_lines
        lines.append(f"Currency: {fields['currency_raw']}")
        lines += ["", "Section 3.01 Maturity"]
        lines += maturity_lines
        lines += ["", "Section 4.01 Interest"]
        lines += interest_lines
        lines += ["", "Section 5.02 Financial Covenants"]
        lines += leverage_lines
        lines += ["", "Section 8.01 Governing Law"]
        lines += governing_lines
        lines.append("")

    lines += boilerplate(fields, rng)
    return "\n".join(lines) + "\n"


def make_specs() -> list[dict]:
    specs: list[dict] = []

    def add(
        record_id: str,
        title: str,
        index: int,
        split: str,
        *,
        fields_kwargs: dict | None = None,
        layout: str = "formal",
        gold_overrides: dict | None = None,
        needs_review: bool = False,
        expected_rule_ids: list[str] | None = None,
        failure_mode: str | None = None,
        notes: str = "",
        **extra,
    ) -> None:
        assert split in {"learning", "heldout"}
        fields = field_values(index, **(fields_kwargs or {}))
        spec = {
            "record_id": record_id,
            "title": title,
            "split": split,
            "fields": fields,
            "layout": layout,
            "gold": gold_from(fields, gold_overrides),
            "needs_review": needs_review,
            "expected_rule_ids": expected_rule_ids or [],
            "failure_mode": failure_mode,
            "notes": notes,
        }
        spec.update(extra)
        specs.append(spec)

    # --- Named walkthrough records (learning split) ------------------------
    add(
        "record_complete",
        "Complete evidence package",
        0,
        "learning",
        fields_kwargs=dict(amount=250_000_000, currency="USD", date="September 30, 2030", margin=3.25, law="New York", leverage=3.50),
        notes="All seven fields are stated once with literal, normalized source spans.",
    )
    add(
        "record_missing_source",
        "Missing leverage covenant source",
        1,
        "learning",
        fields_kwargs=dict(amount=120_000_000, currency="USD", date="30 September 2031", margin=3.75, law="Delaware", leverage=3.25),
        gold_overrides={"financial_covenant_leverage_max": None},
        needs_review=True,
        expected_rule_ids=["R1"],
        failure_mode="missing_field",
        notes="Financial covenant leverage maximum has no supporting value or text.",
        leverage_lines=[
            "The financial covenant is set forth in the lender's periodic compliance certificate and is not restated in this excerpt."
        ],
    )

    # --- Deterministic rule failures ---------------------------------------
    add(
        "record_conflicting_margin",
        "Conflicting interest margins",
        3,
        "learning",
        fields_kwargs=dict(amount=95_000_000, currency="EUR", date="09/30/2030", margin=3.00, law="New York", leverage=3.00),
        gold_overrides={"interest_rate_margin": "3.25"},
        needs_review=True,
        expected_rule_ids=["R3"],
        failure_mode="conflicting_values",
        notes="3.00% is stated first; 3.25% is stated as amended by Amendment No. 2.",
        interest_lines=[
            "Interest Rate Margin: 3.00% per annum",
            "Interest Rate Margin: 3.25% per annum, as amended by Amendment No. 2",
        ],
    )
    add(
        "record_as_amended",
        "Interest margin stated as amended",
        5,
        "learning",
        fields_kwargs=dict(amount=60_000_000, currency="GBP", date="31 December 2030", margin=3.25, law="England and Wales", leverage=3.50),
        needs_review=True,
        expected_rule_ids=["R4"],
        failure_mode="ambiguous_phrase",
        notes="'as amended' lowers extractor confidence; the amendment itself is not in the excerpt.",
        interest_lines=["Interest Rate Margin: 3.25% per annum, as amended"],
    )
    add(
        "record_table_footnote",
        "Table value changed by footnote",
        6,
        "learning",
        fields_kwargs=dict(amount=75_000_000, currency="USD", date="2032-01-15", margin=3.75, law="New York", leverage=4.00),
        layout="table",
        gold_overrides={"financial_covenant_leverage_max": "3.50"},
        needs_review=True,
        expected_rule_ids=["R3"],
        failure_mode="table_footnote",
        notes="Table shows 4.00x, but footnote 1 says 3.50x applies after the first Test Period; the repeated label makes the conflict visible.",
        table_leverage_rows=["| Maximum Total Leverage Ratio | 4.00x |"],
        table_footnote=(
            "Footnote 1 - Maximum Total Leverage Ratio of 3.50x applies to every Test Period "
            "after the first Test Period; the 4.00x figure applies only to the first Test Period."
        ),
    )
    add(
        "record_ambiguous_date",
        "Ambiguous day-month date",
        7,
        "learning",
        fields_kwargs=dict(amount=80_000_000, currency="GBP", date="30/09/2030", margin=3.10, law="England and Wales", leverage=3.00),
        gold_overrides={"maturity_date": "2030-09-30"},
        needs_review=True,
        expected_rule_ids=["R5"],
        failure_mode="date_format",
        notes="DD/MM/YYYY is intentionally unsupported because it is ambiguous; R5 fires.",
    )
    add(
        "record_missing_governing_law",
        "Missing governing law",
        8,
        "learning",
        fields_kwargs=dict(amount=55_000_000, currency="USD", date="September 30, 2030", margin=2.95, law="New York", leverage=3.75),
        gold_overrides={"governing_law": None},
        needs_review=True,
        expected_rule_ids=["R1"],
        failure_mode="missing_field",
        notes="Governing law is not stated; the excerpt points to a closing checklist instead.",
        governing_lines=[
            "The governing law provisions are set forth in the lender's closing checklist and are not restated in this excerpt."
        ],
    )

    # --- Held-out detected problems (TP for the baseline router) -----------
    add(
        "record_conflicting_amount",
        "Conflicting facility amounts",
        2,
        "heldout",
        fields_kwargs=dict(amount=150_000_000, currency="USD", date="2030-12-31", margin=3.10, law="California", leverage=3.75),
        gold_overrides={"facility_amount": "175000000.00"},
        needs_review=True,
        expected_rule_ids=["R3"],
        failure_mode="conflicting_values",
        notes="USD 150,000,000 in Section 2.01; USD 175,000,000 later in the same section. The later increased amount is operative.",
        facility_lines=[
            "Facility Amount: USD 150,000,000",
            "The increased Facility Amount is USD 175,000,000.",
        ],
    )
    add(
        "record_ambiguous_amount",
        "Approximate facility amount",
        4,
        "heldout",
        fields_kwargs=dict(amount=85_000_000, currency="USD", date="June 30, 2032", margin=4.00, law="Delaware", leverage=3.25),
        needs_review=True,
        expected_rule_ids=["R4"],
        failure_mode="ambiguous_phrase",
        notes="'approximately' lowers extractor confidence below the threshold.",
        facility_lines=["The principal amount of the Loan is approximately USD 85,000,000."],
    )

    # --- Learning-split correction clusters --------------------------------
    for suffix, idx, amount, ccy in [
        ("alpha", 9, 111_000_000, "USD"),
        ("beta", 10, 72_000_000, "EUR"),
        ("gamma", 11, 84_000_000, "GBP"),
    ]:
        add(
            f"record_phrase_{suffix}",
            f"Facility amount phrase ({suffix})",
            idx,
            "learning",
            fields_kwargs=dict(amount=amount, currency=ccy),
            notes="Uses 'made available in the principal amount of'; the baseline extractor misses this phrasing.",
            facility_lines=[
                f"The facility is made available in the principal amount of {CURRENCY_AMOUNT_FORMS[ccy][idx % len(CURRENCY_AMOUNT_FORMS[ccy])].format(n=money(amount))}."
            ],
        )

    for suffix, idx, amount in [
        ("alpha", 13, 40_000_000),
        ("beta", 14, 52_000_000),
        ("gamma", 15, 66_000_000),
    ]:
        add(
            f"record_original_amount_{suffix}",
            f"Original principal amount only ({suffix})",
            idx,
            "learning",
            fields_kwargs=dict(amount=amount, currency="USD"),
            notes="Only the 'original principal amount of' wording states the facility amount.",
            facility_lines=[f"The original principal amount of USD {money(amount)} remains outstanding under this excerpt."],
        )

    for i, law in enumerate(["New York", "Delaware", "California"]):
        idx = 21 + i
        add(
            f"record_prose_law_{['alpha', 'beta', 'gamma'][i]}",
            f"Governing law stated in prose ({law})",
            idx,
            "learning",
            fields_kwargs=dict(amount=58_000_000 + i * 7_000_000, currency="USD", law=law),
            notes="Governing law is stated only in prose: 'governed by the internal laws of the State of ...'.",
            governing_lines=[f"This Agreement is governed by the internal laws of the State of {law}."],
        )

    for suffix, idx, amount, ccy in [
        ("alpha", 9, 45_000_000, "USD"),
        ("beta", 10, 90_000_000, "EUR"),
        ("gamma", 11, 62_000_000, "USD"),
    ]:
        add(
            f"record_applicable_rate_{suffix}",
            f"Applicable Rate wording ({suffix})",
            idx,
            "learning",
            fields_kwargs=dict(amount=amount, currency=ccy),
            applicable_rate=True,
            notes="Uses 'Applicable Rate' instead of the baseline labels.",
        )

    # --- Held-out clean records that support the good rules ----------------
    for i, suffix in enumerate(["alpha", "beta", "gamma", "delta", "epsilon"]):
        idx = 31 + i
        ccy = ["USD", "EUR", "GBP", "USD", "USD"][i]
        amount = 68_000_000 + i * 9_000_000
        law = ["New York", "Delaware", "California", "Texas", "Oregon"][i]
        raw_amount = CURRENCY_AMOUNT_FORMS[ccy][i % len(CURRENCY_AMOUNT_FORMS[ccy])].format(n=money(amount))
        add(
            f"record_heldout_phrase_{suffix}",
            f"Held-out clean record using all three alternate phrases ({suffix})",
            idx,
            "heldout",
            fields_kwargs=dict(amount=amount, currency=ccy, law=law),
            applicable_rate=True,
            notes="Held-out support for the promoted facility, governing-law and applicable-rate rules.",
            facility_lines=[f"The facility is made available in the principal amount of {raw_amount}."],
            governing_lines=[f"This Agreement is governed by the internal laws of the State of {law}."],
        )

    add(
        "record_heldout_original_alpha",
        "Held-out original-principal-only amount",
        36,
        "heldout",
        fields_kwargs=dict(amount=48_000_000, currency="USD"),
        notes="Only the 'original principal amount of' wording states the facility amount; the bad rule gets this one right.",
        facility_lines=["The original principal amount of USD 48,000,000 remains outstanding under this excerpt."],
    )
    add(
        "record_heldout_original_vs_current",
        "Held-out original versus increased facility amount",
        37,
        "heldout",
        fields_kwargs=dict(amount=75_000_000, currency="USD", date="2030-12-31", margin=3.50, law="New York", leverage=3.50),
        notes="Baseline correctly reads the Facility Amount (USD 75,000,000); the bad rule would regress it to USD 50,000,000.",
        facility_lines=[
            "The original principal amount of USD 50,000,000 was increased to the Facility Amount of USD 75,000,000.",
        ],
    )

    # --- Held-out silent-error records: no R1-R5 rule fires ---------------
    add(
        "record_heldout_footnote_leverage",
        "Held-out silent error: leverage footnote",
        38,
        "heldout",
        fields_kwargs=dict(amount=70_000_000, currency="USD", date="2032-03-31", margin=3.40, law="New York", leverage=4.00),
        layout="table",
        gold_overrides={"financial_covenant_leverage_max": "3.50"},
        needs_review=True,
        expected_rule_ids=[],
        failure_mode="silent_footnote",
        notes="No rule fires: only the table value has the label. The footnote raises the effective maximum to 3.50x, so the auto-accepted 4.00x is a silent error.",
        table_leverage_rows=["| Maximum Total Leverage Ratio | 4.00x |"],
        table_footnote=(
            "Footnote 1 - For every Test Period after the first Test Period, the applicable ratio is 3.50x; "
            "4.00x applies only to the first Test Period."
        ),
    )
    add(
        "record_heldout_footnote_amount",
        "Held-out silent error: facility amount footnote",
        39,
        "heldout",
        fields_kwargs=dict(amount=80_000_000, currency="USD", date="2031-06-30", margin=3.20, law="Delaware", leverage=3.25),
        layout="table",
        gold_overrides={"facility_amount": "100000000.00"},
        needs_review=True,
        expected_rule_ids=[],
        failure_mode="silent_footnote",
        notes="No rule fires: the footnote changes the committed amount to USD 100,000,000 without repeating the 'Facility Amount' label.",
        table_facility_rows=["| Facility Amount | USD 80,000,000 |"],
        table_footnote=(
            "Footnote 1 - The committed amount increases to USD 100,000,000 on the first anniversary of Closing Date; "
            "the table shows the initial amount."
        ),
    )
    add(
        "record_heldout_footnote_margin",
        "Held-out silent error: margin footnote",
        40,
        "heldout",
        fields_kwargs=dict(amount=65_000_000, currency="USD", date="2031-09-30", margin=3.00, law="California", leverage=3.50),
        layout="table",
        gold_overrides={"interest_rate_margin": "3.75"},
        needs_review=True,
        expected_rule_ids=[],
        failure_mode="silent_footnote",
        notes="No rule fires: the footnote raises the margin to 3.75% without repeating the table label.",
        table_interest_rows=["| Interest Rate Margin | 3.00% per annum |"],
        table_footnote=(
            "Footnote 1 - The margin increases to 3.75% per annum after the first anniversary of Closing Date; "
            "the table shows the initial margin."
        ),
    )

    # --- Learning-split clean filler records -------------------------------
    used = len(specs)
    for n in range(used + 1, 41):
        idx = 41 + (n - used)
        layout = ["formal", "table", "formal", "table"][n % 4]
        add(
            f"record_clean_{n - used:02d}",
            f"Clean record {n - used:02d}",
            idx,
            "learning",
            layout=layout,
            fields_kwargs=dict(amount=50_000_000 + (n % 7) * 9_000_000),
            notes="All seven fields are stated once with valid source spans.",
        )

    assert len(specs) == 40, len(specs)
    assert sum(1 for s in specs if s["split"] == "learning") == 28
    assert sum(1 for s in specs if s["split"] == "heldout") == 12
    return specs


def build_corpus() -> tuple[list[dict], list[str]]:
    specs = make_specs()
    docs: list[str] = []
    for index, spec in enumerate(specs):
        docs.append(render_document(spec, index))
    return specs, docs


def build_corrections(specs: list[dict]) -> list[dict]:
    """Synthetic reviewer-correction history used for clustering.

    Corrections and candidate rules come only from records in the learning
    split. Held-out records never generate corrections.
    """
    by_id = {s["record_id"]: s for s in specs}
    corrections: list[dict] = []
    n = 0

    def add(record_id: str, field: str, pattern: str) -> None:
        nonlocal n
        n += 1
        spec = by_id[record_id]
        assert spec["split"] == "learning", f"{record_id} is not in the learning split"
        after = spec["gold"][field]
        corrections.append(
            {
                "correction_id": f"COR-{n:03d}",
                "record_id": record_id,
                "field": field,
                "pattern": pattern,
                "before": None,
                "after": after,
                "created_at": SEED_CLOCK,
                "synthetic": True,
            }
        )

    for suffix in ["alpha", "beta", "gamma"]:
        add(f"record_phrase_{suffix}", "facility_amount", "made available in the principal amount of")
    for suffix in ["alpha", "beta", "gamma"]:
        add(f"record_original_amount_{suffix}", "facility_amount", "original principal amount of")
    for suffix in ["alpha", "beta", "gamma"]:
        add(f"record_prose_law_{suffix}", "governing_law", "governed by the internal laws of the State of")
    for suffix in ["alpha", "beta", "gamma"]:
        add(f"record_applicable_rate_{suffix}", "interest_rate_margin", "Applicable Rate")
    return corrections


# ---------------------------------------------------------------------------
# Benchmark dataset (300 records: 190 learning + 110 held-out)
# ---------------------------------------------------------------------------

BENCHMARK_SEED_OFFSET = 5000
BENCHMARK_TOTAL = 300
BENCHMARK_LEARNING = 190
BENCHMARK_HELDOUT = 110
BENCHMARK_DIR = DATA_DIR / "benchmark"
BENCHMARK_AGREEMENTS_DIR = BENCHMARK_DIR / "agreements"

BENIGN_FOOTNOTES = [
    "Footnote 1 - Amounts in this table are rounded to the nearest thousand; 100% of the figures are presented for convenience.",
    "Footnote 1 - The table shows 2 decimal places for readability and does not modify any amount, ratio or margin.",
    "Footnote 1 - Figures are stated in thousands and 1 basis point of rounding may apply for display purposes only.",
    "Footnote 1 - The table is provided in 2 layouts for convenience and the values are unchanged.",
    "Footnote 1 - All percentages in this table are rounded to 2 decimal places for presentation.",
    "Footnote 1 - This footnote is informational only; 100% of the values are unchanged.",
]

UNSEEN_FACILITY_TEXT = "The Lender has extended a credit facility with an aggregate availability of {raw}."
UNSEEN_LAW_TEXT = "This excerpt is to be construed under the laws of the State of {law}."


def make_benchmark_specs() -> list[dict]:
    specs: list[dict] = []
    counter = {"n": 0}

    def add(
        record_id: str,
        title: str,
        split: str,
        *,
        slice_name: str = "standard",
        fields_kwargs: dict | None = None,
        layout: str = "formal",
        gold_overrides: dict | None = None,
        needs_review: bool = False,
        expected_rule_ids: list[str] | None = None,
        failure_mode: str | None = None,
        notes: str = "",
        **extra,
    ) -> None:
        assert split in {"learning", "heldout"}
        counter["n"] += 1
        index = 700 + counter["n"]
        fields = field_values(index, seed_offset=BENCHMARK_SEED_OFFSET, **(fields_kwargs or {}))
        spec = {
            "record_id": record_id,
            "title": title,
            "dataset": "benchmark",
            "split": split,
            "slice": slice_name,
            "fields": fields,
            "layout": layout,
            "gold": gold_from(fields, gold_overrides),
            "needs_review": needs_review,
            "expected_rule_ids": expected_rule_ids or [],
            "failure_mode": failure_mode,
            "notes": notes,
        }
        spec.update(extra)
        if spec.get("maturity_lines") == "__STATED_EXPIRATION__":
            spec["maturity_lines"] = [f"Stated Expiration Date: {fields['maturity_date_raw']}."]
        if spec.get("interest_lines") == "__PRICING_MARGIN__":
            spec["interest_lines"] = [
                f"Pricing Margin: {fields['interest_rate_margin_raw']} per annum"
            ]
        specs.append(spec)

    # ---- Held-out: 14 clean records that exercise the three good extraction phrases
    for n in range(1, 15):
        ccy = ["USD", "EUR", "GBP"][n % 3]
        amount = 61_000_000 + n * 3_000_000
        law = LAWS[n % len(LAWS)]
        raw_amount = CURRENCY_AMOUNT_FORMS[ccy][n % len(CURRENCY_AMOUNT_FORMS[ccy])].format(n=money(amount))
        add(
            f"bench_h_support_{n:03d}",
            f"Generated support record for DR-001/DR-003/DR-004 ({n:03d})",
            "heldout",
            fields_kwargs=dict(amount=amount, currency=ccy, law=law),
            applicable_rate=True,
            facility_lines=[f"The facility is made available in the principal amount of {raw_amount}."],
            governing_lines=[f"This Agreement is governed by the internal laws of the State of {law}."],
            generation_purpose="support",
            support_for=["DR-001", "DR-003", "DR-004"],
            notes="Generated specifically to provide held-out support fires for DR-001, DR-003 and DR-004; not a random sample.",
        )

    # ---- Held-out: 12 original-principal records (9 correct, 3 regression guards)
    for n in range(1, 10):
        amount = 31_000_000 + n * 2_000_000
        add(
            f"bench_h_original_{n:03d}",
            f"Held-out original-principal record {n:03d}",
            "heldout",
            fields_kwargs=dict(amount=amount, currency="USD"),
            facility_lines=[f"The original principal amount of USD {money(amount)} remains outstanding under this excerpt."],
            notes="Only 'original principal amount of' states the facility amount.",
        )
    for n in range(1, 4):
        add(
            f"bench_h_original_guard_{n:03d}",
            f"Guard for rejected DR-002 ({n:03d})",
            "heldout",
            fields_kwargs=dict(amount=75_000_000, currency="USD"),
            facility_lines=[
                "The original principal amount of USD 50,000,000 was increased to the Facility Amount of USD 75,000,000."
            ],
            generation_purpose="guard",
            guard_for="DR-002",
            notes="Baseline reads USD 75,000,000; the overbroad 'original principal amount of' rule would regress it to USD 50,000,000.",
        )

    # ---- Held-out guard records for every promoted extraction rule --------
    for n in range(1, 3):
        add(
            f"bench_h_guard_dr001_{n:02d}",
            f"Guard for DR-001: negated availability ({n:02d})",
            "heldout",
            fields_kwargs=dict(amount=75_000_000, currency="USD"),
            generation_purpose="guard",
            guard_for="DR-001",
            notes="DR-001 must not fire on a negated availability sentence; the Facility Amount is USD 75,000,000.",
            facility_lines=[
                "Facility Amount: USD 75,000,000",
                "The Lender has not made available in the principal amount of USD 50,000,000 under the former facility.",
            ],
        )
    for n in range(1, 3):
        add(
            f"bench_h_guard_dr003_{n:02d}",
            f"Guard for DR-003: negated governing-law sentence ({n:02d})",
            "heldout",
            fields_kwargs=dict(amount=64_000_000, currency="USD", law="New York"),
            generation_purpose="guard",
            guard_for="DR-003",
            notes="DR-003 must not fire on a negated statement about security documents; Governing Law remains New York.",
            governing_lines=[
                "Governing Law: New York",
                "The security documents are not governed by the internal laws of the State of Texas.",
            ],
        )
    for n in range(1, 3):
        add(
            f"bench_h_guard_dr004_{n:02d}",
            f"Guard for DR-004: non-numeric Applicable Rate note ({n:02d})",
            "heldout",
            fields_kwargs=dict(amount=61_000_000, currency="USD", margin=3.25),
            generation_purpose="guard",
            guard_for="DR-004",
            notes="DR-004 must not fire when 'Applicable Rate:' is followed by non-numeric text; Interest Rate Margin is 3.25%.",
            interest_lines=[
                "Interest Rate Margin: 3.25% per annum",
                "Applicable Rate: not applicable to this excerpt; the Interest Rate Margin above controls.",
            ],
        )

    # ---- Held-out: 5 records that make the support-only candidate fail
    for n in range(1, 6):
        add(
            f"bench_h_support_only_{n:03d}",
            f"Held-out support-only maturity record {n:03d}",
            "heldout",
            fields_kwargs=dict(amount=44_000_000 + n * 2_000_000, currency="USD"),
            maturity_lines="__STATED_EXPIRATION__",
            notes="Uses 'Stated Expiration Date'; the generated candidate is precise but has fewer than 10 held-out fires.",
        )

    # ---- Held-out: 15 silent footnote records (R1-R5 pass; R6 should catch them)
    for n in range(1, 6):
        add(
            f"bench_h_silent_leverage_{n:02d}",
            f"Held-out silent footnote (leverage) {n:02d}",
            "heldout",
            layout="table",
            fields_kwargs=dict(amount=70_000_000 + n * 1_000_000, currency="USD", leverage=4.00),
            gold_overrides={"financial_covenant_leverage_max": "3.50"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="silent_footnote",
            notes="No R1-R5 rule fires: the footnote overrides 4.00x with 3.50x without repeating the table label.",
            table_leverage_rows=["| Maximum Total Leverage Ratio | 4.00x |"],
            table_footnote=(
                "Footnote 1 - For every Test Period after the first Test Period, the applicable ratio is 3.50x; "
                "4.00x applies only to the first Test Period."
            ),
        )
    for n in range(1, 6):
        add(
            f"bench_h_silent_amount_{n:02d}",
            f"Held-out silent footnote (amount) {n:02d}",
            "heldout",
            layout="table",
            fields_kwargs=dict(amount=80_000_000, currency="USD"),
            gold_overrides={"facility_amount": "100000000.00"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="silent_footnote",
            notes="No R1-R5 rule fires: the footnote raises USD 80,000,000 to USD 100,000,000.",
            table_facility_rows=["| Facility Amount | USD 80,000,000 |"],
            table_footnote=(
                "Footnote 1 - The committed amount increases to USD 100,000,000 on the first anniversary of Closing Date; "
                "the table shows the initial amount."
            ),
        )
    for n in range(1, 6):
        add(
            f"bench_h_silent_margin_{n:02d}",
            f"Held-out silent footnote (margin) {n:02d}",
            "heldout",
            layout="table",
            fields_kwargs=dict(amount=65_000_000, currency="USD", margin=3.00),
            gold_overrides={"interest_rate_margin": "3.75"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="silent_footnote",
            notes="No R1-R5 rule fires: the footnote raises the margin from 3.00% to 3.75%.",
            table_interest_rows=["| Interest Rate Margin | 3.00% per annum |"],
            table_footnote=(
                "Footnote 1 - The margin increases to 3.75% per annum after the first anniversary of Closing Date; "
                "the table shows the initial margin."
            ),
        )

    # ---- Held-out: 20 format-drift records (unseen phrasing)
    for n in range(1, 11):
        ccy = ["USD", "EUR", "GBP"][n % 3]
        amount = 53_000_000 + n * 2_500_000
        law = LAWS[(n + 1) % len(LAWS)]
        raw_amount = CURRENCY_AMOUNT_FORMS[ccy][n % len(CURRENCY_AMOUNT_FORMS[ccy])].format(n=money(amount))
        add(
            f"bench_h_drift_unseen_{n:02d}",
            f"Held-out format drift, unseen wording {n:02d}",
            "heldout",
            slice_name="format_drift",
            fields_kwargs=dict(amount=amount, currency=ccy, law=law),
            facility_lines=[UNSEEN_FACILITY_TEXT.format(raw=raw_amount)],
            interest_lines="__PRICING_MARGIN__",
            governing_lines=[UNSEEN_LAW_TEXT.format(law=law)],
            notes="Unseen wording: promoted regex rules do not match; model also misses, so the record falls back to review via R1.",
        )
    for n in range(1, 11):
        add(
            f"bench_h_drift_model_{n:02d}",
            f"Held-out format drift, model fallback {n:02d}",
            "heldout",
            slice_name="format_drift",
            fields_kwargs=dict(amount=57_000_000 + n * 2_000_000, currency="USD"),
            notes="Standard labels are understood by the mock but not by the promoted regex rules, so fields fall back to the model and stay auto-accepted.",
        )

    # ---- Held-out: 6 benign numeric footnotes (clean; R6 false positives)
    for n in range(1, 7):
        add(
            f"bench_h_benign_footnote_{n:02d}",
            f"Held-out benign footnote {n:02d}",
            "heldout",
            layout="table",
            fields_kwargs=dict(amount=49_000_000 + n * 2_000_000, currency="USD"),
            table_footnote=BENIGN_FOOTNOTES[(n - 1) % len(BENIGN_FOOTNOTES)],
            generation_purpose="guard",
            guard_for="R6",
            notes="Meaning-neutral numeric footnote: a clean record that R6 will route (declared false positive / guard for R6).",
        )

    # ---- Held-out: residual errors no rule can catch (not footnote format, no label)
    for n in range(1, 5):
        add(
            f"bench_h_residual_{n:02d}",
            f"Held-out residual error {n:02d}",
            "heldout",
            slice_name="residual_unruleable",
            fields_kwargs=dict(amount=66_000_000 + n * 2_000_000, currency="USD", leverage=3.50),
            gold_overrides={"financial_covenant_leverage_max": "3.25"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="residual_no_rule",
            notes="No R1-R6 rule catches this: the leverage step-down is stated in prose with no configured label and no footnote. It remains a silent error after R6.",
            leverage_lines=[
                "Financial Covenant Leverage Maximum: 3.50x",
                "Following the first anniversary of the Closing Date, the financial covenant steps down to 3.25x and that reduced level has become effective.",
            ],
        )

    # ---- Held-out: R6 format drift (nonstandard footnote label 'Note 1')
    for n in range(1, 7):
        add(
            f"bench_h_r6_drift_{n:02d}",
            f"Held-out R6 format drift {n:02d}",
            "heldout",
            slice_name="r6_format_drift",
            layout="table",
            fields_kwargs=dict(amount=72_000_000 + n * 1_000_000, currency="USD", leverage=4.00),
            gold_overrides={"financial_covenant_leverage_max": "3.50"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="r6_format_drift",
            notes="R6 targets 'Footnote N - ...' lines; this 'Note 1 - ...' form is not detected and remains a silent error after R6.",
            table_leverage_rows=["| Maximum Total Leverage Ratio | 4.00x |"],
            table_footnote=(
                "Note 1 - For every Test Period after the first Test Period, the applicable ratio is 3.50x; "
                "4.00x applies only to the first Test Period."
            ),
        )

    # ---- Held-out: 21 explicit problem records
    def add_problem_blocks(prefix: str, split: str, base: int = 0) -> None:
        for n in range(1, 4):
            add(
                f"{prefix}_missing_source_{n:02d}",
                f"Missing leverage covenant source {n:02d}",
                split,
                fields_kwargs=dict(amount=120_000_000 + n * 3_000_000, leverage=3.25),
                gold_overrides={"financial_covenant_leverage_max": None},
                needs_review=True,
                expected_rule_ids=["R1"],
                failure_mode="missing_field",
                leverage_lines=[
                    "The financial covenant is set forth in the lender's periodic compliance certificate and is not restated in this excerpt."
                ],
            )
            add(
                f"{prefix}_missing_law_{n:02d}",
                f"Missing governing law {n:02d}",
                split,
                fields_kwargs=dict(amount=55_000_000 + n * 3_000_000),
                gold_overrides={"governing_law": None},
                needs_review=True,
                expected_rule_ids=["R1"],
                failure_mode="missing_field",
                governing_lines=[
                    "The governing law provisions are set forth in the lender's closing checklist and are not restated in this excerpt."
                ],
            )
            add(
                f"{prefix}_conflict_amount_{n:02d}",
                f"Conflicting facility amounts {n:02d}",
                split,
                fields_kwargs=dict(amount=150_000_000, currency="USD"),
                gold_overrides={"facility_amount": "175000000.00"},
                needs_review=True,
                expected_rule_ids=["R3"],
                failure_mode="conflicting_values",
                facility_lines=[
                    "Facility Amount: USD 150,000,000",
                    "The increased Facility Amount is USD 175,000,000.",
                ],
            )
            add(
                f"{prefix}_conflict_margin_{n:02d}",
                f"Conflicting interest margins {n:02d}",
                split,
                fields_kwargs=dict(amount=95_000_000, currency="EUR", margin=3.00),
                gold_overrides={"interest_rate_margin": "3.25"},
                needs_review=True,
                expected_rule_ids=["R3"],
                failure_mode="conflicting_values",
                interest_lines=[
                    "Interest Rate Margin: 3.00% per annum",
                    "Interest Rate Margin: 3.25% per annum, as amended by Amendment No. 2",
                ],
            )
            add(
                f"{prefix}_ambiguous_amount_{n:02d}",
                f"Approximate facility amount {n:02d}",
                split,
                fields_kwargs=dict(amount=85_000_000, currency="USD", margin=4.00),
                needs_review=True,
                expected_rule_ids=["R4"],
                failure_mode="ambiguous_phrase",
                facility_lines=["The principal amount of the Loan is approximately USD 85,000,000."],
            )
            add(
                f"{prefix}_as_amended_{n:02d}",
                f"Interest margin stated as amended {n:02d}",
                split,
                fields_kwargs=dict(amount=60_000_000, currency="GBP", margin=3.25),
                needs_review=True,
                expected_rule_ids=["R4"],
                failure_mode="ambiguous_phrase",
                interest_lines=["Interest Rate Margin: 3.25% per annum, as amended"],
            )
            add(
                f"{prefix}_ambiguous_date_{n:02d}",
                f"Ambiguous day-month date {n:02d}",
                split,
                fields_kwargs=dict(amount=80_000_000, currency="GBP", date="30/09/2030"),
                gold_overrides={"maturity_date": "2030-09-30"},
                needs_review=True,
                expected_rule_ids=["R5"],
                failure_mode="date_format",
            )

    add_problem_blocks("bench_h", "heldout")

    # ---- Held-out clean filler (1)
    for n in range(1, 2):
        add(
            f"bench_h_clean_{n:02d}",
            f"Held-out clean filler {n:02d}",
            "heldout",
            layout="table" if n % 3 == 0 else "formal",
            fields_kwargs=dict(amount=46_000_000 + n * 1_500_000),
            notes="All seven fields are stated once with valid source spans.",
        )

    # ================= Learning split (190) ================================
    for n in range(1, 7):
        ccy = ["USD", "EUR", "GBP"][n % 3]
        amount = 63_000_000 + n * 2_000_000
        law = LAWS[n % len(LAWS)]
        raw_amount = CURRENCY_AMOUNT_FORMS[ccy][n % len(CURRENCY_AMOUNT_FORMS[ccy])].format(n=money(amount))
        add(
            f"bench_l_support_{n:03d}",
            f"Learning support record {n:03d}",
            "learning",
            fields_kwargs=dict(amount=amount, currency=ccy, law=law),
            applicable_rate=True,
            facility_lines=[f"The facility is made available in the principal amount of {raw_amount}."],
            governing_lines=[f"This Agreement is governed by the internal laws of the State of {law}."],
            notes="Learning-split source for the four good correction clusters.",
        )
    for n in range(1, 6):
        amount = 33_000_000 + n * 2_000_000
        add(
            f"bench_l_original_{n:03d}",
            f"Learning original-principal record {n:03d}",
            "learning",
            fields_kwargs=dict(amount=amount, currency="USD"),
            facility_lines=[f"The original principal amount of USD {money(amount)} remains outstanding under this excerpt."],
        )
    # Deliberately no original-versus-current guard in the learning split: the
    # bad candidate must look good on learning data and fail only on held-out.
    for n in range(1, 6):
        add(
            f"bench_l_support_only_{n:03d}",
            f"Learning support-only maturity record {n:03d}",
            "learning",
            fields_kwargs=dict(amount=41_000_000 + n * 2_000_000, currency="USD"),
            maturity_lines="__STATED_EXPIRATION__",
        )
    for n in range(1, 16):
        add(
            f"bench_l_silent_{n:02d}",
            f"Learning silent footnote {n:02d}",
            "learning",
            layout="table",
            fields_kwargs=dict(amount=70_000_000 + n * 500_000, currency="USD", leverage=4.00),
            gold_overrides={"financial_covenant_leverage_max": "3.50"},
            needs_review=True,
            expected_rule_ids=[],
            failure_mode="silent_footnote",
            table_leverage_rows=["| Maximum Total Leverage Ratio | 4.00x |"],
            table_footnote=(
                "Footnote 1 - For every Test Period after the first Test Period, the applicable ratio is 3.50x; "
                "4.00x applies only to the first Test Period."
            ),
        )
    for n in range(1, 6):
        add(
            f"bench_l_benign_{n:02d}",
            f"Learning benign footnote {n:02d}",
            "learning",
            layout="table",
            fields_kwargs=dict(amount=49_000_000 + n * 2_000_000, currency="USD"),
            table_footnote=BENIGN_FOOTNOTES[(n - 1) % len(BENIGN_FOOTNOTES)],
        )
    add_problem_blocks("bench_l", "learning")
    used_learning = sum(1 for s in specs if s["split"] == "learning")
    need = BENCHMARK_LEARNING - used_learning
    for n in range(1, need + 1):
        add(
            f"bench_l_clean_{n:03d}",
            f"Learning clean filler {n:03d}",
            "learning",
            layout="table" if n % 3 == 0 else "formal",
            fields_kwargs=dict(amount=45_000_000 + n * 1_250_000),
        )

    assert len(specs) == BENCHMARK_TOTAL, len(specs)
    assert sum(1 for s in specs if s["split"] == "learning") == BENCHMARK_LEARNING
    assert sum(1 for s in specs if s["split"] == "heldout") == BENCHMARK_HELDOUT
    return specs


def build_benchmark_corrections(specs: list[dict]) -> list[dict]:
    """Scripted synthetic-reviewer corrections from the benchmark learning split only."""
    by_id = {s["record_id"]: s for s in specs}
    corrections: list[dict] = []
    n = 0

    def add(record_id: str, field: str, pattern: str) -> None:
        nonlocal n
        n += 1
        spec = by_id[record_id]
        assert spec["dataset"] == "benchmark"
        assert spec["split"] == "learning", f"{record_id} is not in the benchmark learning split"
        corrections.append(
            {
                "correction_id": f"BCOR-{n:03d}",
                "record_id": record_id,
                "field": field,
                "pattern": pattern,
                "before": None,
                "after": spec["gold"][field],
                "reviewer": "synthetic-reviewer",
                "scripted": True,
                "origin": "scripted_synthetic_reviewer",
                "created_at": SEED_CLOCK,
                "synthetic": True,
            }
        )

    for n_s in range(1, 7):
        add(f"bench_l_support_{n_s:03d}", "facility_amount", "made available in the principal amount of")
    for n_s in range(1, 6):
        add(f"bench_l_original_{n_s:03d}", "facility_amount", "original principal amount of")
    for n_s in range(1, 7):
        add(f"bench_l_support_{n_s:03d}", "governing_law", "governed by the internal laws of the State of")
    for n_s in range(1, 7):
        add(f"bench_l_support_{n_s:03d}", "interest_rate_margin", "Applicable Rate")
    for n_s in range(1, 6):
        add(f"bench_l_support_only_{n_s:03d}", "maturity_date", "Stated Expiration Date")
    return corrections


def build_benchmark_proposals(corrections: list[dict]) -> dict:
    applicable = [c for c in corrections if c["pattern"] == "Applicable Rate"]
    original = [c for c in corrections if c["pattern"] == "original principal amount of"]
    return {
        "synthetic": True,
        "banner": BANNER,
        "dataset": "benchmark",
        "corrections_origin": "scripted synthetic reviewer on the benchmark learning split",
        "candidates": [
            {
                "proposal_id": "soft_accept_applicable_rate",
                "title": "Map 'Applicable Rate' to interest_rate_margin",
                "origin": "Benchmark learning-set corrections from the scripted synthetic reviewer (field=interest_rate_margin, pattern=Applicable Rate): "
                + ", ".join(c["correction_id"] for c in applicable[:3]),
                "mock_change": {
                    "type": "phrase_mapping",
                    "field": "interest_rate_margin",
                    "phrase": "Applicable Rate",
                },
                "llm_few_shot": "Document text: \"Applicable Rate: 4.25% per annum\"\nExtract interest_rate_margin as {\"value\": \"4.25%\", \"confidence\": 0.95, \"source_span\": {\"quote\": \"Applicable Rate: 4.25% per annum\", \"section\": \"Section 4.01 Interest\"}}.",
            },
            {
                "proposal_id": "soft_reject_original_principal_amount",
                "title": "Map 'original principal amount of' to facility_amount",
                "origin": "Benchmark learning-set corrections from the scripted synthetic reviewer (field=facility_amount, pattern=original principal amount of): "
                + ", ".join(c["correction_id"] for c in original[:3]),
                "mock_change": {
                    "type": "phrase_mapping",
                    "field": "facility_amount",
                    "phrase": "original principal amount of",
                },
                "llm_few_shot": "Document text: \"The original principal amount of USD 48,000,000 remains outstanding under this excerpt.\"\nExtract facility_amount as {\"value\": \"USD 48,000,000\", \"confidence\": 0.95, \"source_span\": {\"quote\": \"The original principal amount of USD 48,000,000 remains outstanding under this excerpt.\", \"section\": \"Section 2.01 Facility and Currency\"}}.",
            },
        ],
    }


def _json_bytes(payload) -> bytes:
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def build_benchmark_files() -> dict[str, bytes]:
    """Return every benchmark artifact keyed relative to data/benchmark/."""
    specs = make_benchmark_specs()
    corrections = build_benchmark_corrections(specs)
    files: dict[str, bytes] = {}
    golden = []
    for index, spec in enumerate(specs):
        doc = render_document(spec, 900 + index)
        files[f"agreements/{spec['record_id']}.txt"] = doc.encode("utf-8")
        golden_entry = {
            "record_id": spec["record_id"],
            "title": spec["title"],
            "dataset": "benchmark",
            "split": spec["split"],
            "slice": spec["slice"],
            "document": f"data/benchmark/agreements/{spec['record_id']}.txt",
            "expected_fields": spec["gold"],
            "needs_review": spec["needs_review"],
            "expected_rule_ids": spec["expected_rule_ids"],
            "failure_mode": spec["failure_mode"],
            "notes": spec["notes"],
            "synthetic": True,
        }
        for optional_key in ("generation_purpose", "guard_for", "support_for"):
            if spec.get(optional_key) is not None:
                golden_entry[optional_key] = spec[optional_key]
        golden.append(golden_entry)
    golden_payload = {
        "synthetic": True,
        "banner": BANNER,
        "dataset": "benchmark",
        "seed": SEED,
        "seed_offset": BENCHMARK_SEED_OFFSET,
        "seed_clock": SEED_CLOCK,
        "corrections_origin": "scripted synthetic reviewer on the benchmark learning split",
        "split": {
            "seed": SEED,
            "learning_count": BENCHMARK_LEARNING,
            "heldout_count": BENCHMARK_HELDOUT,
            "learning": [r["record_id"] for r in golden if r["split"] == "learning"],
            "heldout": [r["record_id"] for r in golden if r["split"] == "heldout"],
        },
        "records": golden,
    }
    files["golden_set.json"] = _json_bytes(golden_payload)
    files["reviewer_corrections.json"] = _json_bytes(
        {
            "synthetic": True,
            "banner": BANNER,
            "dataset": "benchmark",
            "seed_clock": SEED_CLOCK,
            "corrections_origin": "scripted synthetic reviewer on the benchmark learning split",
            "corrections": corrections,
        }
    )
    files["proposals.json"] = _json_bytes(build_benchmark_proposals(corrections))
    return files


def sha256_bytes(payload: bytes) -> str:
    import hashlib

    return hashlib.sha256(payload).hexdigest()


def benchmark_checksum_lines(files: dict[str, bytes]) -> list[str]:
    return [f"{sha256_bytes(files[key])}  {key}" for key in sorted(files)]


def benchmark_aggregate_checksum(files: dict[str, bytes]) -> str:
    joined = "\n".join(f"{sha256_bytes(files[key])}  {key}" for key in sorted(files))
    return sha256_bytes(joined.encode("utf-8"))


def write_benchmark() -> dict:
    files = build_benchmark_files()
    agreements = BENCHMARK_AGREEMENTS_DIR
    agreements.mkdir(parents=True, exist_ok=True)
    for old in agreements.glob("*.txt"):
        old.unlink()
    for rel, payload in files.items():
        target = BENCHMARK_DIR / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    checksum_lines = benchmark_checksum_lines(files)
    (BENCHMARK_DIR / "SHA256SUMS").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    aggregate = benchmark_aggregate_checksum(files)
    (BENCHMARK_DIR / "CHECKSUM").write_text(aggregate + "\n", encoding="utf-8")
    return {
        "files": len(files),
        "aggregate": aggregate,
        "checksums": "data/benchmark/SHA256SUMS",
        "records": BENCHMARK_TOTAL,
        "learning": BENCHMARK_LEARNING,
        "heldout": BENCHMARK_HELDOUT,
    }


def check_benchmark() -> list[str]:
    """Regenerate in memory and report any drift from committed files/checksums."""
    files = build_benchmark_files()
    problems: list[str] = []
    sums_path = BENCHMARK_DIR / "SHA256SUMS"
    if not sums_path.exists():
        return ["data/benchmark/SHA256SUMS is missing"]
    committed_sums = sums_path.read_text(encoding="utf-8").strip().splitlines()
    expected_sums = benchmark_checksum_lines(files)
    if committed_sums != expected_sums:
        problems.append("SHA256SUMS does not match the current generator output")
    for rel, payload in files.items():
        target = BENCHMARK_DIR / rel
        if not target.exists():
            problems.append(f"missing file: {rel}")
        elif target.read_bytes() != payload:
            problems.append(f"drift: {rel}")
    # Also flag unexpected agreement files left on disk.
    expected_docs = {Path(rel).name for rel in files if rel.startswith("agreements/")}
    if BENCHMARK_AGREEMENTS_DIR.exists():
        for extra in sorted(BENCHMARK_AGREEMENTS_DIR.glob("*.txt")):
            if extra.name not in expected_docs:
                problems.append(f"unexpected file: agreements/{extra.name}")
    agg_path = BENCHMARK_DIR / "CHECKSUM"
    expected_agg = benchmark_aggregate_checksum(files)
    if not agg_path.exists() or agg_path.read_text(encoding="utf-8").strip() != expected_agg:
        problems.append("CHECKSUM aggregate does not match the current generator output")
    return problems


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

def seed() -> dict:
    specs, docs = build_corpus()
    DOC_DIR.mkdir(parents=True, exist_ok=True)
    for old in DOC_DIR.glob("*.txt"):
        old.unlink()
    golden = []
    for spec, doc in zip(specs, docs):
        (DOC_DIR / f"{spec['record_id']}.txt").write_text(doc, encoding="utf-8")
        golden.append(
            {
                "record_id": spec["record_id"],
                "title": spec["title"],
                "split": spec["split"],
                "document": f"data/agreements/{spec['record_id']}.txt",
                "expected_fields": spec["gold"],
                "needs_review": spec["needs_review"],
                "expected_rule_ids": spec["expected_rule_ids"],
                "failure_mode": spec["failure_mode"],
                "notes": spec["notes"],
                "synthetic": True,
            }
        )
    write_json(
        DATA_DIR / "golden_set.json",
        {
            "synthetic": True,
            "banner": BANNER,
            "dataset": "walkthrough",
            "seed": SEED,
            "seed_clock": SEED_CLOCK,
            "named_records": ["record_complete", "record_missing_source"],
            "split": {
                "seed": SEED,
                "learning": [r["record_id"] for r in golden if r["split"] == "learning"],
                "heldout": [r["record_id"] for r in golden if r["split"] == "heldout"],
            },
            "records": golden,
        },
    )
    # The 40-record set is disjoint from the benchmark and has no correction
    # history feeding promotion. Remove any legacy walkthrough corrections file.
    old_corrections = DATA_DIR / "reviewer_corrections.json"
    if old_corrections.exists():
        old_corrections.unlink()

    # Regenerate the 300-record benchmark and its checksums.
    benchmark_info = write_benchmark()

    # Reset runtime state so every demo starts from the same place.
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    for name in ["audit_log.jsonl", "reviews.json"]:
        path = RUNTIME_DIR / name
        if name.endswith(".jsonl"):
            path.write_text("", encoding="utf-8")
        else:
            path.write_text("{}\n", encoding="utf-8")
    legacy_runtime_corrections = RUNTIME_DIR / "corrections_runtime.json"
    if legacy_runtime_corrections.exists():
        legacy_runtime_corrections.unlink()

    baseline = ROOT / "extractor_config" / "mock_baseline.json"
    active = ROOT / "extractor_config" / "mock_active.json"
    if baseline.exists():
        shutil.copyfile(baseline, active)
    registry_template = ROOT / "rules" / "registry_template.json"
    if registry_template.exists():
        shutil.copyfile(registry_template, ROOT / "rules" / "registry.json")
    reports = ROOT / "reports"
    if reports.exists():
        for item in reports.iterdir():
            if item.is_file():
                item.unlink()

    # Seed the audit log through the real pipeline. Routing events are separate
    # from decisions, and every seeded event is system-generated at the fixed
    # seed clock. Auto-accepted records get a decision event immediately;
    # human-review records get their decision event only after a real review.
    from app.pipeline import run_pipeline

    for spec, doc in zip(specs, docs):
        run_pipeline(
            record_id=spec["record_id"],
            title=spec["title"],
            document=doc,
            rules=[],
            persist=True,
            system_generated=True,
            clock=SEED_CLOCK,
        )

    # Keep a committed read-only baseline of the seeded audit log. Read-only
    # deployments (Vercel) do not bundle data/runtime, so the audit API falls
    # back to this file instead of showing an empty page.
    runtime_audit = RUNTIME_DIR / "audit_log.jsonl"
    if runtime_audit.exists():
        shutil.copyfile(runtime_audit, DATA_DIR / "audit_seed.jsonl")

    return {"specs": specs, "docs": docs, "golden": golden, "benchmark": benchmark_info}


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Generate synthetic walkthrough and benchmark data.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify committed benchmark files and SHA256SUMS against the current generator; write nothing",
    )
    args = parser.parse_args()
    print(BANNER)
    if args.check:
        problems = check_benchmark()
        if problems:
            print("BENCHMARK CHECK FAILED - generator drift detected:")
            for problem in problems:
                print(f"  - {problem}")
            raise SystemExit(1)
        files = build_benchmark_files()
        print(
            f"Benchmark check OK: {len(files)} generated files match data/benchmark/SHA256SUMS "
            f"(aggregate {benchmark_aggregate_checksum(files)})."
        )
        return
    result = seed()
    b = result["benchmark"]
    print(f"Wrote {len(result['golden'])} walkthrough excerpts to {DOC_DIR} (40-record set; 28 learning + 12 held-out)")
    print(f"Wrote {DATA_DIR / 'golden_set.json'} (dataset: walkthrough)")
    print(
        f"Wrote {b['records']} benchmark excerpts to {BENCHMARK_AGREEMENTS_DIR} "
        f"({b['learning']} learning + {b['heldout']} held-out; aggregate checksum {b['aggregate']})"
    )
    print(f"Wrote {BENCHMARK_DIR / 'golden_set.json'}, reviewer_corrections.json, proposals.json, SHA256SUMS, CHECKSUM")
    print(f"Reset runtime state in {RUNTIME_DIR} (seed clock {SEED_CLOCK}; seeded events are system-generated)")


if __name__ == "__main__":
    main()
