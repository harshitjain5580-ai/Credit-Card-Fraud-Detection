# Fraud model service

This Python service scores historical card transactions with XGBoost by default. Batch analysis also supports Random Forest and a fixed 50:50 average that returns both model scores. The training tools include an unsupervised anomaly baseline. For saved XGBoost transactions, TreeSHAP identifies which numerical features contributed most to the score.

Try the [three-row example](../examples/README.md) or read the [model comparison](../docs/RANDOM_FOREST.md) for thresholds, test results and reproduction commands. The [local setup guide](../docs/LOCAL_SETUP.md) runs the model service with the API and dashboard.

## Train from the public dataset

The original dataset is intentionally not committed because it is about 150 MB. Put the supplied `creditcard.csv` at `ml-service/data/creditcard.csv`, or run `python -m training.fetch_dataset` from this folder to fetch and verify the matching public ULB/OpenML copy. The CSV is ignored by Git.

From `ml-service/`, run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip==26.2
python -m pip install -r requirements.txt
python -m training.run_pipeline
```

For notebooks and the existing test suite, install the optional development tools with `python -m pip install -r requirements-dev.txt`.

The pipeline validates the 284,807-row dataset, makes stratified train/validation/test splits before fitting transforms, compares balanced logistic regression and XGBoost with and without training-only SMOTE, selects by validation PR-AUC, selects a decision threshold on validation data, and reports final metrics once on the held-out test split. It also evaluates Isolation Forest using genuine training rows only, calculates global permutation importance, and creates a small labeled replay set from held-out test rows for the dashboard simulator.

## Model artifacts

`artifacts/model.joblib`, `threshold.json`, and `metrics.json` are the live supervised model and its decision settings. The comparison CSV, precision-recall chart, confusion matrix, and feature-importance chart document the model selection. `isolation_forest_metrics.json` is a research baseline; its anomaly scores are not calibrated fraud probabilities and are not used by the API's production prediction path.

Latest held-out results from the supplied dataset:

| Model | Threshold | Precision | Recall | F1 | ROC-AUC | PR-AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| XGBoost (selected on validation PR-AUC) | 0.0795 | 0.8300 | 0.8384 | 0.8342 | 0.9700 | 0.8652 |
| Isolation Forest (unsupervised baseline) | 0.1648* | 0.2099 | 0.1717 | 0.1889 | 0.9551 | 0.1126 |

`*` The Isolation Forest precision target could not be met on validation, so its threshold maximizes validation F1 instead. The XGBoost test confusion matrix is `[[56846, 17], [16, 83]]` (rows: actual genuine/fraud; columns: predicted genuine/fraud). Its threshold was selected on validation to meet a minimum precision of 0.80; the test split was kept separate. These results describe a randomized holdout of a historical dataset, not current real-world performance.

The FastAPI app exposes `/health`, `/predict`, `/predict/batch`, `/explain`, and `/model-info`. The dashboard's batch analyzer accepts up to 100 CSV rows and does not persist them. The `/explain` route returns the five strongest TreeSHAP contributions for XGBoost, or exact coefficient contributions for logistic regression, in log-odds. Since V1–V28 are anonymized PCA components, an explanation describes model behavior, not a human-readable cause or proof of fraud.

## Serve and verify

Use Python 3.12 and the pinned requirements. From `ml-service/` run `uvicorn app.main:app --host 0.0.0.0 --port 8000` (add `--env-file .env` only if `python-dotenv` is installed, or set environment variables in your shell). Set `APP_ENV=production` and a non-empty `ML_API_KEY` in hosted environments. The API backend must use the same key in its `X-API-Key` header. Never expose that key in frontend `VITE_*` settings.

`/health` is unauthenticated for hosting probes. It becomes ready only after the artifact loads and produces a finite, correctly shaped probability; it returns HTTP 503 when the model is not ready. All other routes require the configured key. Startup refuses incompatible scikit-learn pickle versions; keep the serialized model and its pinned runtime together. Predictions outside [0, 1], non-finite predictions, and invalid explanation values are rejected instead of returned to clients.

Run `python -m pip install --upgrade pip==26.2`, then `python -m pip install -r requirements.txt pytest==9.1.1 httpx==0.28.1` and `python -m pytest tests -q`. This runs the full preparation/training unit suite, real artifact replay checks, and authenticated production prediction/explanation checks. The small unit-test datasets do not retrain or reevaluate the committed historical model, and replay ranking is not a new performance estimate.

The root `render.yaml` uses two Python web services and one Vite static site, with a generated shared ML key and payments disabled. Supply the Neon PostgreSQL `DATABASE_URL` (including `sslmode=require`), actual frontend URL as API `CLIENT_URL`, actual ML URL as API `ML_SERVICE_URL`, and API URL as frontend `VITE_API_URL`. Rebuild the static site after changing its API URL. Free web services may sleep; the first request can wait for startup. No hosting resources are created merely by adding these files.

For local containers, export `POSTGRES_PASSWORD` using URL-safe characters, `ML_API_KEY`, and a `JWT_SECRET` of at least 32 characters, then run `docker compose up --build` at the repository root. It starts PostgreSQL, migrates its schema, and waits for ML readiness before starting the API on `127.0.0.1:5000`. Run Vite separately with `VITE_USE_MOCK=false` and `VITE_API_URL=http://localhost:5000`. PostgreSQL data persists in the named volume. Docker execution must be verified on a machine with Docker installed; native tests do not validate container builds.

## Data limits

The ULB/Kaggle dataset contains anonymized transactions from two days in 2013, with 492 fraud rows among 284,807 total rows. It is useful for a reproducible demonstration, but it is not representative of current card traffic or a production merchant's data. Mock dashboard mode does not call this service.

## Separate model for actual provider payments

