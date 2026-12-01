# API Contract

This document defines the request and response shapes used by the Fraud Detection Payment Dashboard. JSON values shown below are illustrative; field names and types define the contract.

## Base URL and conventions

- Configure the API base URL with `VITE_API_URL`.
- Local base URL: `http://localhost:5000`.
- Every endpoint path below starts with `/api`.
- Requests and responses use JSON.
- Protected endpoints require `Authorization: Bearer <token>`. The token is returned by registration or login.
- Errors use this shape: `{ "error": { "message": "...", "code": "..." } }`.
- `401` means unauthenticated, `422` means invalid input, and `429` means rate limited.
- The Python API rate-limits general API traffic to 1,200 requests per 15 minutes per client address; login/registration and simulation each allow 10 requests per 15 minutes.
- Account recovery allows 5 requests per 15 minutes per client address. Password changes, recovery-code generation and profile updates share a separate limit of 10 requests per 15 minutes. A limit response is `429` with `Retry-After` seconds. These process-local limits supplement high-entropy recovery codes; they are not a distributed abuse-prevention service.
- Responses use `id`, not `_id`, and never include the 30 model input features.

## Transaction

| Field | Type / values |
| --- | --- |
| `id` | string |
| `createdAt` | ISO date-time string |
| `displayAmount` | number in major currency units, such as `49.99` |
| `currency` | lowercase currency code, such as `inr` or `usd` |
| `source` | `razorpay`, `simulated`, `mock` for simulated checkout, or `stripe` for historical records |
| `fraudProbability` | number from `0` to `1`, or `null` when unscored |
| `riskLabel` | `LOW`, `MEDIUM`, `HIGH`, or `UNSCORED` |
| `isFlagged` | boolean |
| `scoringStatus` | `scored` or `pending_review` |
| `scoringReason` | `null`, `model_unavailable`, `unsupported_payment_features`, `mock_payment`, or a payment-model reason listed below |
| `paymentMode` | `null`, `test`, `live`, or `mock`; test and mock payments are explicitly labelled |
| `modelVersion` | string, such as `xgb-v1` |
| `reviewDecision` | `null`, `confirmed_fraud`, or `legit` |
| `stripePaymentIntentId` | string or `null` |
| `razorpayPaymentId` | string or `null` |

## Endpoints

### Deployment health

`GET /health` is public. It returns `200 {"status":"ok","database":true}` after a successful PostgreSQL check, or `503 {"status":"unavailable","database":false}`. ML readiness is checked separately on the ML service.

### Authentication

Access JWTs expire after seven days and identify a persisted server session. Every protected request checks that the session and account version are current. Logout revokes the current session; password change, account recovery and logout-all revoke all earlier sessions. Tokens from before the account-security migration are rejected: existing users sign in again with their unchanged password. Session IDs, account versions, password hashes and recovery-code hashes are never included in the public User object.

This release uses saved recovery codes instead of email delivery. An email address is a sign-in identifier and is **not represented as verified**. No reset or verification email is sent.

#### `POST /api/auth/register` - public

Request:

```json
{
  "name": "Avery Merchant",
  "email": "avery@example.com",
  "password": "at-least-8-characters"
}
```

`password` must have at least 8 characters and at most 72 UTF-8 bytes. Whitespace is preserved; oversized passwords are rejected rather than truncated. Response status is `201`.

```json
{
  "token": "<jwt>",
  "user": {
    "id": "user-id",
    "name": "Avery Merchant",
    "email": "avery@example.com",
    "role": "<role>"
  },
  "recoveryCodes": ["<eight distinct single-use recovery codes>"]
}
```

`recoveryCodes` contains exactly eight codes, each with 128 random bits (32 hexadecimal characters displayed in eight groups of four). This plaintext list is returned once at registration. The client asks the user to save it privately; it must not place codes in URLs, analytics, logs or persistent browser storage. Only hashes are saved in PostgreSQL. Login and `GET /api/auth/me` never return these codes.

#### `POST /api/auth/login` - public

Request:

```json
{
  "email": "avery@example.com",
  "password": "password"
}
```

Response:

