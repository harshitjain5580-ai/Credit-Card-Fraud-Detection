"""Synthetic unit fixtures verify plumbing only; no production model is trained."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json

from fastapi.testclient import TestClient
import joblib
import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from app.main import app
from app.payment_features import MODEL_COLUMNS, PaymentFeatures, feature_frame
from app.payment_model import PaymentModel, load_payment_model, validate_metadata
from training.payment_pipeline import read_payment_csv, temporal_splits, train_candidate, choose_threshold


def fixture_data(size=1600):
    # Purely synthetic, historical fixture. No source files or deploy artifacts.
    index = np.arange(size)
    labels = (index % 5 == 0).astype(int)
    dates = int(datetime.now(timezone.utc).timestamp()) - 100 * 86400 + index * 3600
    return pd.DataFrame({
        "payment_id": [f"pay_fixture{i}" for i in index], "merchant_id": "fixture-merchant",
        "amount_minor": (1000 + labels * 100000 + index % 100).astype(int),
        "currency": "INR", "method": "card", "created_at": dates,
        "is_fraud": labels, "labelled_at": dates + 1, "payment_mode": "live",
    })


@pytest.fixture(scope="module")
def candidate():
    return train_candidate(fixture_data(), "fixture-merchant", "0" * 64, data_origin="synthetic_test_fixture")


def valid_test_metadata(candidate):
    """Exercise loader gates in tmp_path only; this is not genuine provenance."""
    metadata = deepcopy(candidate[1])
    metadata["data_origin"] = "real_provider_payments"
    metadata["eligible_for_activation"] = True
    return metadata


def features(**updates):
    row = {"merchant_id": "fixture-merchant", "amount_minor": 1001,
           "currency": "INR", "method": "card", "created_at": 1700000000}
    row.update(updates)
    return PaymentFeatures.model_validate(row)


@pytest.mark.parametrize("update", [
    {"amount_minor": True}, {"amount_minor": 1.5}, {"amount_minor": -1},
    {"amount_minor": 10000000001}, {"currency": "USD"}, {"method": "CARD"},
    {"created_at": int(datetime.now(timezone.utc).timestamp()) + 3600},
    {"created_at": "1700000000"}, {"merchant_id": ""}, {"email": "private@example.test"},
])
def test_payment_features_reject_invalid_or_private_input(update):
    with pytest.raises(ValidationError):
        features(**update)


def test_transformation_excludes_labels_identity_and_mode():
    raw = fixture_data()
    frame = feature_frame(raw)
    assert frame.columns.tolist() == MODEL_COLUMNS
    altered = raw.assign(is_fraud=1 - raw["is_fraud"], merchant_id="other", payment_id="other", labelled_at=1, payment_mode="test")
    pd.testing.assert_frame_equal(frame, feature_frame(altered))
    assert np.isfinite(frame.drop(columns="method").to_numpy()).all()


def test_csv_rejects_private_columns_duplicate_ids_and_test_payments(tmp_path):
    path = tmp_path / "fixture.csv"
    raw = fixture_data()
    raw.to_csv(path, index=False)
    assert len(read_payment_csv(path, "fixture-merchant")) == len(raw)
    for broken in (raw.assign(email="sensitive@example.test"), raw.assign(payment_id="pay_duplicate"), raw.assign(payment_mode="test")):
        broken.to_csv(path, index=False)
        with pytest.raises(ValueError):
            read_payment_csv(path, "fixture-merchant")
    raw.to_csv(path, index=False)
    with pytest.raises(ValueError, match="merchant scope"):
        read_payment_csv(path, "other-merchant")


def test_temporal_periods_are_disjoint_and_late_outcomes_are_excluded():
    data = fixture_data()
    data.loc[0, "labelled_at"] = data.iloc[-1]["created_at"]
    splits = temporal_splits(data)
    assert 0 not in splits["train"].index
    previous_max = -1
    indexes = set()
    for rows in splits.values():
        assert rows["created_at"].min() > previous_max
        previous_max = rows["created_at"].max()
        assert not indexes.intersection(rows.index)
        indexes.update(rows.index)


def test_insufficient_mature_fraud_outcomes_do_not_train():
    with pytest.raises(ValueError, match="mature outcomes"):
        temporal_splits(fixture_data().assign(is_fraud=0))


def test_stale_records_are_not_made_current_by_retraining(tmp_path):
    raw = fixture_data()
    raw["created_at"] -= 365 * 86400
    raw["labelled_at"] -= 365 * 86400
    path = tmp_path / "stale.csv"
    raw.to_csv(path, index=False)
    with pytest.raises(ValueError, match="last 90 days"):
        read_payment_csv(path, "fixture-merchant")


def test_synthetic_fixture_can_never_be_marked_eligible(candidate):
    _, report = candidate
    assert report["data_origin"] == "synthetic_test_fixture"
    assert report["eligible_for_activation"] is False
    assert report["threshold"] is not None
    assert report["test_metrics"]["confusion_matrix"]
    with pytest.raises(ValueError, match="provenance"):
        validate_metadata(report)


def test_constant_predictions_fail_precision_recall_acceptance():
    assert choose_threshold(np.array([0] * 90 + [1] * 10), np.full(100, 0.1)) is None


def test_absent_bundle_is_honestly_untrained(tmp_path, monkeypatch):
    monkeypatch.setenv("PAYMENT_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("PAYMENT_MODEL_ENABLED", "true")
    model = load_payment_model()
    assert model.predict(features()) == {"status": "untrained", "reason": "payment_model_untrained"}
    assert model.info("fixture-merchant")["metrics"] is None
    assert model.info("fixture-merchant")["model_version"] is None


def test_scoped_predictions_never_fall_back_to_historical_model(candidate):
    model, metadata = candidate
    state = PaymentModel("ready", model, valid_test_metadata(candidate))
    result = state.predict(features())
    assert result["status"] == "ready" and 0 <= result["fraud_probability"] <= 1
    assert result["model_version"].startswith("payment-lr-")
    assert state.predict(features(merchant_id="another"))["status"] == "scope_mismatch"
    assert state.info("another")["metrics"] is None
    assert state.predict(features(method="upi"))["status"] == "unsupported_features"
    assert state.predict(features(amount_minor=1))["status"] == "unsupported_features"
    expired = deepcopy(metadata)
    expired["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    assert PaymentModel("ready", model, expired).predict(features())["status"] == "expired"


def test_invalid_probability_is_unavailable(candidate, monkeypatch):
    model, _ = candidate
    state = PaymentModel("ready", model, valid_test_metadata(candidate))
    monkeypatch.setattr(model, "predict_proba", lambda _: [[float("nan"), float("nan")]])
    assert state.predict(features()) == {"status": "invalid", "reason": "payment_model_invalid"}


def test_bundle_requires_digest_runtime_gates_and_explicit_activation(tmp_path, monkeypatch, candidate):
    model, _ = candidate
    metadata = valid_test_metadata(candidate)
    path = tmp_path / "model.joblib"
    joblib.dump(model, path)
    metadata["model_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    monkeypatch.setenv("PAYMENT_MODEL_DIR", str(tmp_path))
    monkeypatch.delenv("PAYMENT_MODEL_ENABLED", raising=False)
    assert load_payment_model().status == "disabled"
    monkeypatch.setenv("PAYMENT_MODEL_ENABLED", "true")
    assert load_payment_model().status == "ready"
    metadata["model_sha256"] = "incorrect"
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    monkeypatch.setattr(joblib, "load", lambda _: pytest.fail("Do not deserialize a mismatched bundle"))
    assert load_payment_model().status == "invalid"
    for change in ({"eligible_for_activation": False}, {"sklearn_version": "incompatible"}, {"threshold": float("nan")}):
        bad = valid_test_metadata(candidate)
        bad.update(change)
        with pytest.raises(ValueError):
            validate_metadata(bad)


def test_payment_endpoints_use_existing_key_and_report_untrained(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("ML_API_KEY", "fixture-shared-key")
    monkeypatch.setenv("PAYMENT_MODEL_DIR", str(tmp_path))
    headers = {"X-API-Key": "fixture-shared-key"}
    with TestClient(app) as client:
        assert client.get("/payment-model-info?merchant_id=fixture-merchant").status_code == 401
        assert client.post("/predict/payment", json=features().model_dump()).status_code == 401
        info = client.get("/payment-model-info?merchant_id=fixture-merchant", headers=headers)
        assert info.status_code == 200
        assert info.json()["status"] == "untrained" and info.json()["metrics"] is None
        result = client.post("/predict/payment", json=features().model_dump(), headers=headers)
        assert result.status_code == 200
        assert result.json() == {"status": "untrained", "reason": "payment_model_untrained"}
        assert client.get("/model-info", headers=headers).status_code == 200
