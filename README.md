# Credit Card Fraud Detection

[Open the live dashboard](https://credit-card-fraud-console.onrender.com/) · [Run locally](docs/LOCAL_SETUP.md) · [Browse the documentation](docs/README.md)

This project helps a reviewer decide which card transactions to investigate. Upload historical transaction data to compare XGBoost and Random Forest, or open a payment screenshot to check its visible amount, status and reference. A flagged transaction goes to a review queue where the reviewer can record a decision.

## Try the two examples

Sign in or register on the dashboard. New accounts start with an empty transaction history. Both upload tools work with the files below.

| Screen | File | What to look for |
| --- | --- | --- |
| **Batch AI analysis** | [Three historical transactions](examples/Teacher-Model-Examples.csv) | Choose **Combined: XGBoost + Random Forest**. On the third row the models disagree. Their average flags a payment whose recorded label was genuine. |
| **Screenshot review** | [Sample payment receipt](examples/Teacher-Payment-Receipt.png) | Choose **Read screenshot**, check the text, then **Check receipt text**. The receipt shows INR 1,250 and a pending status. The recipient should verify the transfer in their own bank account. |

The [examples guide](examples/README.md) gives the expected scores, file formats and dataset credit. To populate your dashboard, use **Simulate 10 transactions**. Simulations use historical dataset samples. Batch uploads produce a separate results view.

## How the website works

- **Dashboard and review.** Track activity, risk scores and recent transactions. Open the bell to view flagged payments, filter by date or risk, then choose **Confirm fraud** or **Mark legit**. PostgreSQL stores each account’s transactions and review decisions.
- **Historical scoring.** The models use 30 numbers per row: `Time`, `V1` through `V28`, and `Amount`. XGBoost is the default. Batch analysis also supports Random Forest and a 50:50 average. On the held-out test set, the combined model caught **81 of 99 known frauds**, missed 18 and raised 14 false alarms. [Training, thresholds and results](docs/RANDOM_FOREST.md)
- **Screenshot review.** Tesseract reads English or Hindi text in the browser. The reviewer can correct it and see which details need checking. The image stays on the device. Only the bank or provider can confirm receipt of funds. [Data handling](PRIVACY.md)
- **Payments.** The classroom checkout simulates outcomes without transferring money. Live Razorpay payments require separate activation. The model for actual merchant payments still needs labelled training data, so those payments stay unscored for manual review. [Payment integration](docs/PAYMENT_HANDOFF.md)
- **Accounts and display.** The site supports recovery codes, profile edits, phone navigation, English and Hindi, and display preferences. Save the recovery codes shown at registration. [Account security and recovery](SECURITY.md)

<details>
<summary>View the desktop dashboard and other screens</summary>

![Desktop dashboard with sample transaction activity](docs/screenshots/dashboard-desktop.png)

[Flagged transactions](docs/screenshots/flagged-desktop.png) · [Phone dashboard](docs/screenshots/dashboard-mobile.png) · [Hindi and dark mode](docs/screenshots/appearance-dark-hindi.png)

These screenshots show example sessions. The model results above come from the saved historical evaluation.
</details>

## Repository guide

| Location | What you’ll find |
| --- | --- |
| [client/](client/README.md) | React dashboard, browser OCR, charts, account screens and appearance settings |
| [server/](server/README.md) | Active Python FastAPI backend, authentication, PostgreSQL and payment handling |
| [ml-service/](ml-service/README.md) | Python prediction service, model training, evaluation and saved artifacts |
| [examples/](examples/README.md) | Two files you can upload and the results to expect |
| [docs/](docs/README.md) | Setup, code guide, API contract, testing, deployment and operations |
| [scripts/](scripts/) | Published-service checks and PostgreSQL backup tooling |

The React client calls the application API. The API reads and writes PostgreSQL and requests scores from the model service. Receipt OCR runs in the browser. The earlier Express backend is archived under `server/legacy-express/`; the running API uses `server/app/`.

## Run, deploy and check

1. For local development, follow the [Windows or Docker setup](docs/LOCAL_SETUP.md). The guide covers the three services, PostgreSQL and the environment files.
2. For Render, follow the [deployment guide](docs/DEPLOYMENT.md) and [Blueprint](render.yaml). The published configuration uses a real API and database with a separate test checkout.
3. Check the published [API and database](https://credit-card-fraud-api-lacc.onrender.com/health) and [model service](https://credit-card-fraud-detection-75bx.onrender.com/health), or run `python scripts/verify_deployment.py` from the repository root. Free services can take time to wake up.
4. Use the [test guide](docs/TESTING.md) for frontend, API, model and deployment checks. Database migration, recovery and backup instructions are linked in the [documentation index](docs/README.md).
