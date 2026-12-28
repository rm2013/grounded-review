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
    amount: int | None = None,
    currency: str | None = None,
    date: str | None = None,
    margin: float | None = None,
    law: str | None = None,
    leverage: float | None = None,
) -> dict:
    rng = random.Random(SEED + index * 97)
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
            "1. This excerpt is a fictional illustration prepared for the missing-source-demo. "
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
            "10. This excerpt is a synthetic illustration prepared solely for the missing-source-demo. It is not a real credit "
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
        lines.append(f"Maturity Date: {fields['maturity_date_raw']}")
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
    write_json(
        DATA_DIR / "reviewer_corrections.json",
        {
            "synthetic": True,
            "banner": BANNER,
            "seed_clock": SEED_CLOCK,
            "corrections": build_corrections(specs),
        },
    )

    # Reset runtime state so every demo starts from the same place.
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    for name in ["audit_log.jsonl", "reviews.json", "corrections_runtime.json"]:
        path = RUNTIME_DIR / name
        if name.endswith(".jsonl"):
            path.write_text("", encoding="utf-8")
        else:
            path.write_text("{}\n" if name == "reviews.json" else "[]\n", encoding="utf-8")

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

    return {"specs": specs, "docs": docs, "golden": golden}


def main() -> None:
    print(BANNER)
    result = seed()
    print(f"Wrote {len(result['golden'])} synthetic credit-agreement excerpts to {DOC_DIR}")
    print(f"Wrote {DATA_DIR / 'golden_set.json'}")
    print(f"Wrote {DATA_DIR / 'reviewer_corrections.json'}")
    print(f"Reset runtime state in {RUNTIME_DIR} (seed clock {SEED_CLOCK})")


if __name__ == "__main__":
    main()
