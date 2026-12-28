# Site audit - grounded-review.ssc-i.com

**SYNTHETIC DEMO - NOT REAL DATA**

- **Audit date:** 2026-12-28 (UTC)
- **Target:** https://grounded-review.ssc-i.com
- **Tools:** `curl`, Lighthouse `13.9.1`, axe-core `4.14.1`, Google Chrome `157.0.8103.78` headless, and a small Chrome DevTools Protocol script for direct-route, 375px banner, and link-crawl checks.
- **Pre-fix deployed state:** commit `6be950a` (raw static root; `/` returned `index.py`; `/api/health` returned 404).
- **Post-fix verified state:** commit `f69bc55`, deployed live at the target URL during this audit.
- **Syntax and test verification after fixes:**

```text
$ make test
.venv/bin/python -m pytest -q
........................................................................ [ 68%]
.................................                                        [100%]
# 105 tests, exit 0

$ make check-data
Benchmark check OK: 303 generated files match data/benchmark/SHA256SUMS (aggregate 86e5025726ad258bee077ec00d584165b411e6119fb94e304efa8a06d604fd03).

$ make frontend-build
✓ built in 335ms
```

All counts and scores below are from the live target unless a row explicitly says **preview**. The preview used for the rate-limit burst and the nightly-reset checks was a fresh Vercel deployment of the same working tree.

---

## Summary

| # | Item | Pre-fix live | Post-fix live | Notes |
| --- | --- | --- | --- | --- |
| 1 | Direct-load `/review`, `/rules`, `/eval`, `/audit` (SPA fallback) | **PASS** (shell only) | **PASS** | Direct HTTP 200 and correct route component/title for each route |
| 2 | OG/Twitter, canonical, favicon, per-route title, noscript, 1200x630 image | **FAIL** | **PASS** | All tags and files are served live |
| 3 | Lighthouse desktop + 375px mobile; axe-core every route | **FAIL** (SEO 91; axe 5/5 routes with violations) | **PASS** | Lighthouse accessibility/SEO/best-practices 100 on all 10 runs; axe 0 violations |
| 4 | Security headers and no parent-domain cookies | **FAIL** (HSTS only) | **PASS** | CSP, nosniff, frame protection, referrer, permissions, COOP added; no cookies |
| 5 | Public mode: no shared-state writes, no API key, rate/input limits | **FAIL** | **PASS** for read-only, key, limits | Nightly reset requires `CRON_SECRET` in Vercel; see action below |
| 5b | Nightly reset runs | **FAIL** (endpoint 404) | **ACTION REQUIRED** | Handler and cron config are deployed; live `cron_secret_configured` is `false`, so live reset returns 503 until the Vercel env var is added |
| 6 | Synthetic banner visible and unclipped at 375px on every route | **PASS** (prior 375px check) | **PASS** | CDP geometry shows banner fully in viewport on all five routes |
| 7 | Internal links crawl | **PASS** (nav links) | **PASS** | Nav links and metadata routes all return 200 with correct content types |

---

## 1. Direct-load of SPA routes

### Pre-fix evidence

```text
GET /review -> HTTP 200 text/html 525 bytes (SPA shell)
GET /rules  -> HTTP 200 text/html 525 bytes (SPA shell)
GET /eval   -> HTTP 200 text/html 525 bytes (SPA shell)
GET /audit  -> HTTP 200 text/html 525 bytes (SPA shell)
```

The shell loaded, but the pre-fix site had no per-route title and the pre-fix Eval page had no `<h1>` while loading, so axe recorded `page-has-heading-one` on `/eval`. That accessibility issue is fixed in item 3.

### Post-fix evidence (live, headless Chromium direct navigation)