```json
{
  "token": "<jwt>",
  "user": {
    "id": "user-id",
    "name": "Avery Merchant",
    "email": "avery@example.com",
    "role": "<role>"
  }
}
```

#### `GET /api/auth/me` - token required

Response:

```json
{
  "user": {
    "id": "user-id",
    "name": "Avery Merchant",
    "email": "avery@example.com",
    "role": "<role>"
  }
}
```

#### `PATCH /api/auth/me` - token required

Updates only the signed-in user's name and email. Both fields are required; names are trimmed and must be 1–120 characters. Email addresses must be valid, at most 254 characters, and are stored in lowercase. `currentPassword` is optional when the email is unchanged, and required when changing it. Unknown fields (including `id`, `role`, and `password`) are rejected with `422`.

Request:

```json
{
  "name": "Avery Merchant",
  "email": "avery.new@example.com",
  "currentPassword": "<current password>"
}
```

Response status is `200`, with the same `{ "user": { "id", "name", "email", "role" } }` shape as `GET /api/auth/me`. The user ID and role do not change. The existing JWT remains valid because its subject is the user ID; subsequent login uses the new email and the existing password.

An email already owned by another account returns `409` with `{ "error": { "message": "An account with this email already exists.", "code": "EMAIL_EXISTS" } }`. Missing or invalid authentication returns `401`. Updates are scoped to the authenticated user and never accept a target user ID from the request.

An email change without `currentPassword` returns `403 CURRENT_PASSWORD_REQUIRED`; a wrong password returns `403 CURRENT_PASSWORD_INVALID`. Neither response signs the user out or changes the profile. A name-only change does not require reauthentication.

If the stored email or account security state changes while a profile request is being processed, the write is rejected with `409 PROFILE_CHANGED`. Refresh the profile before retrying. A stale name-only submission cannot silently restore an earlier email address.

In mock mode, demo profiles (never passwords) are saved in browser local storage, separately from real accounts. Stable mock user IDs keep profile edits available across refreshes. Restricted browser storage falls back to the current in-memory session. Mock registration/login remains a demonstration and accepts a password with 8 or more characters.

#### `GET /api/auth/security` - token required

Returns `200 {"recoveryCodesRemaining":8}`. This is a count of the signed-in user's unused codes; codes themselves cannot be retrieved.

#### `POST /api/auth/recovery-codes` - token and current password required

Request: `{"currentPassword":"<current password>"}`.

Returns `200 {"recoveryCodes":["<eight new single-use codes>"]}`. Regeneration atomically invalidates every old code, including any unused ones. The new plaintext codes are returned once. Incorrect current password returns `403 CURRENT_PASSWORD_INVALID`. Existing accounts can use this endpoint to set up recovery.

#### `POST /api/auth/recover` - public

Request:

```json
{
  "email": "avery@example.com",
  "recoveryCode": "<one saved recovery code>",
  "newPassword": "<new password>"
}
```

Returns `200 {"message":"Password reset. Sign in with your new password."}`. No JWT is returned. The client then offers sign-in with the new password. Recovery atomically consumes the code, changes the password and revokes all sessions; concurrent reuse has only one successful caller. The other seven codes remain usable. Codes are case-insensitive and may be entered with or without grouping hyphens/spaces.

Unknown email, incorrect code, another user's code and already-used code all return the same `400` error with code `INVALID_RECOVERY_CODE`. No account existence information is returned. Invalid input returns `422`; exceeding the recovery rate limit returns `429`.

#### `POST /api/auth/change-password` - token and current password required

Request: `{"currentPassword":"<current password>","newPassword":"<new password>"}`.

Returns `200 {"token":"<replacement JWT>","user":{"id":"...","name":"...","email":"...","role":"merchant"}}` with the same User shape as login. All earlier sessions are revoked, including the caller's earlier token; the client stores the replacement token. Unused recovery codes stay valid. Incorrect current password returns `403 CURRENT_PASSWORD_INVALID` without changing anything.

For both password-setting endpoints, `newPassword` requires 8 or more characters and at most 72 UTF-8 bytes. Whitespace is preserved. `currentPassword` has the same 72-byte limit and is never trimmed. Passwords, recovery codes and tokens must never be logged or put in query strings.

