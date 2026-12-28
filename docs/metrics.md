# Metrics and learning-loop gates

**SYNTHETIC DEMO - NOT REAL DATA**

Every number in this repository is a **synthetic demo result** computed by this
repository’s own scripts on a generated golden set. Nothing here is a benchmark
of a real product, a real law firm, or a real lender. All documents, companies,
figures and reviewer histories are fictional.

The pure implementation lives in `backend/app/metrics.py`. The evaluation
runner is `backend/app/eval_runner.py`; the rule-promotion logic is in
`backend/app/rule_learning.py`.

## Splits

`scripts/seed_data.py` uses a fixed seed (`20260214`) and splits the 40 synthetic
excerpts into:

| Split | Records | Field slots (7 fields each) | Used for |
| --- | ---: | ---: | --- |
| Learning | 28 | 196 | Reviewer corrections, correction clusters and candidate-rule generation only |
| Held-out | 12 | 84 | Every promotion gate and every reported evaluation number |

No held-out record contributes a correction or a candidate rule. Overall field
accuracy is never the acceptance criterion; the metrics below are.

## Level 1 - field extraction

### What counts as a prediction

Each of the 7 fields is compared after deterministic normalization (currency
codes, dates as `YYYY-MM-DD`, amounts as 2-decimal strings, percentages as
2-decimal strings, leverage as a 2-decimal multiple). A field with no extracted
value is `null` (the system abstained). A non-null raw value that fails
normalization is still a non-null predicted value and counts as wrong, not as an
abstention. A gold value of `null` means the document does not state the field.

### Confusion-matrix definitions

Let **TP**, **FP**, **FN** and **TN** be counted separately for each field,
over the held-out records.

| Case | Count |
| --- | --- |
| Prediction is non-null and equals a non-null gold value | **TP** |
| Prediction is non-null and gold is `null` or different | **FP** |
| Gold is non-null and prediction is `null` or different | **FN** |
| Both gold and prediction are `null` | **TN** |

Consequences, stated explicitly:

- **A guessed value for a missing field is an FP** (`gold = null`,
  `prediction = value`).
- **An abstention when a value exists is an FN** (`gold = value`,
  `prediction = null`).
- **A wrong non-null value counts as both an FP and an FN
  (strict matching).** It is a false positive because the system asserted a
  value that is wrong, and a false negative because the correct value was not
  recovered.

### Formulas

- **Precision** = `TP / (TP + FP)` - when the system does give a value, how
  often it is right.
- **Recall** = `TP / (TP + FN)` - of all values that exist in the gold data,
  how many the system recovered.
- **F1** = `2 * Precision * Recall / (Precision + Recall)`.

### Zero denominators and macro averages

If a denominator is zero, the result is `None` internally and displayed as
**`undefined`**, never as `0`. This includes:

- no predicted positives: precision and F1 are undefined;
- no gold positives: recall and F1 are undefined;
- precision = recall = 0: the F1 expression has denominator `P + R = 0`, so F1
  is undefined under the same rule.

`compute_field_metrics` returns:
- `per_field`: TP/FP/FN/TN, precision, recall and F1 for each field;
- `micro`: pooled TP/FP/FN/TN across all fields, then the formulas above;
- `macro`: the unweighted mean of each field’s score.

A field with an undefined component is excluded from that macro component and
listed in `macro.excluded[metric]`; the CLI and UI print an explicit note for
each exclusion. Micro averages pool counts, so a field with more instances has
more influence. Macro averages give each field equal weight, so the two can
differ (and the unit tests include a hand-computed example where they do).

## Level 2 - routing (error detection)

### Positive class

The positive truth is the **fixed golden `needs_review` label**: a record is a
problem record when the synthetic document requires review because at least one
required field is missing, conflicting, ambiguous, unparseable, or otherwise
not safely auto-acceptable. The label is fixed and does not change when
extraction improves. A record with no golden problem is a clean record.

The predicted positive is: **the system routed the record to `human_review`**
(any of R1-R5 fired). Everything else is a predicted negative
(`auto_accept`).

| | Routed (predicted positive) | Auto-accepted (predicted negative) |
| --- | --- | --- |
| Golden problem (`needs_review = true`) | **TP** | **FN** |
| Golden clean (`needs_review = false`) | **FP** | **TN** |

### Routing metrics

- **Precision** = `TP / (TP + FP)`: share of routed records that truly had a
  problem. This is reviewer efficiency - how much of the queue is useful.
- **Recall** = `TP / (TP + FN)`: share of problem records that were routed.
  This is safety - how many problems the system caught.
- **F1** = `2PR / (P + R)`.
- **F2** = `5PR / (4P + R)` (beta = 2). It weights recall more heavily because a
  missed error is treated as more costly than an extra review.
- **Accuracy** = `(TP + TN) / (TP + FP + FN + TN)`. It is reported next to the
  others, never instead of them.

A zero denominator is `undefined`, exactly as in Level 1.

### Silent errors

A **silent error** is a record that was **auto-accepted** and has **at least one
wrong normalized field value** compared with the golden set. The system says
“no review needed” and is wrong. The evaluation reports:

- `count`: number of such records;
- `auto_accepted`: number of auto-accepted records;
- `rate`: `count / auto_accepted` (`undefined` when there are none);
- `record_ids`: the affected held-out records.

Seeded held-out records include three golden problem records where no R1-R5 rule
fires (the footnote cases). They are routed to `auto_accept`, so they are both
FN routing cases and silent errors. The precision-recall curve and routing
recall therefore do not start at 1.0 by construction.

### Accuracy paradox