| URL | HTTP | `document.title` | Rendered `<h1>` |
| --- | --- | --- | --- |
| `https://grounded-review.ssc-i.com/` | 200 | `Walkthrough · grounded-review` | `What happens when a financial review is missing a source?` |
| `https://grounded-review.ssc-i.com/review` | 200 | `Review queue · grounded-review` | `Review queue` |
| `https://grounded-review.ssc-i.com/rules` | 200 | `Rules · grounded-review` | `Rules` |
| `https://grounded-review.ssc-i.com/eval` | 200 | `Evaluation · grounded-review` | `Evaluation` |
| `https://grounded-review.ssc-i.com/audit` | 200 | `Audit log · grounded-review` | `Audit log` |

**Verdict: PASS.**

---

## 2. Metadata, favicon, per-route title, noscript and preview image

### Pre-fix evidence (FAIL)

`GET https://grounded-review.ssc-i.com/` returned this head (abridged):

```html
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="description" content="Synthetic demo: evidence routing for credit-agreement extraction" />
<title>grounded-review · Synthetic demo</title>
<script type="module" crossorigin src="/assets/index-oZYGcwOF.js"></script>
<link rel="stylesheet" crossorigin href="/assets/index-ly4yYMr7.css">
```

Missing before the fix:

- canonical link
- Open Graph tags
- Twitter card tags
- favicon link and favicon file
- per-route `document.title`
- `<noscript>` fallback
- 1200x630 social preview image
- valid `/robots.txt` and `/sitemap.xml` (`/robots.txt` returned the SPA HTML, which Lighthouse flagged as invalid)

### Post-fix evidence (live, PASS)

`GET https://grounded-review.ssc-i.com/` now contains:

```html
<link rel="canonical" href="https://grounded-review.ssc-i.com/" />
<link rel="icon" type="image/svg+xml" href="/favicon.svg" />
<meta property="og:type" content="website" />
<meta property="og:site_name" content="grounded-review" />
<meta property="og:title" content="grounded-review · What happens when a financial review is missing a source?" />
<meta property="og:description" content="Synthetic demo: deterministic evidence routing for credit-agreement extraction, with a held-out-gated learning loop." />
<meta property="og:url" content="https://grounded-review.ssc-i.com/" />
<meta property="og:image" content="https://grounded-review.ssc-i.com/og-image.png" />
<meta property="og:image:type" content="image/png" />
<meta property="og:image:width" content="1200" />
<meta property="og:image:height" content="630" />
<meta property="og:image:alt" content="grounded-review - What happens when a financial review is missing a source? Synthetic demo - not real data." />
<meta name="twitter:card" content="summary_large_image" />
<meta name="twitter:title" content="grounded-review · What happens when a financial review is missing a source?" />
<meta name="twitter:description" content="Synthetic demo: deterministic evidence routing for credit-agreement extraction, with a held-out-gated learning loop." />
<meta name="twitter:image" content="https://grounded-review.ssc-i.com/og-image.png" />
<meta name="twitter:image:alt" content="grounded-review - What happens when a financial review is missing a source? Synthetic demo - not real data." />
<noscript>...</noscript>
```

Per-route `document.title` and canonical/OG/Twitter title updates are applied in `frontend/src/App.jsx` (`updateDocumentMeta`) and confirmed by the table in item 1.

Static metadata routes on the live domain:

```text
/robots.txt  -> 200 text/plain; charset=utf-8 79
/sitemap.xml  -> 200 application/xml; charset=utf-8 545
/favicon.svg  -> 200 image/svg+xml 527
/og-image.png -> 200 image/png 560352
```

The committed preview image is `backend/app/static/og-image.png`; its PNG IHDR is `1200 x 630`, asserted by `backend/tests/test_vercel_deploy.py`.

**Verdict: PASS.**

---

## 3. Lighthouse and axe-core

### Pre-fix axe-core findings (live)

| Route | Violations |
| --- | --- |
| `/` | `landmark-no-duplicate-banner`, `landmark-unique` |
| `/review` | `color-contrast` (1), `landmark-no-duplicate-banner`, `landmark-unique`, `scrollable-region-focusable` |
| `/rules` | `color-contrast` (11), `landmark-no-duplicate-banner`, `landmark-unique`, `scrollable-region-focusable` |
| `/eval` | `landmark-no-duplicate-banner`, `landmark-unique`, `page-has-heading-one` |
| `/audit` | `color-contrast` (1), `landmark-no-duplicate-banner`, `landmark-unique` |

