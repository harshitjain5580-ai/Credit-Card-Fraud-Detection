"""Train an optional payment model from independently confirmed provider outcomes.

No dataset is downloaded or invented. A rejected candidate is a report, not a
deployable model. Run from ml-service: python -m training.payment_pipeline --help
"""

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, brier_score_loss, confusion_matrix,
                             f1_score, precision_recall_curve, precision_score, recall_score, roc_auc_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
import sklearn

from app.payment_features import FEATURE_SCHEMA, MODEL_COLUMNS, NUMERIC_COLUMNS, PaymentFeatures, feature_frame
from app.model_loader import predict_probabilities


CSV_COLUMNS = ["payment_id", "merchant_id", "amount_minor", "currency", "method", "created_at",
               "is_fraud", "labelled_at", "payment_mode"]
MIN_ROWS = 1000
MIN_CLASS_PER_SPLIT = 20
MIN_PRECISION = 0.8
MIN_RECALL = 0.5
STAGES = ("train", "calibration", "validation", "test")


def read_payment_csv(path: Path, merchant_id: str) -> pd.DataFrame:
    if path.stat().st_size > 100_000_000:
        raise ValueError("Payment CSV exceeds the 100 MB limit.")
    # Reading as strings prevents silent conversion of invalid integers and IDs.
    data = pd.read_csv(path, dtype=str, keep_default_na=False)
    if len(data.columns) != len(CSV_COLUMNS) or set(data.columns) != set(CSV_COLUMNS):
        raise ValueError("CSV columns must match the documented payment schema exactly.")
    if not MIN_ROWS <= len(data) <= 1_000_000:
        raise ValueError("At least 1000 and at most 1000000 labelled payments are required.")
    if data["payment_id"].duplicated().any() or not data["payment_id"].str.fullmatch(r"pay_[A-Za-z0-9]{1,64}").all():
        raise ValueError("Provider payment IDs must be valid and unique; they are not model features.")
    if not data["merchant_id"].eq(merchant_id).all():
        raise ValueError("Every CSV record must belong to the selected merchant scope.")
    if not data["payment_mode"].eq("live").all():
        raise ValueError("Test-mode or simulated payments cannot train the live payment model.")
    for column in ("amount_minor", "created_at", "labelled_at", "is_fraud"):
        if not data[column].str.fullmatch(r"[0-9]{1,12}").all():
            raise ValueError("Payment amounts, timestamps and binary labels must be unsigned integers.")
        data[column] = data[column].astype("int64")
    if not data["is_fraud"].isin([0, 1]).all():
        raise ValueError("is_fraud must contain confirmed 0 or 1 labels.")
    now = int(datetime.now(timezone.utc).timestamp())
    if ((data["labelled_at"] < data["created_at"]).any() or (data["labelled_at"] > now).any()):
        raise ValueError("Labels require a valid confirmation time after the payment and not in the future.")
    for row in data.to_dict("records"):
        PaymentFeatures.model_validate({key: row[key] for key in ("merchant_id", "amount_minor", "currency", "method", "created_at")})
    if data["created_at"].max() - data["created_at"].min() < 30 * 86400:
        raise ValueError("At least 30 days of payment history are required.")
    if data["created_at"].max() < now - 90 * 86400:
        raise ValueError("The latest confirmed payment must be within the last 90 days.")
    return data.sort_values(["created_at", "payment_id"], kind="stable").reset_index(drop=True)