The evaluation also computes a **never-route baseline**: always predict
`auto_accept`. It catches zero problem records (recall `0.0000`) and has
undefined precision/F1/F2, yet its accuracy is just the share of clean records.
On the seeded held-out split that accuracy is higher than the baseline router’s
accuracy, which shows why accuracy alone is a misleading target. The confusion
matrix, recall and F2 are always shown with it.

### Precision-recall curve for routing

The Eval page sweeps the **R4 confidence threshold** over `0.00`, every observed
confidence value in the held-out extraction, the current threshold (`0.80`) and
`1.00`. At each threshold the full held-out split is routed again with R1, R2,
R3 and R5 unchanged. The curve plots routing precision against routing recall
and marks the point for the current threshold.

The curve is **step-like**: routing is a deterministic rule set, not a
continuous score. Even at an R4 threshold of `0.00`, recalls cannot fall below
the floor set by the non-R4 rules (`non_r4_recall_floor` in the API). Points
with undefined precision are kept in the API payload with `null` and omitted
from the plotted line.

## Determinism share and rule-resolved accuracy

A promoted rule resolves a field when it supplies that field’s primary value;
the field then carries `provenance.origin = "rule"` and the rule ID/version.

- **Determinism share** = fields whose primary value came from an enabled
  promoted rule / all held-out field slots (`12 * 7 = 84`).
  Displayed as a percentage with counts. Rejected rules, disabled rules and
  soft phrase mappings (which still run through the model extractor) do not
  count.
- **Rule-resolved accuracy** = correct fields among rule-resolved fields /
  rule-resolved fields. It is `undefined` when no rule resolves a field. This is
  shown next to determinism share so a rising share cannot hide a bad rule.

The Rules page charts both the share and the counts across learning cycles:
cycle 0 is the baseline with no promoted rules, and each rule candidate creates
one cycle. A rejected candidate leaves the share flat. The current live share
also changes when a rule is disabled with the UI toggle or
`make rule-rollback`.

## Rule-promotion learning loop

1. Reviewer corrections are grouped by `(field, normalized pattern)`.
2. A cluster becomes eligible when its count reaches `RULE_CLUSTER_THRESHOLD`
   (default `3`). Corrections come only from the learning split.
3. Eligible clusters generate a candidate rule: a regex (default), a lookup
   table, or a normalization. Each candidate has an ID (`DR-001`, ...), version,
   plain-English description, pattern/body, and rollback command
   (`make rule-rollback RULE=DR-001`).
4. Each candidate is evaluated on the **held-out** split:
   - **fires**: number of held-out records on which the rule produces a value;
   - **rule precision** = correct fires / all fires;
   - **coverage** = correct fires / all gold-positive values for the rule’s
     target field (`undefined` if none);
   - **support** = fires;
   - overall **micro-F1** and **routing recall** before and after adding the
     rule to the current promoted set.

### Promotion gates

A candidate is promoted only if **all** of these pass:

1. **Rule precision** >= `RULE_MIN_PRECISION` (default `0.98`).
2. **Support** >= `RULE_MIN_SUPPORT` (default `5` fires on held-out).
3. **Routing recall** does not drop.
4. **No previously correct record regresses** - a record that was fully correct
   before (all 7 normalized fields and route correct) must remain fully correct.

Micro-F1 before and after is always printed, but the four checks above are the
gate. The rejection output names every blocked check, with actual values.

The deliberately bad candidate in the synthetic data is
`DR-002` (`original principal amount of` for `facility_amount`). On its
learning-set corrections it fires 3 times and is correct 3 times. On held-out it
fires 2 times and is correct once (precision `0.5000`), falls short of support
(`2 < 5`), and regresses `record_heldout_original_vs_current` from
`75000000.00` to `50000000.00`. It is rejected.

### Soft extractor candidates

Soft candidates (new phrase mappings for the mock extractor, or few-shot
examples for the Claude prompt) are accepted only if:

1. held-out micro-F1 does not drop;
2. held-out routing recall does not drop;
3. no previously correct held-out record regresses.

These are evaluated independently against the reproducible baseline. Accepted
soft changes still carry model provenance; only promoted deterministic rules
count toward determinism share.

## Reproducible runs, live state and drift

- `make learn` writes a timestamped directory under `runs/` containing
  `learn_report.json`, `mock_active.json` and `registry.json`, and updates
  `reports/learn_latest.json` for the UI. It does **not** overwrite live state.
- `make learn RESET=1` (equivalently `python scripts/learn.py --reset`) copies
  the accepted mock config and rule registry into the live locations
  (`extractor_config/mock_active.json`, `rules/registry.json`).
- Live toggles via the Rules page or `make rule-rollback RULE=...` change the
  live registry. When the live enabled/disabled state differs from the
  reproducible learning baseline in the latest report, the Rules and Eval pages
  show a drift banner and name the differing rules.

## Audit events

The audit log is append-only JSONL (`data/runtime/audit_log.jsonl`).

- `routing`: written at routing time with `rule_ids_fired` and `route`.
- `auto_accept_decision`: the deterministic auto-accept decision.
- `reviewer_decision`: the reviewer action, reviewer name, and before/after
  values for a human review.

Seeded entries are system-generated and use the fixed seed clock
`2026-02-14T09:00:00Z` (`origin: seeded_system`). Runtime review events use the
current UTC time (`origin: runtime`).

## Commands

```bash
make seed-data        # regenerate the 40 excerpts, golden set, corrections, runtime baseline
make eval              # per-field / micro / macro + routing + silent errors + determinism (before/after)
make learn             # evaluate candidates; writes runs/<id>/ and reports/learn_latest.json
make learn RESET=1    # same, and apply accepted changes to live state
make test              # pytest, including hand-computed metric examples
```