#### `POST /api/auth/logout` - token required

No request body. Returns `204` with no response body after revoking the current persisted session. Other sessions remain valid. The client clears its token only after success (or a `401` confirming the session is already invalid), so a network error can be retried.

#### `POST /api/auth/logout-all` - token required

No request body. Returns `204` with no response body after invalidating every session for this account, including the caller's. A new login is allowed. Neither logout operation removes accounts, transactions or review decisions.

### Transactions

#### `POST /api/predictions/batch` - token required

The optional request field `model` is `xgboost` (default), `random_forest`, or `ensemble`. All selections use the documented historical PCA features; none is the separate Razorpay payment model. Unknown model names return `422`. Selecting a model changes only this batch request and its returned model versions, not the simulator or other users' settings.

Scores 1–100 transactions without saving them. Each item must contain exactly `Time`, `V1` through `V28`, and `Amount`, matching the ML model input; all values must be finite and `Amount` must be non-negative. The optional dataset label `Class` must not be sent.

Request:

```json
{
  "transactions": [
    { "Time": 0, "V1": 0, "V2": 0, "V3": 0, "V4": 0, "V5": 0, "V6": 0, "V7": 0, "V8": 0, "V9": 0, "V10": 0, "V11": 0, "V12": 0, "V13": 0, "V14": 0, "V15": 0, "V16": 0, "V17": 0, "V18": 0, "V19": 0, "V20": 0, "V21": 0, "V22": 0, "V23": 0, "V24": 0, "V25": 0, "V26": 0, "V27": 0, "V28": 0, "Amount": 49.99 }
  ]
}
```

Response:

```json
{
  "count": 1,
  "items": [
    {
      "index": 0,
      "fraudProbability": 0.12,
      "riskLabel": "HIGH",
      "isFlagged": true,
      "threshold": 0.0795,
      "modelVersion": "xgboost-v1"
    }
  ]
}
```

`index` is zero-based in the submitted list. The result contains no input features, and predictions are not persisted.

When `model` is `ensemble`, both trained historical models score each row. The combined probability is their fixed 50:50 arithmetic mean, evaluated against the ensemble's own validation-selected threshold. This optional comparison does not promise an improvement over XGBoost. Each result item additionally contains `modelBreakdown` and `modelsAgree`; these fields are omitted for the two single-model selections.

Example ensemble result item (illustrative probabilities):

```json
{
  "index": 0,
  "fraudProbability": 0.15,
  "riskLabel": "MEDIUM",
  "isFlagged": false,
  "threshold": 0.23956320851322158,
  "modelVersion": "xgboost-random-forest-ensemble-v1",
  "modelBreakdown": [
    {
      "model": "xgboost",
      "modelVersion": "xgboost-v1",
      "fraudProbability": 0.2,
      "threshold": 0.07952085882425308,
      "isFlagged": true
    },
    {
      "model": "random_forest",
      "modelVersion": "random-forest-v1",
      "fraudProbability": 0.1,
      "threshold": 0.29292822656415335,
      "isFlagged": false
    }
  ],
  "modelsAgree": false
}
```

`modelBreakdown` always contains exactly two items in the order `xgboost`, then `random_forest`. Each model uses its own threshold for `isFlagged`. `modelsAgree` means those two flags agree; it does not mean either prediction is proven correct. The API checks finite probabilities/thresholds between 0 and 1, component identity/order, flags, agreement and the arithmetic mean. A missing, unavailable or inconsistent component produces `503 ML_UNAVAILABLE` for the batch, with no silent single-model fallback. Component results are never added to the persisted `Transaction` object.

Screenshot text extraction is a client-only OCR feature: it adds no image-upload API, database record or screenshot-scoring endpoint. Screenshot text does not contain the model's required anonymous PCA features, so a screenshot alone receives no fraud probability. Only a complete, compatible historical feature row may be submitted for model scoring; the app must not invent `V1`–`V28` values from image text.

#### `GET /api/transactions` - token required

Query parameters:

- `page` (default `1`)
- `limit` (default `20`)
- `riskLabel`
- `flagged` (`true` to show flagged transactions)
- `from` and `to` (ISO dates)

