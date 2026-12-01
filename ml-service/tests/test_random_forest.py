import json
import numpy as np
import pandas as pd
import pytest
import sklearn

from app import model_loader
from training.train_compare import build_models


def test_forest_has_bounded_runtime_and_learns_from_training_rows_only():
    labels = pd.Series([0] * 50 + [1] * 10)
    model = build_models(labels)["E. Random Forest"]
    classifier = model.named_steps["classifier"]
    assert classifier.n_estimators == 128
    assert classifier.max_depth == 12
    assert classifier.max_samples == 0.5
    assert classifier.n_jobs == 1
    assert classifier.min_samples_leaf >= 2
    assert classifier.class_weight == "balanced_subsample"
    assert "smote" not in model.named_steps


def test_alternative_digest_is_checked_before_deserialization(tmp_path, monkeypatch):
    directory = tmp_path / "random_forest"
    directory.mkdir()
    (directory / "model.joblib").write_bytes(b"not a trusted estimator")
    (directory / "provenance.json").write_text(json.dumps({
        "features": model_loader.FEATURE_COLUMNS,
        "scikit_learn_version": sklearn.__version__,
        "model_sha256": "0" * 64,
    }), encoding="utf-8")
    monkeypatch.setattr(model_loader, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(model_loader.joblib, "load", lambda *_: pytest.fail("Unverified artifact deserialized"))
    with pytest.raises(RuntimeError, match="checksum"):
        model_loader.load_alternative_model_artifacts("random_forest")
    with pytest.raises(ValueError, match="Unsupported"):
        model_loader.load_alternative_model_artifacts("../anything")
