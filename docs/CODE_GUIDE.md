# Understanding the code

The application has three running parts: the React website, the Python API, and the Python model service. PostgreSQL stores accounts, transactions and review decisions.

## Where to start

| Area | Start here | Responsibility |
| --- | --- | --- |
| Screens and navigation | `client/src/App.jsx` | Connects page URLs to React pages and protects account screens. |
| Dashboard | `client/src/pages/DashboardPage.jsx` | Loads statistics, refreshes transactions and starts user actions. |
| Dashboard controls | `client/src/components/DashboardHeader.jsx` | Displays the greeting and action buttons; the page owns their requests. |
| Screenshot review | `client/src/pages/ScreenshotAnalysisPage.jsx` | Manages image selection, editable OCR text and verification results without uploading the image. |
| Screenshot text reader | `client/src/utils/screenshotOcr.js` | Validates image limits and owns the local OCR worker, cancellation and timeout. |
| Receipt checks | `client/src/utils/screenshotAnalysis.js` | Extracts visible details and explains text inconsistencies; never assigns a fraud probability. |
| Combined model results | `client/src/components/BatchModelBreakdown.jsx` | Shows each historical model's score, threshold decision and agreement. |
| Reusable interface | `client/src/components/` | Contains forms, cards, charts, tables and checkout controls. |
| Browser requests | `client/src/api/client.js` | Selects the real API or optional mock adapter and attaches account tokens. |
| Account and appearance state | `client/src/context/` | Shares the signed-in user, language and appearance preferences. |
| Request cleanup | `client/src/hooks/useRequestScope.js` | Cancels requests when a page closes and prevents stale responses from updating it. |
| API routes | `server/app/main.py` | Receives requests, checks account access and coordinates storage and scoring. |
| Input rules | `server/app/schemas.py` | Validates incoming values before route handlers use them. |
| Transaction helpers | `server/app/transaction_utils.py` | Formats public transaction fields and validates scores and optional ensemble components. |
| Database | `server/app/storage.py` | Owns database queries, account scoping and durable updates. |
| Authentication | `server/app/security.py` | Handles password hashes, sessions, token purposes and recovery codes. |
| Historical predictions | `ml-service/app/main.py` | Serves predictions, model information and supported explanations. |
| Model artifacts | `ml-service/app/model_loader.py` | Loads saved models and checks their compatibility. |
| Combined historical model | `ml-service/app/ensemble.py` | Averages both saved models and binds their hashes and metadata to the archived evaluation. |
| Training | `ml-service/training/` | Trains and evaluates models separately from the running website. |

The exact public request and response shapes are documented in [API_CONTRACT.md](API_CONTRACT.md).

## Follow one transaction

1. The user clicks **Simulate** in the dashboard.
2. The browser sends an authenticated request through the shared Axios client.
3. The API selects compatible historical samples and asks the model service to score them.
4. The API saves the results in PostgreSQL under the signed-in account.
5. The dashboard reloads its totals and rows. Later polling refreshes the latest transaction list.
6. A review action updates the saved decision; refreshing the browser does not erase it.

The model service receives a separate service key. That key and the database credentials never belong in frontend code.

## Keep the different data paths clear

- **Historical analysis:** XGBoost is the default. Batch analysis can select Random Forest or an equal average of both models. All choices require the dataset's `Time`, `V1`–`V28` and `Amount` fields. Short reasons explain thresholds, not confirmed fraud. Combined results use each model's own flag and a separate threshold for the average; neither saved artifact is modified.
- **Screenshot review:** OCR reads English/Hindi text inside the browser. Editable text feeds local receipt checks, not the historical models. Every result needs verification; no screenshot fraud probability, upload endpoint or database record is created.
- **Mock checkout:** the real API can save a clearly labelled mock transaction without moving money. Its score stays empty because checkout details are not historical model features.
- **Payment scoring:** `server/app/payment_scoring.py` and `ml-service/app/payment_model.py` handle a separate compatible model. It remains untrained until suitable labelled payment data is supplied.
- **Whole-app mock mode:** `client/src/mocks/` is an optional in-memory adapter. It is disabled on the published website and is separate from mock checkout.

For a screenshot, the page loads the OCR runtime and language files from the website, passes the image to a browser worker, and displays extracted text for correction. Local rules then provide details and a checklist. Clear, cancellation and navigation release the worker/image resources; the original image and extracted text are not saved to browser storage or the account.

## Making and checking changes

Keep pages focused on their screen, reusable presentation in components, and database access in the repository layer. Add comments to explain constraints and decisions, rather than describing every assignment.

Run the checks for the area you changed; [TESTING.md](TESTING.md) contains the commands. Database changes need a new migration. Changes to API shapes must also update the contract and affected callers.

`server/legacy-express/` is retained for historical reference. The deployed backend is the Python application in `server/app/`.