Results are newest first.

```json
{
  "items": [
    {
      "id": "transaction-id",
      "createdAt": "2026-10-25T12:30:00.000Z",
      "displayAmount": 49.99,
      "currency": "usd",
      "source": "razorpay",
      "fraudProbability": 0.12,
      "riskLabel": "LOW",
      "isFlagged": false,
      "scoringStatus": "scored",
      "modelVersion": "xgb-v1",
      "reviewDecision": null,
      "stripePaymentIntentId": null,
      "razorpayPaymentId": "pay_example"
    }
  ],
  "page": 1,
  "limit": 20,
  "total": 1
}
```

#### `GET /api/transactions/stats` - token required

```json
{
  "total": 100,
  "flagged": 8,
  "fraudRate": 0.08,
  "avgProbability": 0.12,
  "byRisk": {
    "LOW": 80,
    "MEDIUM": 12,
    "HIGH": 8,
    "UNSCORED": 0
  },
  "series24h": [
    { "t": "2026-10-25T12:00:00.000Z", "total": 4, "flagged": 1 }
  ],
  "series30d": [
    { "t": "2026-10-25T00:00:00.000Z", "total": 12, "flagged": 2 }
  ]
}
```

`fraudRate` and `avgProbability` are numbers from `0` to `1`. Despite its legacy name, `fraudRate` is the flagged share, not confirmed fraud incidence. Unscored rows are excluded from the average and histogram. `series24h` is hourly and `series30d` is daily; `t` is an ISO date-time string.

#### `GET /api/transactions/score-histogram` - token required

Returns 10 score bins spanning `0.0` to `1.0`.

```json
{
  "bins": [
    { "from": 0.0, "to": 0.1, "count": 12 }
  ]
}
```

#### `POST /api/transactions/simulate` - token required

Request `count` is from `1` to `50`; `mode` is `random` or `fraud`.

```json
{
  "count": 1,
  "mode": "random"
}
```

Response:

```json
{
  "created": 1,
  "items": [
    {
      "id": "transaction-id",
      "createdAt": "2026-10-25T12:30:00.000Z",
      "displayAmount": 49.99,
      "currency": "usd",
      "source": "simulated",
      "fraudProbability": 0.12,
      "riskLabel": "LOW",
      "isFlagged": false,
      "scoringStatus": "scored",
      "modelVersion": "xgb-v1",
      "reviewDecision": null,
      "stripePaymentIntentId": null,
      "razorpayPaymentId": null
    }
  ]
}
```

#### `PATCH /api/transactions/:id/review` - token required

Request `decision` is `confirmed_fraud` or `legit`.

```json
{
  "decision": "confirmed_fraud"
}
```

Response is the updated `Transaction` object. `legit` sets `isFlagged=false`; `confirmed_fraud` sets it to true. Model probability/risk are preserved. The database stores the reviewer and review time; review decisions do not refund or block payments.

#### `GET /api/transactions/:id/explanation` - token required

Returns the top five feature impacts for a scored transaction owned by the authenticated merchant. The response does not expose the transaction's full model input. XGBoost uses TreeSHAP; logistic regression uses exact coefficient contributions. `impact` is in log-odds: positive increases the model's fraud score and negative lowers it. A transaction without a completed model score returns `409`.

```json
{
  "transactionId": "transaction-id",
  "fraudProbability": 0.91,
  "threshold": 0.0795,
  "modelVersion": "xgboost-v1",
  "method": "tree_shap",
  "baselineLogOdds": -4.2,
  "topFactors": [
    {
      "feature": "V14",
      "value": -2.5,
      "impact": 3.1,
      "direction": "increases_risk"
    }
  ]
}
```

Each `topFactors` item has `feature` (string), `value` (number), `impact` (number), and `direction` (`increases_risk` or `decreases_risk`). These are model explanations, not proof that a transaction is fraudulent.

Payment-model inputs and the historical PCA inputs are separate. Razorpay transactions do not use the historical explanation service and return `409 NOT_SCORED` from this endpoint even when the payment model produced a score. Do not label a historical explanation as an explanation of a captured payment.