Root cause and fixes:

- `.synthetic-banner` used `role="banner"` while the page already had a `<header>`; changed to `<aside aria-label="Synthetic demo notice">`.
- `--muted` was `#64748b` (4.35:1 on the page background); changed to `#475569`.
- Scrollable `<pre>` and table/chart wrappers are now keyboard-focusable (`tabIndex={0}`).
- The Eval loading state now renders its `<h1>` before the API resolves.
- Eval heading levels were corrected (`h4` under `h2` became `h3`), so Lighthouse’s `heading-order` audit passes.

### Pre-fix Lighthouse (live, home only)

| Form factor | Performance | Accessibility | Best practices | SEO |
| --- | ---: | ---: | ---: | ---: |
| Desktop | 98 | 100 | 100 | 91 |
| 375px mobile | 94 | 100 | 100 | 91 |

The SEO failure was `robots.txt is not valid` because `/robots.txt` was returning the SPA HTML.

### Post-fix axe-core (live, 1440px desktop and 375px mobile)

| Route | Desktop violations | 375px mobile violations |
| --- | ---: | ---: |
| `/` | 0 | 0 |
| `/review` | 0 | 0 |
| `/rules` | 0 | 0 |
| `/eval` | 0 | 0 |
| `/audit` | 0 | 0 |

### Post-fix Lighthouse (live, all routes)

| Route | Form factor | Performance | Accessibility | Best practices | SEO |
| --- | --- | ---: | ---: | ---: | ---: |
| `/` | Desktop | 98 | 100 | 100 | 100 |
| `/` | 375px mobile | 97 | 100 | 100 | 100 |
| `/review` | Desktop | 100 | 100 | 100 | 100 |
| `/review` | 375px mobile | 98 | 100 | 100 | 100 |
| `/rules` | Desktop | 97 | 100 | 100 | 100 |
| `/rules` | 375px mobile | 92 | 100 | 100 | 100 |
| `/eval` | Desktop | 92 | 100 | 100 | 100 |
| `/eval` | 375px mobile | 91 | 100 | 100 | 100 |
| `/audit` | Desktop | 100 | 100 | 100 | 100 |
| `/audit` | 375px mobile | 98 | 100 | 100 | 100 |

Performance scores vary run to run; the table is the measured live run. Accessibility, best-practices and SEO are 100 on every route and both form factors.

**Verdict: PASS.**

---

## 4. Security headers and cookies

### Pre-fix evidence (live, FAIL)

```text
$ curl -sS -D - -o /dev/null https://grounded-review.ssc-i.com/
strict-transport-security: max-age=63072000
# no CSP, no X-Content-Type-Options, no X-Frame-Options, no Referrer-Policy, no Permissions-Policy
# no Set-Cookie
```

### Post-fix evidence (live, PASS)

Headers on `https://grounded-review.ssc-i.com/` and `/api/health`:

```text
strict-transport-security: max-age=63072000; includeSubDomains; preload
content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests
x-content-type-options: nosniff
x-frame-options: DENY
referrer-policy: strict-origin-when-cross-origin
permissions-policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
cross-origin-opener-policy: same-origin
x-permitted-cross-domain-policies: none
```

Implemented in both `vercel.json` (for CDN static responses) and FastAPI middleware (`backend/app/security.py`, `backend/app/main.py`) so local and deployed responses match. Tests assert all of the above header values.

Cookies:

```text
$ curl -c cookies.txt https://grounded-review.ssc-i.com/ ...
$ cat cookies.txt
# Netscape HTTP Cookie File
# ... no cookie lines ...
```

No `set-cookie` header was returned by `/`, `/api/health`, `/api/queue`, `/api/rules`, `/api/eval`, `/api/audit` or `/api/walkthrough`, and no parent-domain cookies are set.

