# Payment integration handoff

The website supports real accounts, PostgreSQL, historical model scoring, analysis and saved reviews. Its separate mock checkout demonstrates payment outcomes without Razorpay or money. The separate real-payment scoring pipeline is implemented, but no labelled live-payment dataset or trained payment artifact has been supplied. Real payment activation and the remaining Razorpay webhook setup belong to the payment integration owner. Keep real payments disabled until the provider connection is configured and tested.

## Provider-free mock checkout

For a presentation, set `MOCK_CHECKOUT_ENABLED=true` on the API while keeping `PAYMENTS_ENABLED=false`, `ALLOW_LIVE_PAYMENTS=false` and frontend `VITE_USE_MOCK=false`. The API still uses PostgreSQL. `/api/payments/status` reports `provider: "mock"`, `mode: "mock"` and `enabled: true`.

The mock page offers simulated success, decline and cancellation. Success saves one `source: "mock"` transaction with `paymentMode: "mock"`, a null fraud probability and `scoringReason: "mock_payment"`. Failed/cancelled orders save no transaction. Completed attempts are idempotent, belong to the signed-in account, and cannot be changed to a different outcome. No provider SDK, external payment request, real credentials or card details are used.

Mock payments have no compatible scoring features and remain available for manual review. Use historical simulation or batch analysis separately when showing the trained XGBoost and Random Forest models. Never relabel mock transactions as genuine payment training data.

Set `MOCK_CHECKOUT_ENABLED=false` before enabling Razorpay. The mock flag takes precedence for new checkout sessions, so existing provider keys cannot accidentally change a classroom mock into a charge.

## What is implemented

- The Python API creates orders and verifies checkout signatures.
- The API accepts signed `payment.captured` notifications and prevents duplicate payment records.
- The dashboard shows the mock checkout while its flag is enabled, and shows real checkout as unavailable while both modes are disabled.
- Captured payments are saved before inference, so a model outage does not lose the payment record.
- Only verified amount in paise, INR currency, payment method and provider creation time are stored as private scoring inputs, scoped to the account that owns the checkout. Raw provider payloads and card/contact/bank information are not model inputs.
- The separate scorer can use a reviewed, activated merchant-specific payment model. Until that model is available, captured payments stay unscored for manual review; no historical sample score or synthetic model result is substituted.
- The dashboard shows payment-model readiness separately from the historical model. An owner can retry an unscored payment using its saved verified inputs; existing review decisions are preserved.

## Start with test mode

Configure these values in **Render → credit-card-fraud-api → Environment**. Never add secrets to the frontend, screenshots, Git or documentation.

| API setting | Value |
| --- | --- |
| `RAZORPAY_KEY_ID` | The provider's actual test key ID, starting with `rzp_test_` |
| `RAZORPAY_KEY_SECRET` | The matching private API key secret |
| `RAZORPAY_WEBHOOK_SECRET` | A separately generated secret, identical in Render and the provider's webhook settings |
| `PAYMENTS_ENABLED` | `true` only when test settings are complete |
| `ALLOW_LIVE_PAYMENTS` | `false` throughout test-mode verification |

In the Razorpay **Test Mode** webhook settings, use:

```text
https://credit-card-fraud-api-lacc.onrender.com/api/webhooks/razorpay
```

Select the `payment.captured` event. The endpoint must be publicly reachable. For another installation, replace only the API origin with its actual public address.

After the API redeploys, the authenticated `GET /api/payments/status` response must report `enabled: true` and `mode: "test"`. The current request and response shapes are in [API_CONTRACT.md](API_CONTRACT.md). Follow the provider's [API-key instructions](https://razorpay.com/docs/payments/dashboard/account-settings/api-keys) and [webhook instructions](https://razorpay.com/docs/webhooks/setup-edit-payments).

## Acceptance checks

1. Complete a provider test checkout and confirm exactly one stored transaction with the correct amount, currency, provider payment ID and `paymentMode: "test"`.
2. Replay the signed notification and confirm no duplicate transaction appears.
3. Try a cancelled or failed checkout and confirm it does not show a successful captured payment.
4. Confirm the other user's account cannot access the order, payment or resulting transaction.
5. Confirm invalid signatures and mismatched amounts/orders are rejected.
6. With no activated payment model, confirm captured payments show `UNSCORED`, a null probability and a reason such as `payment_model_untrained`. Missing/malformed provider fields use `unsupported_payment_features`. Manual review must save normally.
7. Confirm the private scoring inputs are absent from transaction API responses, cannot be replaced by checkout form values and are never sent to the historical PCA scorer.
8. Check that retrying scoring cannot access another account's payment and does not erase a person's review. If no model is ready, the retry must keep the payment pending rather than report a fabricated score.

Existing automated tests use mocked provider responses. They cannot prove that real account keys, the provider dashboard and webhook delivery have been connected correctly.

## Payment AI activation is separate from payment capture

The supported provider fields are different from the historical dataset's anonymous V1–V28 columns. The historical model's metrics do not describe this payment model. Keep `PAYMENT_MODEL_ENABLED=false` on the ML service until real, independently labelled payments are available and a candidate passes evaluation and review.

The [payment model guide](../ml-service/README.md#collect-and-label-data-privately) specifies the private CSV schema and training command. It requires genuine live-mode records from one merchant, mature confirmed outcomes, chronological training/calibration/validation/test periods and fixed evaluation gates. Test payments, generated samples and model predictions must not be used as confirmed real-payment labels. Private training data and candidate bundles stay out of Git.

After review, install the trusted candidate bundle in the ML service's private model directory, set `PAYMENT_MODEL_DIR` and enable `PAYMENT_MODEL_ENABLED`, then redeploy. The API's authenticated `/api/payment-model-info` must report `ready: true` for the intended account. Verify supported methods/amounts, merchant isolation, expiry, version and held-out metrics. Missing, mismatched, expired or invalid artifacts must leave payments pending for manual review. Activation is not automatic after training or a review click.

A score helps prioritise review after capture. It does not prove fraud, prevent the charge, refund it or reverse it. Payment-model records do not receive historical V1–V28 explanations.

## If real money is required later

Complete provider account and website verification, use the actual live key pair and live webhook settings, and review reconciliation, refunds, support and service availability. Only then intentionally enable `ALLOW_LIVE_PAYMENTS=true` together with `PAYMENTS_ENABLED=true`. Do not switch these flags for a classroom presentation.

No approved live account or completed provider round trip is implied by this code. Keep the test/live credentials, data and webhook configurations separate. Real-money activation still depends on provider approval and a successful end-to-end check with the actual account.

Free services can sleep. Provider notifications have delivery deadlines and retry limits, so reliable payment operation needs an appropriate hosting arrangement and observed end-to-end tests. Daily readiness checks and encrypted-backup tooling are documented in [FREE_OPERATIONS.md](FREE_OPERATIONS.md); they do not provide always-on capacity or prove notification delivery. No paid hosting or payment activation is performed merely by committing these files.