#### `POST /api/transactions/:id/rescore` - token required

No request body. Retry scoring a Razorpay transaction owned by the authenticated account, using only its stored, verified provider inputs. No caller-supplied model features or merchant ID is accepted. The response is the `Transaction` object directly. A previously scored payment returns unchanged without another model request. Review decisions and their reviewer/time are preserved; a person's review continues to determine `isFlagged`.

Missing/foreign transactions return `404 NOT_FOUND`; non-Razorpay rows return `409 PAYMENT_SCORING_UNSUPPORTED`; older payments without verified inputs return `409 PAYMENT_FEATURES_UNAVAILABLE`. An untrained or unavailable model returns `200` with the transaction still `pending_review`, `fraudProbability: null`, and the current `scoringReason`. A successful HTTP response does not mean scoring succeeded. This endpoint allows 10 requests per 15 minutes per client address.

Payment reasons are `payment_model_untrained`, `payment_model_disabled`, `payment_model_invalid`, `payment_model_scope_mismatch`, `payment_model_expired`, `payment_model_unsupported_features`, and `payment_model_unavailable`. Missing or malformed provider fields use `unsupported_payment_features`. None of these states invents a score or substitutes a historical sample.

#### `GET /api/payment-model-info` - token required

Returns the readiness of the separate, merchant-scoped payment model. The server supplies the signed-in user's immutable ID to the ML service; query parameters cannot select another merchant. This endpoint returns a status object even when the model is untrained or unreachable:

```json
{
  "status": "untrained",
  "ready": false,
  "reason": "payment_model_untrained",
  "feature_schema": "razorpay-payment-v1",
  "model_version": null,
  "threshold": null,
  "trained_at": null,
  "metrics": null,
  "supported_currency": "INR",
  "supported_methods": []
}
```

`status` is `ready`, `untrained`, `disabled`, `invalid`, `scope_mismatch`, `expired`, `unsupported_features`, or `unavailable`; `ready` is true only for `ready`. For a ready artifact, version/time are strings, threshold is a number between 0 and 1, metrics contains its held-out evaluation, methods is an array of supported method names, and reason is null. Non-ready responses hide model/evaluation metadata. Historical model availability and `/api/model-info` do not imply this separate model is trained.

No payment-model artifact ships with fabricated training data. Activation requires labelled genuine live-payment data, validation and a compatible artifact for this merchant. A saved person-review label alone does not automatically retrain or activate the model.

### Payments

#### `GET /api/payments/status` - token required

```json
{"provider":"razorpay","mode":"disabled","enabled":false,"reason":"Payments are not enabled. Account activation and payment keys are required."}
```

`provider` is `razorpay` or `mock`. `mode` is `disabled`, `test`, `live`, or `mock`; `enabled` is boolean; `reason` is a user-readable string when disabled, otherwise null. No secrets are returned. Server code defaults are `PAYMENTS_ENABLED=false`, `ALLOW_LIVE_PAYMENTS=false`, and `MOCK_CHECKOUT_ENABLED=false`. Test mode needs configured Razorpay test credentials plus payments enabled. Live mode additionally needs live credentials and `ALLOW_LIVE_PAYMENTS=true`; account approval remains external.

Explicitly setting `MOCK_CHECKOUT_ENABLED=true` selects the mock gateway ahead of Razorpay, without enabling real payments or requiring provider keys:

```json
{"provider":"mock","mode":"mock","enabled":true,"reason":null}
```

This is independent of frontend `VITE_USE_MOCK`. With frontend mock mode off, accounts, mock checkout outcomes and successful simulated transactions are persisted through the real API/PostgreSQL. With frontend mock mode on, the adapter uses the same mock-gateway contract in memory. A failed/unavailable Razorpay request never silently becomes a successful mock payment.

#### `POST /api/payments/checkout-session` - token required

Request `amount` is from `1` to `999999.99`, with at most two decimal places; `currency` is `inr`, and `mode` must be `normal`. `fraud-demo` is rejected: use the simulation endpoint for historical fraud examples. Checkout uses the provider reported by `/api/payments/status`. It returns `503 PAYMENTS_UNAVAILABLE` when disabled or unconfigured. Razorpay test credentials are supported; live credentials additionally require deliberate activation.