**Verdict: PASS.**

---

## 5. Public mode, API key, rate limits, input limits and nightly reset

### Pre-fix evidence (live, FAIL)

- `POST /api/records/record_missing_source/review` with `{}` returned `422` (normal review validation), not a public-mode denial.
- `POST /api/rules/DOES-NOT-EXIST/toggle` returned `404`, not a public-mode denial.
- A 70KB review body was parsed by FastAPI (returned the normal `422` flagged-field message); no request-size limit.
- `/api/internal/nightly-reset` returned `404`; no reset endpoint or cron schedule existed.
- No rate-limit headers were present.

### Post-fix: public read-only mode (live, PASS)

`GET https://grounded-review.ssc-i.com/api/health` returns:

```json
{
  "public_mode": true,
  "extractor": "mock",
  "anthropic_api_key_set": false,
  "model_name_set": false,
  "claude_forced_off_in_public_mode": false,
  "max_request_body_bytes": 65536,
  "rate_limit": {"max_requests": 120, "mutation_max_requests": 20, "window_seconds": 60},
  "nightly_reset": {"schedule": "0 3 * * *", "last_reset": null, "cron_secret_configured": false}
}
```

- Public mode is automatic when Vercel sets `VERCEL` and can be forced with `PUBLIC_MODE=1`; `extractor_name()` returns `mock` in public mode even if `EXTRACTOR=claude` is configured. Tests verify this.
- No API key is present: live `anthropic_api_key_set` and `model_name_set` are both `false`; `extractor` is `mock`; the frontend JS bundle contains `0` occurrences of `ANTHROPIC_API_KEY`.
- Visitor writes are blocked on the live domain:

```text
POST /api/records/record_missing_source/review -> HTTP 403
{"detail":"Public read-only demo: visitor review actions are disabled and do not change shared state."}

POST /api/rules/DR-001/toggle -> HTTP 403
{"detail":"Public read-only demo: visitor rule toggles are disabled and do not change shared state."}
```

- Shared state is unchanged after those attempts: the SHA-256 of `GET /api/audit` and `GET /api/rules` before and after were identical (`PUBLIC_STATE_UNCHANGED=yes`).

### Post-fix: input limits (live, PASS)

```text
POST /api/records/record_conflicting_amount/review  (70KB body)
-> HTTP 413
{"detail":"Request body too large; maximum is 65536 bytes."}

GET /api/audit?limit=9999
-> HTTP 422
{"detail":[{"type":"less_than_equal","loc":["query","limit"],"msg":"Input should be less than or equal to 500","input":"9999","ctx":{"le":500}}]}
```

Additional model limits covered by tests: field edit values `max_length=500`, reviewer names `max_length=80`, unknown review keys rejected, flagged-field decisions required.

### Post-fix: rate limits (PASS)

- Live API responses include `x-ratelimit-limit` and `x-ratelimit-remaining`; mutation calls use the separate `20 / 60s` bucket.
- A 125-request burst against `/api/health` on the fresh preview of the same working tree produced:

```text
codes {200: 117, 429: 8}
last (429, '120', '0', '18', '{"detail":"Rate limit exceeded. Please retry later."}')
# status, x-ratelimit-limit, x-ratelimit-remaining, retry-after, body
```

- The limiter is in-memory per warm function instance; on Vercel it is a best-effort public-demo control rather than a globally shared quota. Tests exercise configurable limits (`RATE_LIMIT_MAX_REQUESTS`, `RATE_LIMIT_MUTATION_MAX_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS`) and the 429/`Retry-After` response.

### Post-fix: nightly reset (ACTION REQUIRED on live)

- `vercel.json` defines the cron `{"path": "/api/internal/nightly-reset", "schedule": "0 3 * * *"}`.
- The handler requires `Authorization: Bearer $CRON_SECRET` using a constant-time comparison, returns `401` for a missing/wrong token, and `503` when `CRON_SECRET` is not configured.
- Live currently reports `cron_secret_configured: false`, and the live endpoint returns:

```text
GET /api/internal/nightly-reset -> HTTP 503
{"detail":"Nightly reset is not configured: CRON_SECRET is required."}
```

- Local verification with `CRON_SECRET=audit-secret`:

```text
no auth      -> HTTP 401
wrong bearer -> HTTP 401
correct bearer -> HTTP 200
audit file   -> 0 bytes
reviews file -> {}
marker        -> {"reset_at":"2026-12-28T10:32:54Z","public_mode":true,"schedule":"0 3 * * *", ...}
health.nightly_reset -> {'schedule': '0 3 * * *', 'last_reset': '2026-12-28T10:32:54Z', 'cron_secret_configured': True}
```

**Action required to make the live scheduled reset run:** add `CRON_SECRET` (a random value of at least 16 characters) in Vercel Project Settings → Environment Variables, then redeploy. Vercel cron calls run only on production deployments. The code, cron path and local behavior are verified; the live scheduled invocation cannot be confirmed until that secret is set.

---

## 6. Synthetic banner at 375px

Live CDP measurements at `375 x 812` on every route (headless Chromium):

| Route | Banner text | Banner rect (`left, top, right, bottom`) | Fully visible | Clipped descendants |
| --- | --- | --- | --- | --- |
| `/` | `SYNTHETIC DEMO - NOT REAL DATA` + subtitle | `0, 0, 375, 87` | true | `[]` |
| `/review` | same | `0, 0, 375, 87` | true | `[]` |
| `/rules` | same | `0, 0, 375, 87` | true | `[]` |
| `/eval` | same | `0, 0, 375, 87` | true | `[]` |
| `/audit` | same | `0, 0, 375, 87` | true | `[]` |

The banner wraps to multiple lines; it has no fixed height or horizontal clipping. Page-level `documentElement.scrollWidth` equals the emulated viewport width on every route (no horizontal page overflow); wide tables and the determinism chart scroll inside their own containers and are keyboard-focusable.

**Verdict: PASS.**

---

## 7. Internal links

Headless Chromium collected every `a[href]` on all five routes and requested each target. The only internal destinations are the five SPA routes:

```text
200 https://grounded-review.ssc-i.com/
200 https://grounded-review.ssc-i.com/review
200 https://grounded-review.ssc-i.com/rules
200 https://grounded-review.ssc-i.com/eval
200 https://grounded-review.ssc-i.com/audit
```

Metadata/static targets requested separately:

```text
/robots.txt 200
/sitemap.xml 200
/favicon.svg 200
/og-image.png 200
/api/health 200
/api/walkthrough 200
/api/queue 200
/api/rules 200
/api/audit 200
/api/eval 200
```

No broken internal links were found. The navigation is client-side React Router; anchors are real `<a href>` elements, and direct loads of every route succeed.

**Verdict: PASS.**

---

## Addendum: audit log display on the read-only Vercel deployment

**Observed after the first fix deployment:** `GET https://grounded-review.ssc-i.com/api/audit` returned `{"entries":[],"count":0}` even though the Audit page rendered correctly.

**Cause:** The seeded audit log is generated at runtime into `data/runtime/audit_log.jsonl`, which is gitignored and therefore not in the Git-based Vercel bundle. Vercel also does not run `scripts/seed_data.py` at startup. The API therefore had no runtime audit entries to return.

**Fix (commit `608e2d0`):**

- `scripts/seed_data.py` now also writes a committed, read-only baseline `data/audit_seed.jsonl` from the real seeded pipeline run.
- It contains 54 walkthrough-only system-generated entries: 40 `routing` events and 14 `auto_accept_decision` events. Every entry has `system_generated: true`, `origin: seeded_system`, and the fixed seed clock `2026-02-14T09:00:00Z`. It contains no benchmark records.
- `service.get_audit_log()` returns runtime entries when present; otherwise it falls back to the committed seed and reports `audit_source: "seeded_read_only"`. Reading the fallback does not create or modify any runtime file.
- Benchmark learning runs still write no audit events, and public-mode visitor actions are still blocked with HTTP 403.

