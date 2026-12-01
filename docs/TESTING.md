# Verification

## Automated checks

Use Node.js 22 and Python 3.12. CI runs the frontend, API, model and deployment-tool checks independently.

From the repository root, the read-only deployment checker has its own offline tests:

```powershell
python -m unittest discover -s scripts/tests -v
```

From client/:

```powershell
npm ci
npm test
npm run lint
$env:VITE_USE_MOCK = 'false'
$env:VITE_API_URL = 'https://your-api.onrender.com'
npm run build
```

A real production build requires an absolute HTTPS API origin (HTTP is accepted only for local development hosts). Explicit mock builds may omit it. Client tests cover preferences, storage failures, Hindi errors, profile edits, request cleanup, date filters, checkout availability and token handling, separate auth modes, and password byte limits.

From server/:

```powershell
python -m pip install --upgrade pip==26.2
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Set TEST_DATABASE_URL to a disposable PostgreSQL database for the PostgreSQL tests and API integration tests. Each suite creates and drops only its own random test schema. Without the variable, API tests use temporary SQLite and the PostgreSQL variants are skipped. Deployed startup accepts PostgreSQL only.

Tests cover schema migration, persistence, IDs, decimal money, uniqueness, user isolation, authentication/profile validation, token purpose, stats/filters/pagination, review audits, model outages and batch simulation. Razorpay requests are mocked: tests check signatures, amount/order/currency mismatches, disabled payments, duplicate notifications and retryable unresolved payments. Payment-scoring tests also verify the provider-field allowlist, private storage, merchant scope, durable capture before inference, safe rescoring, preserved review decisions and model-unavailable states. No actual payment is made by these tests.

Ensemble API tests verify forwarding, component order and identities, finite probability bounds, each threshold flag, flag agreement and the arithmetic mean. Malformed or missing components must return an availability error. Single-model response keys remain unchanged, and ensemble details must not be persisted as transaction fields.

From ml-service/:

```powershell
python -m pip install --upgrade pip==26.2
python -m pip install -r requirements.txt pytest==9.1.1 httpx==0.28.1
python -m pytest tests -q
python -m pip check
```

The model suite loads the saved model, checks readiness/authentication and predictions, and covers preprocessing, split/resampling boundaries, threshold selection, explanations and replay generation. It does not retrain the full dataset on every run. The separate payment-model suite tests chronological splits and label-availability boundaries, calibration, input validation, artifact provenance/runtime checks, merchant isolation and disabled/untrained/expired behaviour. Synthetic test fixtures exercise those code paths only; their model files and metrics are not deployed or reported as real-payment performance.

Historical ensemble tests also compare both component scores with their fixed average and validate the archived metadata and artifact hashes. Either component failing must prevent a combined result, with no single-model fallback. These checks reuse the saved models and must not rewrite artifacts, metrics or training records.

## Browser checks with real services

Use VITE_USE_MOCK=false and the actual local API origin. Start PostgreSQL, the API and model service. Keep PAYMENTS_ENABLED=false for this checklist unless specifically testing Razorpay test credentials.

1. Confirm both /health endpoints succeed. Register a fresh user, save the recovery codes privately, and confirm the dashboard starts empty.
2. Simulate ten rows and a fraud burst. Check real model scores, chart totals and saved rows after reload.
3. Filter flagged rows, page through results, view explanations, and mark rows legitimate/fraud. The alert count and flagged results must reflect decisions.
4. Change the profile name; changing email must also require the current password. Refresh, log out, and sign in with the new email.
5. Check a second user's account cannot see or change the first user's private records.
6. Upload a compatible CSV and an invalid CSV. Try XGBoost, Random Forest and combined analysis. Check both component thresholds, agreement and the combined average; reasons must explain decisions without claiming confirmed fraud.
7. Change English/Hindi, brightness, theme, font size and font family. Refresh to check persistence.
8. Check 1440/390/320-pixel widths and direct refreshes of /flagged, /profile, /settings and /receipt.
9. Verify disabled checkout is clearly explained. Do not report a fake payment success.
10. Stop/restart the API and confirm PostgreSQL records remain. An unavailable model should result in manual review rather than fabricated scores.

### Screenshot-review acceptance checks

- Read a clear PNG/JPEG/WebP receipt in English and Hindi, then correct extracted text before checking details. Reject empty, oversized, invalid or excessively large-dimension images with a useful message.
- Test blurry text, multiple amounts, conflicting statuses, future dates and sample/test wording. Findings must explain uncertainty; a clean-looking receipt must still say **Needs verification**.
- Confirm displayed status is labelled as receipt text. No screenshot may receive a fraud probability, a guaranteed authenticity verdict or fabricated V1–V28 model inputs.
- Cancel reading, clear the form, select another image and navigate away during OCR. Stale results must not overwrite the new screen, and worker/image resources must be released.
- Inspect network activity: OCR runtime/language downloads are expected, but image bytes and extracted text must not be sent to the API or a third-party OCR service. Reloading must not restore a saved receipt or add a database transaction.
- Check the results, editable text, progress and verification checklist on phone widths and in both interface languages. These are acceptance steps, not a claim of completed production verification.

Use a dedicated test account for the security checks below. Do not print its password, tokens or recovery codes:

- Change the password; the old password and old sessions must stop working.
- Generate replacement recovery codes; every code from the previous set must fail.
- Recover with one code and set a new password. Reusing that code must fail, including when requests arrive concurrently.
- Sign out, then verify the old token is rejected by the API. Sign out all sessions and verify a second login session is also rejected.
- Invalid account/code combinations must not identify which value was wrong. Check that repeated attempts are limited.
- Confirm no password, session token or recovery code appears in server logs or permanent browser storage beyond the intended login token.

Razorpay test checkout still needs provider credentials and a reachable configured webhook to verify the complete provider round trip. Unit tests, a disabled button, and mock checkout do not prove that external connection. Webhook configuration remains the integration owner's task; see [PAYMENT_HANDOFF.md](PAYMENT_HANDOFF.md).

### Payment-model acceptance checks

The API extracts amount in paise, INR currency, method and provider creation time only after capture/order/amount/currency validation. It associates these inputs with the authenticated merchant, stores them privately, and sends them only to the separate payment scorer. It must not accept user-supplied replacement features, persist raw provider payloads, expose private feature fields in transaction JSON, or send payment rows to the historical V1–V28 model.

Without a real labelled dataset and an activated compatible artifact, `/api/payment-model-info` must report a non-ready state with no invented metrics. A captured payment stays `UNSCORED / pending_review` with `fraudProbability: null` and a specific reason such as `payment_model_untrained`. Missing provider inputs use `unsupported_payment_features`. Verify that an inference outage does not lose the captured payment record.

After a separately reviewed payment model is activated, verify its merchant/method/amount/expiry boundaries, a finite valid score and stored model version. Verify that retrying scoring uses only stored verified inputs, is limited to the transaction owner, preserves an existing human review and does not rescore a completed score. Old payment rows without verified inputs remain unavailable for rescoring. Historical explanation results must never be attached to a captured payment.

The [payment model guide](../ml-service/README.md#collect-and-label-data-privately) describes genuine-data requirements, independent labels, training/evaluation gates and explicit activation. Neither test-mode charges nor a model prediction is a confirmed fraud label. Passing unit tests does not train or validate a model on real merchant traffic.

## Optional mock regression

With the real API and `MOCK_CHECKOUT_ENABLED=true`, verify that a signed-in user can complete one labelled mock checkout without provider credentials. Retry the same completion and confirm only one transaction exists. Decline/cancel must create no transaction; changing a terminal outcome must fail. Check that expired, tampered and another user's sessions are rejected, and that the checkout token cannot sign into the account API. Confirm the saved row is `source: "mock"`, `paymentMode: "mock"`, `UNSCORED`, with null probability and no provider IDs. No real payment or ML service should be called for a mock completion. Manual review should still work. Turn the flag off and confirm new mock attempts fail.

VITE_USE_MOCK=true provides the separate frontend demonstration. Verify its banner and no-payment notice. Mock transactions reset on reload, while demo profile/preferences stay in browser storage. Switching back to real mode requires a fresh real sign-in.

## Published-service checks

The frontend, PostgreSQL API and model service were deployed on 25 November 2026 with mock mode disabled. The hosted verification included real account registration/login, five XGBoost-scored historical transactions, explanations, review persistence, per-account isolation and disabled checkout. This is a record of that release, not an assertion that every later commit has been tested.

Run the current public check after a deployment:

```powershell
python scripts/verify_deployment.py --max-wait 120
```

It checks frontend routes and the main JavaScript asset, API/database health, allowed and rejected browser origins, anonymous account access, model readiness and the model's authentication boundary. Requests are read-only and retries are limited. It does not create users, move money, verify email delivery, test backups, or replace authenticated workflow testing. A nonzero exit status means at least one check failed. The GitHub **Check published website** workflow runs this same command daily at 07:17 UTC (12:47 India time) and on manual request. A passing historical-model health check does not establish payment-model readiness. Notification delivery depends on the owner's GitHub settings and has not been established merely by adding the schedule.

The operations suite also tests encrypted backup streaming, both child-process exit codes, time limits, rejection of repository output paths, preservation of existing archives and decoding without a database connection. A successful archive decode is not a database restore. Follow [FREE_OPERATIONS.md](FREE_OPERATIONS.md) for configuration and record actual backup/isolated restore runs separately; unit tests do not claim that production data was backed up.

## Historical local verification record — 25 November 2026

The deployment preparation was checked with PostgreSQL 17.12, Python 3.12 and the committed XGBoost artifact. The API/repository suite passed 43 tests against real PostgreSQL and SQLite, with no PostgreSQL skips. The ML suite passed 34 tests. The frontend suite passed 32 tests and 16 real-service browser scenarios passed 54 assertions, including phone layouts. The local database backup/restore and forward-migration restart checks preserved the test records. GitHub CI passed for commit `8bcaa66057a363f9a09f14803770f47674aaff14`; the frontend, API and ML services were then deployed successfully. These historical counts predate the recovery-code and session-security update.

A dependency advisory review on 25 November 2026 identified and patched follow-redirects 1.16.1 to 1.16.2 in the npm lockfile. Python runtime/model packages had no advisories in the queried PyPI records; build bootstrap pins pip 26.2 to avoid advisories in the old installer. This is a package advisory check, not a guarantee against unknown vulnerabilities or an operating-system audit.

A fresh installation from the patched npm lockfile also passed all 32 client tests, lint with zero warnings, and the production build. The production bundle passed three additional browser scenarios with 11 assertions, including API registration, live polling, profile persistence and disabled checkout. No payment-provider request occurred.