```json
{
  "amount": 1,
  "currency": "inr",
  "mode": "normal"
}
```

Response (the browser navigates to `url`):

```json
{
  "url": "https://dashboard.example.com/checkout?order_id=...&key_id=...&amount=100&currency=INR&session_token=...&mode=test"
}
```

The API creates a Razorpay Order server-side and stores its merchant, amount, currency, and payment mode. `key_id` is the public Razorpay key ID; `session_token` is a short-lived signed checkout token. The client moves the checkout token into tab session storage and removes it from the URL before rendering. Access JWTs and checkout JWTs have separate audiences/purposes; a checkout token cannot sign into the API. Keep the Razorpay secret only on the API server. The API accepts only captured payments after verifying both the Razorpay checkout signature and payment status.

Provider payments do not supply the anonymized PCA model inputs. The captured amount and IDs are saved before a short attempt at the separate payment model. Verified `amount`, `currency`, `method` and `created_at` are stored privately in the versioned `razorpay-payment-v1` feature envelope, scoped to the account owning the stored order. No raw card data, contact information, notes or client-submitted features is forwarded. Without a ready compatible merchant model, the record has `fraudProbability=null`, `riskLabel="UNSCORED"`, `scoringStatus="pending_review"` and the relevant reason above. No replay row, ground-truth label, or model score is invented for a payment. `paymentMode` is taken from the stored order, not user input. Simulation remains separate and labelled.

For the mock gateway the response is still `{ "url": "..." }`, with no Razorpay key:

```json
{"url":"https://dashboard.example.com/checkout?provider=mock&mode=mock&order_id=mock_order_0123456789abcdef0123456789abcdef&amount=100&currency=INR&session_token=..."}
```

Mock orders are stored separately from Razorpay orders and expire after **20 minutes**. Their signed token has type `mock_checkout`, audience `fraud-mock-checkout`, issuer `fraud-api`, and binds the account, order, amount and currency. The frontend moves the token into tab session storage and removes it from the URL before rendering. A mock checkout token cannot authenticate an account or verify a Razorpay payment. No Razorpay script, provider request, card number, UPI ID, bank details, or money transfer is involved.

#### `POST /api/payments/mock/complete` - account token and mock checkout session required

```json
{"sessionToken":"<short-lived-mock-checkout-token>","outcome":"success"}
```

`outcome` is `success`, `declined`, or `cancelled`. Other fields are rejected. The signed-in account must own the stored order; the amount/currency are read from that order, never supplied at completion. All terminal outcomes return HTTP `200`:

```json
{
  "status": "completed",
  "transaction": {
    "id": "opaque-id",
    "createdAt": "2026-12-01T00:00:00.000Z",
    "displayAmount": 1,
    "currency": "inr",
    "source": "mock",
    "fraudProbability": null,
    "riskLabel": "UNSCORED",
    "isFlagged": true,
    "scoringStatus": "pending_review",
    "scoringReason": "mock_payment",
    "paymentMode": "mock",
    "modelVersion": "",
    "reviewDecision": null,
    "stripePaymentIntentId": null,
    "razorpayPaymentId": null
  }
}
```

Decline/cancellation return `{ "status": "declined", "transaction": null }` or `{ "status": "cancelled", "transaction": null }`; neither adds a transaction. A success creates exactly one simulated transaction (`source="mock"`, `paymentMode="mock"`), with no real provider IDs or fabricated model inputs/probability. It appears in the dashboard and manual-review queue and can be marked legitimate/fraudulent for practice. This never confirms a real payment or trains/activates a real-payment model.

Completion locks the order and commits its terminal state and transaction together. Repeating the **same** outcome before expiry returns the same stored transaction (including any subsequent human review), without creating another; a **different** terminal outcome returns `409 CHECKOUT_ALREADY_FINALIZED`. Start a new checkout to try another scenario. Retries after the 20-minute token/order expiry return `410 CHECKOUT_EXPIRED`, including previously completed orders; the original result remains in the dashboard. Missing/foreign orders return `404 NOT_FOUND`, malformed/mismatched checkout tokens `400 INVALID_MOCK_CHECKOUT_SESSION`, invalid JSON fields `422 VALIDATION_ERROR`, and a disabled mock gateway `503 PAYMENTS_UNAVAILABLE`. An invalid/expired **account** token returns `401`; a checkout-token error does not sign out a valid account. Completion allows 40 requests per 15 minutes per address.