**Live verification after redeploy:**

```text
GET https://grounded-review.ssc-i.com/api/audit
{
  "audit_source": "seeded_read_only",
  "total_count": 54,
  "count": 54,
  "public_mode": true
}
entry_types = {"auto_accept_decision", "routing"}
first = record_clean_09 auto_accept_decision system_generated=True timestamp=2026-02-14T09:00:00Z
bench_entries = 0
```

The Audit page now displays the 54 seeded events when the runtime log is absent. A local review or an internal auth reset that adds runtime entries takes precedence over the fallback.

## Files changed for these fixes

- `frontend/index.html` - canonical, Open Graph, Twitter card, favicon, noscript, preview image metadata
- `frontend/src/App.jsx` - per-route title/description/canonical/OG/Twitter updates; banner landmark fix
- `frontend/public` replaced by `backend/app/static/` - favicon, robots, sitemap, 1200x630 `og-image.png`; Vite uses it as `publicDir`
- `frontend/src/styles.css` - contrast and focus-visible fixes
- `frontend/src/components/Common.jsx`, `frontend/src/pages/*` - scrollable-region keyboard access, heading levels, Eval loading `<h1>`, public read-only UI notices
- `backend/app/main.py` - security headers, rate limiting, request-size limit, audit query limit, nightly-reset route
- `backend/app/security.py` - header constants, public-mode errors, sliding-window limiter
- `backend/app/config.py` - `public_mode()`, mock forcing, limits, reset settings
- `backend/app/service.py` - public-mode 403s, explicit flagged-field review requirement, no live correction file, nightly reset, dataset labels
- `backend/app/models.py` - input length/extra-key validation
- `backend/app/rules.py` - R6 footnote validator (promoted candidate)
- `vercel.json` - CSP and security headers, nightly cron, FastAPI preset
- `backend/tests/test_public_mode.py` - public-mode, rate-limit, input-limit, header, metadata, nightly-reset tests
- `backend/tests/test_vercel_deploy.py` - metadata, header, cron and 1200x630 image assertions

## Addendum - later UI/metrics changes

After this audit, the UI was refined again (see commits after `9ff6f7d`):

- The full-width synthetic banner was replaced by one compact **header badge** plus one collapsible **“About these numbers”** panel per page. The badge still reads `SYNTHETIC DEMO - NOT REAL DATA` and remains fully visible at 375px (CDP measured it at `left=16, right=249, top=106, bottom=137` on every route, with no page-level horizontal overflow).
- A new `/about` route was added; the sitemap and Vercel SPA rewrites include it.
- The Eval page added **Review rate** and **Routing precision** cards, plus residual and R6 format-drift sections.
- Intervals were revised: Wilson 95% for all proportion metrics; seeded record-level bootstrap 95% only for F1, F2 and macro averages, with point-inclusive endpoints and Clopper-Pearson fallback for degenerate bootstraps. This fixed the micro-F1 point estimate previously falling outside its bootstrap interval (the bootstrap encoder had counted wrong non-null values as FP only instead of FP+FN).

## Addendum - third-round review fixes (commit `7a7b245`)

**Local verification:**

```text
$ make test
# 123 pytest tests passed; 3 frontend eval-summary Node tests passed (exit 0)

$ make check-data
Benchmark check OK: 303 generated files match data/benchmark/SHA256SUMS (aggregate 7d056bbb4de6c87f038792ee4b7c063c37e6ed96c6937032a1e018f7bc752326).

$ make learn RESET=1
R4 confidence threshold selection: selected 0.90 on the learning split; baseline/default 0.80
Final held-out: 10 of 110 silent errors; routing precision 0.5455; recall 0.7826; micro-F1 0.9245 [0.9099, 0.9406]
```

