# How the application handles data

This document describes the current academic application's behaviour. It does not promise a commercial service level or represent provider policies.

## Data used by the application

| Data | Use and storage |
| --- | --- |
| Name and sign-in email | Stored in PostgreSQL to identify and manage an account. Email ownership is not verified by this deployment. |
| Password | Stored as a password hash, never as the original password. |
| Recovery codes | Their hashes are stored for one-time account recovery; original codes are shown when generated. |
| Login sessions | Session records support expiration and revocation. The browser holds the login token needed for authenticated requests. |
| Historical simulation records | Stored in PostgreSQL with scores, model version and the owning account. These are dataset samples, not actual card charges. |
| Mock checkout attempts | The API stores the owning account, amount, currency, expiry and chosen simulated outcome. A successful mock attempt creates one labelled mock transaction; declined/cancelled attempts do not. No card, UPI or bank details are collected and no provider is contacted. These records are not used to train the real-payment model. |
| Review decisions | Stored with the related transaction and review audit information. |
| Batch CSV inputs | Sent to the API and model service for the requested analysis. Selecting the combined option runs both historical models on the same rows. The batch endpoint does not save these rows or component scores as transactions. |
| Screenshot images and OCR text | Read and analysed in the current browser page. Neither the image nor extracted/edited text is uploaded to the API, saved to the account or written to application browser storage. Clear or leave the page to release the data. |
| Verified payment-scoring inputs | For captured provider payments, the backend can store amount in paise, INR currency, method, provider creation time and internal merchant scope. These private inputs are sent to the separate payment model, not returned in normal transaction responses. |
| Private payment-model training data | If the maintainer later supplies genuine labelled records, training uses the documented private CSV. Payment IDs reject duplicates and merchant ID binds scope; IDs and outcome labels/times are not classifier input features. Raw CSV data is not included in model bundles or committed to Git. |
| Language and appearance preferences | Saved locally in that browser. |

Do not upload card numbers, CVVs, bank credentials or personal customer records. Historical batch analysis expects the documented numerical dataset features. The separate payment pipeline accepts only its documented provider-field allowlist; neither model needs a customer's identity, contact information or raw card details. Raw provider payloads are not persisted as model inputs.

Screenshot review downloads its OCR software and English/Hindi language files from the website; these requests do not contain the selected image or its text. A browser may cache software assets, but the application does not cache the receipt. Use screenshots without passwords, PINs, OTPs or sensitive personal details. Extracted receipt fields describe only what the image says and do not verify a bank payment. All results remain marked “Needs verification,” without a screenshot fraud score.

## Hosting and payments

The frontend, API and model service run on Render; the PostgreSQL database is hosted by Neon. Those providers may keep their own infrastructure and access logs under their policies. The application does not intentionally log submitted passwords or recovery codes.

Real payments default to disabled. The separately enabled mock checkout never moves money and is clearly labelled throughout the flow and saved transaction list. If the payment integration owner enables a real provider later, checkout details are entered in that provider's flow. The application stores provider identifiers, amounts, payment state and the minimal verified scoring inputs above; it must not collect raw card credentials. The separate payment model remains untrained/unavailable until an appropriate private dataset, evaluation and explicit activation exist. The historical model is not used to invent risk scores for captured or mock payments. The provider integration requires its own review before real-money use.

The scheduled GitHub health check calls public readiness routes and verifies access controls once daily; it uses no account password, login token or database credentials and creates no payment records. It records pass/fail results in GitHub Actions. Notifications depend on the owner's settings. The encrypted local backup tool streams database records into an age-encrypted archive outside the repository; it does not upload backups to GitHub. A decoded archive check does not restore or change the live database. See [free operations](docs/FREE_OPERATIONS.md) for the configuration and verification limits.

## Access and retention

Authenticated users can access their own transactions and profile. The project maintainers and authorised hosting administrators can administer the underlying database and services. Account and transaction records remain until the maintainers deliberately remove them; there is currently no automatic account-deletion or fixed retention period. Backups can retain earlier records according to the hosting configuration.

For an account-data request, contact the project maintainer directly using the contact details they provide. Do not include credentials or private transaction details in a public GitHub issue. Signing out ends the application's login session; it does not delete saved records. See [security guidance](SECURITY.md) for account recovery and revocation.
