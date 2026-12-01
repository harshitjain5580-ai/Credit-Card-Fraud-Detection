# Random Forest alongside XGBoost

The dashboard can use **XGBoost, Random Forest, or a fixed 50:50 combination for Batch AI analysis**. XGBoost stays the default for saved historical simulations and their explanations. Selecting another batch option does not change other users' models or alter the default model.

Both models expect the historical dataset's `Time`, `V1`–`V28` and `Amount` fields. Neither model is used to invent a score for Razorpay payments or screenshots. Browser-local receipt OCR cannot recover those anonymous numerical features. Screenshot results always need verification and receive no fraud probability. The separate payment model needs labelled payment records.

## Training and comparison

Random Forest was trained on 30 November 2026 from the supplied `creditcard.csv`: 284,807 rows, including 492 labelled fraud rows. The existing stratified 60/20/20 split and random seed 42 were reused. The reconstructed XGBoost test confusion matrix matched its published result exactly.

The forest contains 128 trees, maximum depth 12, at least two observations per leaf, and a 50% bootstrap sample per tree. It uses balanced class weights and one CPU thread. These bounds keep its size and inference cost modest. Preprocessing is fitted only on training rows.

The threshold was chosen on validation data with a precision floor of 80%. Test results were calculated after fitting and threshold selection. The already-published test set is reused for reporting; it was not used to tune the forest.

| Model | Validation PR-AUC | Test precision | Test recall | Test F1 | Test PR-AUC |
| --- | ---: | ---: | ---: | ---: | ---: |
| XGBoost | 0.8315 | 0.8300 | 0.8384 | 0.8342 | 0.8652 |
| Random Forest | 0.7847 | 0.8617 | 0.8182 | 0.8394 | 0.8553 |
| Fixed 50:50 average | 0.7963 | 0.8526 | 0.8182 | 0.8351 | 0.8629 |

Random Forest produced fewer false alarms on the test split, but missed two more fraud rows. XGBoost ranked rare fraud cases better on validation data and was faster. **The combined model did not improve validation PR-AUC, so XGBoost remains the default.** The recorded combination is now available as an optional batch choice for comparison. Its weights were fixed at 50:50; no weight search used the test data.

Random Forest threshold: `0.29292822656415335`. Test confusion matrix, with rows actual and columns predicted:

```text
                 Predicted legit  Predicted fraud
Actual legit              56850               13
Actual fraud                 18               81
```

These are estimates on historical data, not evidence of current merchant fraud performance. A model probability is an estimate, not proof that a payment is fraudulent.

## Optional combined results

The combined probability is `(XGBoost probability + Random Forest probability) / 2`. Its separate validation-selected threshold is `0.23956320851322158`, with test confusion matrix `[[56849, 14], [18, 81]]` (rows actual, columns predicted). This simple average runs both estimators; it is not a faster replacement for one estimator.

Each batch result also shows the component probabilities and each model's own threshold. `modelsAgree` means their individual fraud flags match, not that the payment is verified. The combined decision uses the average's threshold, so it can differ from an individual decision. Short explanations describe those comparisons. Existing XGBoost TreeSHAP explanations remain separate; no Random Forest or combined SHAP explanation is claimed.

Enabling this option does not retrain or change the saved artifacts, thresholds or comparison files. The service verifies both artifact hashes and their metadata against the archived comparison before serving its results. If either model or that metadata is unavailable or incompatible, the combined request fails with an availability error instead of silently using one model. The version is `xgboost-random-forest-ensemble-v1`; its model-info `trained_at` field carries the archived evaluation timestamp because the fixed average has no separate training run.

## Efficiency

Twenty warmed local timing runs on the recorded Windows/Python 3.12 environment gave:

| Model | Median single-row call | Median 100-row call | Saved artifact |
| --- | ---: | ---: | ---: |
| XGBoost | 7.93 ms | 6.23 ms | 227,744 bytes |
| Random Forest | 22.55 ms | 28.45 ms | 573,217 bytes |

Microbenchmarks vary with CPU scheduling, warm caches and preprocessing overhead; single-row and batch times are not expected to scale linearly. They are not hosted latency guarantees. Random Forest's tree arrays occupy about 1.64 MB. A separate model-loader process measured 285.41 MiB with XGBoost and 289.00 MiB with both models; that is not the full API's memory usage or a cloud guarantee.

The API now predicts the whole batch in **one vectorized call** instead of rebuilding a frame and invoking the estimator separately for every row. Random Forest is loaded only when selected, under a lock that prevents duplicate concurrent loads. A missing or incompatible forest returns an availability error without stopping the default XGBoost model.

## Files and reproduction

- `ml-service/artifacts/random_forest/`: model, threshold, held-out metrics and provenance.
- `ml-service/artifacts/random_forest_comparison.json`: full comparisons and timing environment.
- `ml-service/artifacts/historical_model_memory.json`: separate local memory measurement.
- `ml-service/training/train_compare.py`: Random Forest is candidate E in the comparison pipeline.

From `ml-service/`, using the pinned Python environment and the original ignored CSV:

```powershell
python -m training.train_random_forest
python -m training.profile_historical_models
python -m pytest tests -q
```

The training command checks the expected dataset counts and the original XGBoost confusion matrix, saves Random Forest in its own directory, and leaves the published default artifact unchanged. The loader verifies the forest's SHA-256, feature order and scikit-learn version before loading it.

Authenticated ML requests can select `model=random_forest` or `model=ensemble` on `GET /model-info` or `POST /predict/batch`; omitting the query keeps XGBoost. The main API exposes the corresponding selection on its model information and batch analysis endpoints. Only ensemble batch results add `modelBreakdown` and `modelsAgree`; single-model response shapes and stored transactions remain unchanged. See [the API contract](API_CONTRACT.md).

See the [scikit-learn Random Forest reference](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.RandomForestClassifier.html) for the estimator parameters.
