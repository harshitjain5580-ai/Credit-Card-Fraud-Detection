"""Train a bounded Random Forest alongside the existing historical XGBoost.

This does not overwrite the deployed default. Model/ensemble comparisons and
thresholds are fixed using validation data before reporting held-out test results.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
from statistics import median
from time import perf_counter

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.metrics import average_precision_score, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score

from app.model_loader import predict_probabilities
from training.finalize_model import choose_threshold
from training.prepare_data import DATA_PATH, prepare_data
from training.train_compare import ARTIFACTS_DIR, FEATURE_COLUMNS, build_models


def evaluate(labels, probabilities, threshold):
    predictions = probabilities >= threshold
    return {
        "precision": float(precision_score(labels, predictions, zero_division=0)),
        "recall": float(recall_score(labels, predictions, zero_division=0)),
        "f1": float(f1_score(labels, predictions, zero_division=0)),
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "pr_auc": float(average_precision_score(labels, probabilities)),
        "confusion_matrix": confusion_matrix(labels, predictions, labels=[0, 1]).tolist(),
    }


def benchmark(model, frame, repeats=20):
    timings = {}
    for size in (1, 100):
        rows = frame.iloc[:size]
        predict_probabilities(model, rows)  # Warm up; not included in timings.
        values = []
        for _ in range(repeats):
            start = perf_counter()
            predict_probabilities(model, rows)
            values.append((perf_counter() - start) * 1000)
        timings[f"median_{size}_rows_ms"] = median(values)
    return timings


def train_random_forest(data_path=DATA_PATH, artifacts_dir=ARTIFACTS_DIR):
    data_path, artifacts_dir = Path(data_path), Path(artifacts_dir)
    # Fixed pre-existing 60/20/20 stratified split and seed; no split search.
    splits = prepare_data(data_path)
    train, validation, test = splits["train"], splits["val"], splits["test"]
    if len(train) + len(validation) + len(test) != 284807 or sum(int(s["Class"].sum()) for s in splits.values()) != 492:
        raise ValueError("Expected the supplied complete ULB credit-card dataset.")
    x_train, y_train = train[FEATURE_COLUMNS], train["Class"].astype(int)
    x_validation, y_validation = validation[FEATURE_COLUMNS], validation["Class"].astype(int)
    x_test, y_test = test[FEATURE_COLUMNS], test["Class"].astype(int)
    xgboost = joblib.load(artifacts_dir / "model.joblib")
    xgb_metrics = json.loads((artifacts_dir / "metrics.json").read_text(encoding="utf-8"))
    if xgb_metrics["model_version"] != "xgboost-v1":
        raise ValueError("This comparison expects the existing xgboost-v1 baseline.")
    forest = build_models(y_train)["E. Random Forest"]
    started = perf_counter()
    forest.fit(x_train, y_train)
    training_seconds = perf_counter() - started
    print(f"Random Forest fitted in {training_seconds:.2f}s", flush=True)
    rf_validation = predict_probabilities(forest, x_validation)
    xgb_validation = predict_probabilities(xgboost, x_validation)
    ensemble_validation = (rf_validation + xgb_validation) / 2
    rf_threshold = choose_threshold(y_validation, rf_validation, 0.8)[0]
    ensemble_threshold = choose_threshold(y_validation, ensemble_validation, 0.8)[0]
    thresholds = {"xgboost": float(xgb_metrics["threshold"]), "random_forest": rf_threshold, "equal_weight_ensemble": ensemble_threshold}
    validation_metrics = {
        name: evaluate(y_validation, scores, thresholds[name])
        for name, scores in [("xgboost", xgb_validation), ("random_forest", rf_validation), ("equal_weight_ensemble", ensemble_validation)]
    }
    # Neither test labels nor test predictions influence fitting or thresholds.
    rf_test = predict_probabilities(forest, x_test)
    xgb_test = predict_probabilities(xgboost, x_test)
    test_metrics = {
        name: evaluate(y_test, scores, thresholds[name])
        for name, scores in [("xgboost", xgb_test), ("random_forest", rf_test), ("equal_weight_ensemble", (rf_test + xgb_test) / 2)]
    }
    # Verify that the reconstructed split still reproduces the published baseline.
    if test_metrics["xgboost"]["confusion_matrix"] != xgb_metrics["confusion_matrix"]:
        raise RuntimeError("Baseline split did not reproduce its published confusion matrix.")
    trained_at = datetime.now(timezone.utc).isoformat()
    dataset_hash = hashlib.sha256(data_path.read_bytes()).hexdigest()
    directory = artifacts_dir / "random_forest"
    directory.mkdir(parents=True, exist_ok=True)
    model_path = directory / "model.joblib"
    joblib.dump(forest, model_path, compress=3)
    trees = forest.named_steps["classifier"].estimators_
    tree_array_bytes = sum(tree.tree_.__getstate__()["nodes"].nbytes + tree.tree_.__getstate__()["values"].nbytes for tree in trees)
    metrics = {
        "model": "E", "model_version": "random-forest-v1", "threshold": rf_threshold,
        "min_precision": 0.8, "trained_at": trained_at, **test_metrics["random_forest"],
        "split_sizes": {"train": len(train), "validation": len(validation), "test": len(test)},
        "dataset": {**xgb_metrics["dataset"], "sha256": dataset_hash},
        "training_time_seconds": training_seconds,
        "validation_metrics": validation_metrics["random_forest"],
        "runtime": {"scikit_learn": sklearn.__version__, "python": platform.python_version()},
    }
    (directory / "threshold.json").write_text(json.dumps({"threshold": rf_threshold, "min_precision": 0.8}, indent=2) + "\n", encoding="utf-8")
    (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    (directory / "provenance.json").write_text(json.dumps({
        "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
        "dataset_sha256": dataset_hash, "features": FEATURE_COLUMNS,
        "trained_at": trained_at, "random_seed": 42,
        "scikit_learn_version": sklearn.__version__,
        "source": "User-supplied creditcard.csv; ULB/Kaggle historical dataset",
        "split_strategy": "stratified_60_20_20_seed_42",
    }, indent=2) + "\n", encoding="utf-8")
    comparison = {
        "evaluated_at": trained_at, "dataset_sha256": dataset_hash,
        "default_model": "xgboost", "available_batch_models": ["xgboost", "random_forest"],
        "threshold_selection": "validation only; precision floor 0.80",
        "ensemble": "Fixed 50:50 average, evaluated only; not deployed",
        "thresholds": thresholds, "validation": validation_metrics, "test": test_metrics,
        "efficiency": {
            "xgboost": {**benchmark(xgboost, x_validation), "artifact_bytes": (artifacts_dir / "model.joblib").stat().st_size},
            "random_forest": {**benchmark(forest, x_validation), "artifact_bytes": model_path.stat().st_size, "tree_array_bytes": tree_array_bytes, "training_seconds": training_seconds},
        },
        "benchmark_environment": {"os": platform.system(), "python": platform.python_version(), "sklearn": sklearn.__version__, "threads_per_estimator": 1, "repeats": 20},
        "limitations": [
            "Workstation timings are not a hosted service latency guarantee.",
            "Tree-array size is not total service memory; Random Forest loads lazily.",
            "Historical dataset results do not establish fraud performance on current Razorpay payments.",
            "The already-published test split is reused only for reporting, not tuning.",
        ],
    }
    (artifacts_dir / "random_forest_comparison.json").write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(comparison, indent=2), flush=True)
    return comparison


if __name__ == "__main__":
    train_random_forest()
