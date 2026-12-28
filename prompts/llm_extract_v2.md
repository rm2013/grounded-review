# Credit agreement extraction prompt (version 1)

You extract seven fields from a synthetic credit agreement excerpt.

Return ONLY a JSON object with this shape:

```json
{
  "fields": {
    "borrower_name": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "facility_amount": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "currency": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "maturity_date": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "interest_rate_margin": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "governing_law": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []},
    "financial_covenant_leverage_max": {"value": "string or null", "confidence": 0.0, "source_span": {"quote": "exact quote", "section": "section reference"}, "alternatives": []}
  }
}
```

Rules for extraction:

1. Use the exact text of the document. `source_span.quote` must be a literal substring of the document; do not paraphrase, join lines with ellipses, or add quotation marks.
2. `source_span.section` is the section heading that governs the quote.
3. Copy the raw value as written (for example `US$ 250,000,000`, `30 September 2031`, `3.25%`, `3.50x`).
4. If a field is not stated, return `value: null`, `confidence: 0.0`, `source_span: null`, and no alternatives.
5. If a field is stated more than once with different values, keep the first as `value` and put every different later statement in `alternatives` with its own source span. Lower your confidence when the excerpt says "approximately", "as amended", or otherwise leaves the amount open.
6. Do not include a route, approval, review decision, or any recommendation. Deterministic rules outside this prompt decide routing.
7. Return JSON only, with no markdown fences or commentary.

## Approved few-shot examples (versioned learning-loop additions)

### soft_accept_applicable_rate: Map 'Applicable Rate' to interest_rate_margin
Document text: "Applicable Rate: 4.25% per annum"
Extract interest_rate_margin as {"value": "4.25%", "confidence": 0.95, "source_span": {"quote": "Applicable Rate: 4.25% per annum", "section": "Section 4.01 Interest"}}.