def temporal_splits(data: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Split whole timestamp groups, and exclude labels not yet known at each cutoff."""
    times = np.sort(data["created_at"].unique())
    if len(times) < 20:
        raise ValueError("Too few distinct payment times for chronological evaluation.")
    boundaries = [times[int(len(times) * fraction)] for fraction in (0.5, 0.65, 0.8)]
    splits = {}
    for index, stage in enumerate(STAGES):
        lower = -1 if index == 0 else boundaries[index - 1]
        upper = boundaries[index] if index < 3 else np.inf
        rows = data.loc[(data["created_at"] >= lower) & (data["created_at"] < upper)].copy()
        if index < 3:
            rows = rows.loc[rows["labelled_at"] < upper].copy()
        counts = rows["is_fraud"].value_counts()
        if any(counts.get(label, 0) < MIN_CLASS_PER_SPLIT for label in (0, 1)):
            raise ValueError(f"The {stage} period needs at least 20 mature outcomes from each class.")
        splits[stage] = rows
    if sum(len(rows) for rows in splits.values()) < MIN_ROWS:
        raise ValueError("At least 1000 mature records must remain after chronological label cutoffs.")
    return splits


def evaluate(labels, probabilities, threshold: float) -> dict:
    predictions = probabilities >= threshold
    return {
        "precision": float(precision_score(labels, predictions, zero_division=0)),
        "recall": float(recall_score(labels, predictions, zero_division=0)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "pr_auc": float(average_precision_score(labels, probabilities)),
        "brier_score": float(brier_score_loss(labels, probabilities)),
        "confusion_matrix": confusion_matrix(labels, predictions, labels=[0, 1]).tolist(),
    }


def choose_threshold(labels, probabilities) -> float | None:
    precision, recall, thresholds = precision_recall_curve(labels, probabilities)
    candidates = np.flatnonzero((precision[:-1] >= MIN_PRECISION) & (recall[:-1] >= MIN_RECALL) & (thresholds > 0) & (thresholds < 1))
    if not len(candidates):
        return None
    # Threshold selection sees validation data only. The test set cannot tune it.
    best = max(candidates, key=lambda index: (recall[index], precision[index], thresholds[index]))
    return float(thresholds[best])


def train_candidate(data: pd.DataFrame, merchant_id: str, source_sha256: str, *, data_origin: str = "real_provider_payments"):
    splits = temporal_splits(data)
    frames = {name: feature_frame(rows) for name, rows in splits.items()}
    methods = sorted(splits["train"]["method"].unique().tolist())
    if any(not set(rows["method"]).issubset(methods) for rows in splits.values()):
        raise ValueError("A later period contains a method absent from training; collect broader history.")
    minimum, maximum = splits["train"]["amount_minor"].min(), splits["train"]["amount_minor"].max()
    if any(not rows["amount_minor"].between(minimum, maximum).all() for rows in splits.values()):
        raise ValueError("A later period falls outside the training amount domain; collect broader history.")
    transform = ColumnTransformer([
        ("numeric", StandardScaler(), NUMERIC_COLUMNS),
        ("method", OneHotEncoder(handle_unknown="error", sparse_output=False), ["method"]),
    ])
    classifier = Pipeline([
        ("features", transform),
        ("classifier", LogisticRegression(class_weight="balanced", max_iter=2000, random_state=42)),
    ])
    classifier.fit(frames["train"], splits["train"]["is_fraud"])
    # Class balancing changes raw likelihoods. Calibrate on later untouched rows
    # at their actual observed prevalence, with no resampling or class weighting.
    calibrated = CalibratedClassifierCV(FrozenEstimator(classifier), method="sigmoid")
    calibrated.fit(frames["calibration"], splits["calibration"]["is_fraud"])
    validation_p = predict_probabilities(calibrated, frames["validation"])
    threshold = choose_threshold(splits["validation"]["is_fraud"], validation_p)
    # Even a rejected candidate gets measured at a fixed diagnostic threshold;
    # this value never becomes an active threshold if selection failed.
    evaluation_threshold = threshold if threshold is not None else 0.5
    validation_metrics = evaluate(splits["validation"]["is_fraud"], validation_p, evaluation_threshold)
    test_metrics = evaluate(splits["test"]["is_fraud"], predict_probabilities(calibrated, frames["test"]), evaluation_threshold)
    summary = {name: {
        "rows": len(rows), "fraud": int(rows["is_fraud"].sum()),
        "legitimate": int((rows["is_fraud"] == 0).sum()), "fraud_rate": float(rows["is_fraud"].mean()),
        "first_created_at": int(rows["created_at"].min()), "last_created_at": int(rows["created_at"].max()),
    } for name, rows in splits.items()}
    eligible = threshold is not None and data_origin == "real_provider_payments"
    for name, metrics in (("validation", validation_metrics), ("test", test_metrics)):
        eligible = eligible and metrics["precision"] >= MIN_PRECISION and metrics["recall"] >= MIN_RECALL and metrics["pr_auc"] > summary[name]["fraud_rate"]
    trained = datetime.now(timezone.utc)
    # Old data does not acquire a fresh 90-day lifetime merely by retraining.
    data_end = datetime.fromtimestamp(int(splits["test"]["created_at"].max()), timezone.utc)
    expires = min(trained + timedelta(days=90), data_end + timedelta(days=90))
    manifest = {
        "feature_schema": FEATURE_SCHEMA, "model_version": "payment-lr-" + trained.strftime("%Y%m%dT%H%M%SZ"),
        "trained_at": trained.isoformat(), "expires_at": expires.isoformat(),
        "merchant_id": merchant_id, "data_origin": data_origin, "source_sha256": source_sha256,
        "sklearn_version": sklearn.__version__, "currency": "INR", "supported_methods": methods,
        "amount_minor_min": int(splits["train"]["amount_minor"].min()),
        "amount_minor_max": int(splits["train"]["amount_minor"].max()),
        "threshold": threshold, "minimum_precision": MIN_PRECISION, "minimum_recall": MIN_RECALL,
        "split_summary": summary, "validation_metrics": validation_metrics, "test_metrics": test_metrics,
        "eligible_for_activation": bool(eligible),
        "training_features": MODEL_COLUMNS,
        "note": "Held-out historical outcomes do not guarantee future fraud detection. Review predictions manually.",
    }
    return calibrated, manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--merchant-id", required=True)
    parser.add_argument("--output", required=True, type=Path, help="A new private output directory; existing files are never overwritten.")
    parser.add_argument("--confirm-real-labelled-data", action="store_true", help="Confirm the input is real live-provider data with independently confirmed labels, not test/synthetic outcomes.")
    args = parser.parse_args()
    if not args.confirm_real_labelled_data:
        parser.error("Confirm independently labelled real data before training; no substitute dataset is supplied.")
    if args.output.exists():
        parser.error("Choose a new private output directory to preserve previous evaluation results.")
    try:
        data = read_payment_csv(args.csv, args.merchant_id)
        model, manifest = train_candidate(data, args.merchant_id, hashlib.sha256(args.csv.read_bytes()).hexdigest())
        args.output.mkdir(parents=True, mode=0o700)
        if manifest["eligible_for_activation"]:
            artifact = args.output / "model.joblib"
            joblib.dump(model, artifact)
            artifact.chmod(0o600)
            manifest["model_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
            filename = "manifest.json"
        else:
            filename = "rejected-candidate.json"
        output = args.output / filename
        output.write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        output.chmod(0o600)
    except (ValueError, OSError) as error:
        print(f"Training did not complete ({type(error).__name__}). Validate the private CSV and documented requirements.")
        return 2
    print("Candidate passed offline gates. Review the private report before explicitly enabling it." if manifest["eligible_for_activation"] else
          "Candidate did not pass offline gates. No deployable model was written; predictions remain unavailable.")
    return 0 if manifest["eligible_for_activation"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