**Live verification after deployment** (https://grounded-review.ssc-i.com, headless Chrome plus direct HTTP):

- `GET /` -> 200 React app; `GET /api/health` -> 200 with `confidence_threshold: 0.9`; `GET /api/eval` -> 200.
- 45/45 browser/HTTP checks passed, including:
  - Eval card and Level 2 box both show **10 of 110 held-out records**; no `run_dir` or filesystem path appears in the public Eval page or `/api/eval`.
  - Eval shows the R4 threshold selection note (`0.90`, baseline `0.80`), the mock-confidence `0.90`/`0.91` cliff note, the efficient frontier, and the 1%-50% illustrative prevalence slider (default `41.82%`, recomputes routing precision, review rate and silent-error rate from held-out sensitivity/FPR).
  - Rules R6 card shows the real detection regex and cue list, `routing validator`, `0 corrections` and its 6 benign-footnote guard records; DR-001 shows `support met: fires=14 (required >= 10)`, 14 labelled generated support records and guard records that did not fire; DR-004 shows marginal F1 delta `0.0000` with the soft-mapping explanation; DR-005's rejection reason mentions insufficient support once.
  - Review public sandbox offers **Request source document**, produces a client-side preview with `requested_source_documents`, sets `persisted: false`, and makes no POST request.
  - Walkthrough/review/audit display absent fields as `Not stated`.
  - At `375 x 812` on `/`, `/review`, `/rules`, `/eval`, `/audit` and `/about`: `documentElement.scrollWidth == 375`, no page-level horizontal overflow, and every header badge/link is within the viewport (badge `26..239.4`, GitHub `16..56.8`, Case note `68.8..128.6`, About `140.6..174.8`, SSC-i `186.8..221.1`).
  - Public-mode `POST /api/records/record_missing_source/review` with `request_source_document` and `POST /api/rules/DR-001/toggle` both return 403; the live audit log is unchanged.

---

## Addendum - final polish and eval review fixes (fourth round)

Local verification was run on the built frontend with `http://127.0.0.1:8765`
(local mode) and `PUBLIC_MODE=1` on `http://127.0.0.1:8766` (public read-only).

```text
$ make test
# 128 pytest tests passed (exit 0)
# 16 frontend Node tests passed across evalSummary, intervalMethods,
# rulesEvidence and chartLayout (exit 0)

$ make check-data
Benchmark check OK: 303 generated files match data/benchmark/SHA256SUMS (aggregate 7d056bbb4de6c87f038792ee4b7c063c37e6ed96c6937032a1e018f7bc752326).

$ make learn RESET=1
R4 confidence threshold selection: selected 0.90 on the learning split; baseline/default 0.80; criterion: maximize routing F2 on the learning split; tie-break lower review rate, then higher threshold
  The cliff between 0.90 and 0.91 is an artifact of the mock extractor's discrete confidence values. The held-out split is not used to choose the threshold.
  criterion max_f2 (Maximize routing F2): selects 0.90 - precision=0.7059 recall=1.0000 F2=0.9231 review_rate=26.84% [active]
  criterion min_review_rate_recall_090 (Lowest review rate with recall >= 0.90; recall constraint >= 0.90): selects 0.90 - precision=0.7059 recall=1.0000 F2=0.9231 review_rate=26.84%
  Learning-split efficient frontier:
    thresholds 0.80, 0.90: precision=0.7059 recall=1.0000 F2=0.9231 review_rate=26.84%
SILENT ERRORS (headline): 10 of 110 held-out records (9.09% [0.0501, 0.1593])
Determinism share: 42 / 770 (5.45% [0.0406, 0.0729]); model-resolved 728; rule-resolved accuracy: 1.0000 [0.9162, 1.0000] (42/42); interval method: wilson
```

**Headless Chrome verification: 153/153 checks passed** (all six routes -
`/`, `/review`, `/rules`, `/eval`, `/audit`, `/about` - at `1280`, `1024`
and `375` px unless noted):

- **Header clipping:** for every route and width, `.app-header` right edge is
  at `<= innerWidth`, `document.documentElement.scrollWidth <= innerWidth`, and
  every synthetic banner, brand text and header link is inside the viewport
  (zero clipped elements). At `1280` px the banner/links are right-aligned
  with the `32` px gutter; at `1024` px and below they stack left-aligned under
  the brand. Measured `1280`: actions `997.6..1248`, header right `1280`;
  `1024`: actions `32..992`, header right `1024`; `375`: actions `16..359`,
  header right `375`.
- **Interval badges:** Rules metric labels show `LIVE DETERMINISM SHARE
  [WILSON]` and `RULE-RESOLVED ACCURACY [WILSON]`; Eval Level 1 headers show
  `BEFORE/AFTER P [WILSON]`, `BEFORE/AFTER R [WILSON]`, `BEFORE/AFTER F1
  [BOOT]`; the macro row is marked `[BOOT]`; the micro note states that the
  seven field slots within a record are correlated. Backend
  `interval_method` metadata matches the badge mapping.
- **Determinism chart:** at `1280`, `1024` and `375` px all 7 cycles
  (0..6, including `R6 promoted (validator)`) are visible inside the viewport,
  the chart wrap has no hidden horizontal overflow, and the indicator reads
  `Showing all 7 cycles...`.
- **Rules page:** all 6 candidates appear in the summary table with status,
  held-out precision, support and blocked-by; 11 jump links are present and
  navigate; every evidence table starts collapsed to 3 rows with a `Show all N
  rows` toggle; R6 rows show `TRUE POSITIVE` and, after expanding, 15 true
  positives + 6 `FALSE POSITIVE`; R6 cost is `1.40 flags per true catch (21 /
  15; 6 false positives)`.
- **Walkthrough:** `Start here` has exactly 3 takeaways and shows R6 cost per
  true catch `1.40 flags per true catch - 21 flags / 15 true catches, including
  6 benign false positives`.
- **Eval:** learning-split and held-out frontiers are side by side, the
  difference note names 190/110 records and 36/46 problem records, both
  criteria (`max_f2` active, `min_review_rate_recall_090` option) are shown,
  prevalence presets set 10%, 5%, 1% and Observed (41.82%), inputs stay
  visible, and the 1% callout reports 98.34% of review load as false positives
  (precision 1.66%, review rate 47.19%). PR chart annotations are inside the
  plot and pairwise non-overlapping at all three widths.
- **Dataset chips:** every page shows `40-record walkthrough set` or
  `300-record benchmark` next to its title (About shows both).
- **Neutral names:** walkthrough record IDs/titles and the 54 audit seed rows
  contain no `heldout`/`Held-out`; the audit table shows e.g. `Footnote
  example: margin`, `Footnote example: facility amount`, `Footnote example:
  leverage`.
- **Public mode:** `POST /api/records/record_missing_source/review` and `POST
  /api/rules/DR-001/toggle` return `403`; the audit log is unchanged.

**375px captures of every page** (`docs/screenshots/`): `mobile-walkthrough-375.png`,
`mobile-review-375.png`, `mobile-rules-375.png`, `mobile-eval-375.png`,
`mobile-audit-375.png`, `mobile-about-375.png`. All six captured at `375 x
812` (`isMobile`), full page; each reports `scrollWidth == 375`, header right
edge `375`, zero clipped header elements and zero page errors. Desktop captures
were refreshed for all six pages too (`walkthrough.png`, `review-queue.png`,
`rules.png`, `eval.png`, `audit-log.png`, `about.png`).

**Live deployment verification** (`https://grounded-review.ssc-i.com`, commit
`ac48536`, public read-only mode): the same 153 browser/HTTP checks passed
online (153/153, exit 0) - `/api/health` reports `confidence_threshold: 0.9`
and `public_mode: true`; the live Eval API includes the learning-split sweep
and neutral walkthrough names; all six routes have unclipped headers at 1280,
1024 and 375 px; all seven determinism cycles including R6 are visible; the
Rules summary/evidence toggles/validator labels and the Walkthrough Start here
panel render as specified; and public POST attempts return 403 without changing
the live audit log.