#### `POST /api/payments/verify` - signed Razorpay checkout session

Razorpay Checkout sends the following fields to the client handler. The backend verifies the signed session, payment signature, order ownership, amount, currency, and captured status before recording the transaction and attempting compatible payment scoring. Scoring failure does not erase the captured payment or mark it failed. The response example below illustrates an untrained payment model.

Request:

```json
{
  "sessionToken": "<short-lived-checkout-token>",
  "razorpay_payment_id": "pay_example",
  "razorpay_order_id": "order_example",
  "razorpay_signature": "<razorpay-signature>"
}
```

Response:

```json
{
  "transaction": {
    "id": "transaction-id",
    "createdAt": "2026-10-25T12:30:00.000Z",
    "displayAmount": 1,
    "currency": "inr",
    "source": "razorpay",
    "fraudProbability": null,
    "riskLabel": "UNSCORED",
    "isFlagged": true,
    "scoringStatus": "pending_review",
    "scoringReason": "payment_model_untrained",
    "paymentMode": "test",
    "modelVersion": "",
    "reviewDecision": null,
    "stripePaymentIntentId": null,
    "razorpayPaymentId": "pay_example"
  }
}
```

#### `POST /api/webhooks/razorpay` - Razorpay webhook

Configure the Razorpay webhook to send `payment.captured` events to this path. The API validates `X-Razorpay-Signature` against the exact body. PostgreSQL stores event ID/digest, payment ID and completion status; payment IDs are unique. Duplicate events return success after durable completion. An event whose order is missing or mismatched returns a retryable `503`, never a false acknowledgement. Monitor pending receipts and reconcile against the provider if retries expire. Other event types are acknowledged but refunds/disputes are not automatically processed. The shared capture path makes at most one payment-model request with a two-second timeout and no retries. The captured payment is saved first; an unavailable or untrained model leaves it pending manual review.

### Model information and alerts

#### `GET /api/model-info` - token required

Optional query parameter `model=xgboost|random_forest|ensemble` selects the historical model; omission defaults to XGBoost. The response shape below is the same for all selections and contains that model's own measured metrics. For `ensemble`, the version is `xgboost-random-forest-ensemble-v1`, with the fixed-average model's threshold and held-out metrics, not the arithmetic mean of its components' evaluation metrics. An unknown selection returns `422`; an unavailable selected artifact returns `503 ML_UNAVAILABLE` without silently using another model.

```json
{
  "model_version": "xgb-v1",
  "threshold": 0.5,
  "min_precision": 0.9,
  "trained_at": "2026-10-25T12:30:00.000Z",
  "metrics": {
    "precision": 0.91,
    "recall": 0.84,
    "f1": 0.87,
    "roc_auc": 0.96,
    "pr_auc": 0.73,
    "confusion_matrix": [[980, 20], [8, 42]]
  }
}
```

#### `GET /api/alerts/unread-count` - token required

Returns the number of flagged transactions that have not been reviewed.

```json
{
  "count": 3
}
```

## Request limits and authentication

JSON bodies are limited to 512 KB; oversized requests return `413 PAYLOAD_TOO_LARGE`. Authentication and simulation allow ten requests per 15 minutes per address; batch prediction and checkout allow twenty. General traffic allows 1,200. Signed webhooks bypass the browser limiter. `429` includes `Retry-After`. The current limiter is per process; use shared limits before adding API workers.

Access tokens require audience `fraud-dashboard`, issuer `fraud-api`, type `access`, and expiration. Razorpay checkout tokens use audience `fraud-checkout` and type `checkout`; simulated checkout tokens use audience `fraud-mock-checkout` and type `mock_checkout`. Older sessions require signing in again. The real and mock browser sessions use separate keys.