The payment-scoring pipeline is implemented, but **no actual-payment model is trained or enabled in this repository**. There are no independently labelled Razorpay records supplied yet. The historical XGBoost model is never used as a fallback for provider payments, and the service never substitutes a sample transaction or invented probability.

Authenticated `GET /payment-model-info?merchant_id=<account-id>` reports `status: "untrained"`, `ready: false`, null metrics and no model version until a valid private bundle is installed. `POST /predict/payment` accepts the following keys: `merchant_id`, `amount_minor`, `currency`, `method`, and `created_at`. The amount is a strictly positive integer in paise, currency is `INR`, method is the provider's lowercase method name, and the timestamp is integer Unix seconds. The backend must obtain these values from a verified provider response; browser-supplied payment claims are not trustworthy.

Known unavailability is HTTP 200 with `{ "status": "untrained", "reason": "payment_model_untrained" }` (or `disabled`, `invalid`, `scope_mismatch`, `expired`, `unsupported_features`). It has **no probability** and must produce manual review. A successful result has `status: "ready"` together with the usual prediction fields. Readiness results must not be interpreted as a failed payment or retried as a network outage. Invalid input has HTTP 422, and the existing shared-key authentication protects both endpoints.

### Collect and label data privately

Use captured **live-mode** payments from one merchant scope, with confirmed legitimate/fraud outcomes. A captured payment is not automatically legitimate. A model prediction is not a confirmed label. The same provider ID must appear only once. Do not mix test charges, generated samples, refunded-but-legitimate payments labelled as fraud, or another merchant's traffic.

Keep the CSV under ignored `private-payment-data/`, outside Git and public uploads. Its columns must be exactly:

```text
payment_id,merchant_id,amount_minor,currency,method,created_at,is_fraud,labelled_at,payment_mode
```

`is_fraud` is 0 or 1. `labelled_at` is the Unix-second time when that independent outcome became known; it must not precede the payment or be in the future. `payment_mode` must be `live`. The merchant ID is the dashboard's immutable account ID. No names, emails, card numbers, CVVs, customer identifiers, or raw provider payloads are accepted. Payment IDs are used only to reject duplicate records; merchant ID binds the artifact's scope. IDs, labels, outcome times and payment mode never enter the classifier's features.

Minimum gates are 1,000 mature records spanning at least 30 days, with at least 20 confirmed fraud and 20 legitimate outcomes in **each** chronological training, calibration, validation and test period. The latest confirmed payment must be within the last 90 days. These are conservative pipeline minimums, not a claim that this sample size guarantees reliable fraud detection. Representative traffic and trustworthy labels still require human review.

### Train and evaluate a candidate

From `ml-service/`, use a new private output directory:

```powershell
python -m training.payment_pipeline --csv private-payment-data/payments.csv --merchant-id YOUR_ACCOUNT_ID --output private-payment-candidates/run-001 --confirm-real-labelled-data
```

The command does not download a substitute dataset and never overwrites an existing output directory. Inspect the input privately before confirming its provenance. Raw records are not written into the artifact or printed by the command.

Whole timestamp groups are divided in time order: 50% training, 15% calibration, 15% validation and 20% final testing. Labels not yet known at a period's next boundary are excluded. Scaling and categorical encoding fit only the first period. Balanced logistic regression handles the rare class, then a frozen classifier is sigmoid-calibrated on the next untouched period at its observed prevalence. Features are log INR amount, cyclic hour/day in Asia/Kolkata, and payment method. This deliberately small baseline may fail to distinguish sophisticated fraud; failing evaluation is a valid result.

The validation period selects a threshold requiring precision at least 0.80 and recall at least 0.50. Validation and the untouched final test must also have PR-AUC above their fraud prevalence and meet those same precision/recall floors. The report includes confusion matrices, ROC-AUC, PR-AUC, F1 and Brier score. Later periods with unseen payment methods or amounts outside the training range are rejected rather than evaluated as if the production scorer supported them. Do not repeatedly tune a model using the final test results; new experiments need a fresh later test period.

A failed candidate writes only `rejected-candidate.json`, exits with code 3, and produces no deployable model. Invalid data exits with code 2. A passing candidate writes a private model plus manifest with source digest, runtime version, merchant scope, evaluated metrics, boundaries and an expiry no later than 90 days after the latest payment in its test data. **Passing offline floors does not automatically enable it or prove future performance.** No synthetic fixture artifact or fixture metric is published with this project.

### Explicit activation after review

Review label quality, dataset representativeness, temporal coverage and the private evaluation first. Install the candidate's `model.joblib` and `manifest.json` together in a trusted private model directory on the ML host. Set `PAYMENT_MODEL_DIR` to that directory and `PAYMENT_MODEL_ENABLED=true`, then restart/redeploy the ML service. Keep `PAYMENT_MODEL_ENABLED=false` while data is unavailable. Never load an untrusted pickle or accept model uploads through an API.

The loader verifies the bundle digest, pinned sklearn runtime, provenance fields and fixed evaluation floors. The scorer refuses a different merchant, unknown method, unsupported amount or expired artifact. It returns a null/unavailable result through the API instead of inventing a score. The existing historical model remains available if this optional bundle is missing or invalid. Renewing an artifact requires a new evaluation; editing its expiry is not retraining.

The hash verifies file consistency, not that a training dataset is genuine. The operator's data provenance and evaluation review remain essential. Payment scoring supports review after capture; it does not block, refund or reverse the provider transaction. This baseline does not offer historical V1–V28 SHAP explanations for payment rows.

Implementation references: [Razorpay payment fields](https://razorpay.com/docs/api/payments/entity), [chronological evaluation](https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split), and [calibration on disjoint data](https://scikit-learn.org/stable/modules/calibration.html).
