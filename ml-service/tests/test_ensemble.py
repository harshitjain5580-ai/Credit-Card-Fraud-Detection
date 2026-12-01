import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.ensemble as ensemble
import app.main as main
from app import model_loader
from app.schemas import ModelInfoResponse


def row():
    return {name: 0.0 for name in model_loader.FEATURE_COLUMNS}


class Scores:
    classes_ = np.array([0, 1])

    def __init__(self, values):
        self.values = np.asarray(values)
        self.calls = []

    def predict_proba(self, rows):
        self.calls.append(len(rows))
        values = self.values[:len(rows)]
        return np.column_stack((1 - values, values))


@pytest.fixture
def ensemble_client(monkeypatch):
    # Deliberately simple synthetic outputs isolate aggregation and disagreement.
    # They are test fixtures only, not alternative reported performance metrics.
    xgboost = Scores([0.1, 0.3, 0.01])
    forest = Scores([0.1, 0.3, 0.01])
    metadata = ModelInfoResponse(
        model_version=ensemble.ENSEMBLE_VERSION,
        threshold=ensemble.ENSEMBLE_THRESHOLD,
        min_precision=0.8,
        trained_at="2026-11-30T18:10:12.199509+00:00",
        metrics={
            "precision": 0.8, "recall": 0.8, "f1": 0.8,
            "roc_auc": 0.9, "pr_auc": 0.8,
            "confusion_matrix": [[8, 2], [2, 8]],
        },
    )
    metrics = {**metadata.metrics.model_dump(), "trained_at": metadata.trained_at}
    xgboost_bundle = (xgboost, 0.07952085882425308, metrics, "xgboost-v1", {"min_precision": 0.8})
    forest_bundle = (forest, 0.29292822656415335, metrics, "random-forest-v1", {"min_precision": 0.8})
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("ML_API_KEY", raising=False)
    monkeypatch.setattr(main, "load_model_artifacts", lambda: xgboost_bundle)
    monkeypatch.setattr(main, "load_alternative_model_artifacts", lambda _name: forest_bundle)
    monkeypatch.setattr(main, "load_ensemble_metadata", lambda *_: metadata)
    with TestClient(main.app) as client:
        yield client, xgboost, forest, metadata


def test_ensemble_combines_both_models_and_explains_disagreement(ensemble_client):
    client, xgboost, forest, _ = ensemble_client
    forest.values = np.array([0.2, 0.5, 0.01])
    response = client.post("/predict/batch?model=ensemble", json=[row(), row(), row()])
    assert response.status_code == 200
    results = response.json()
    assert [item["fraud_probability"] for item in results] == pytest.approx([0.15, 0.4, 0.01])
    assert [item["risk_label"] for item in results] == ["MEDIUM", "HIGH", "LOW"]
    assert [item["is_fraud"] for item in results] == [False, True, False]
    assert [item["models_agree"] for item in results] == [False, True, True]
    assert all(item["model_version"] == ensemble.ENSEMBLE_VERSION for item in results)
    assert all(item["threshold"] == ensemble.ENSEMBLE_THRESHOLD for item in results)
    breakdown = results[0]["model_breakdown"]
    assert [part["model"] for part in breakdown] == ["xgboost", "random_forest"]
    assert [part["model_version"] for part in breakdown] == ["xgboost-v1", "random-forest-v1"]
    assert [part["fraud_probability"] for part in breakdown] == [0.1, 0.2]
    assert [part["is_fraud"] for part in breakdown] == [True, False]
    assert xgboost.calls == [3] and forest.calls == [3]


def test_ensemble_threshold_is_inclusive(ensemble_client):
    client, xgboost, forest, _ = ensemble_client
    xgboost.values = forest.values = np.array([ensemble.ENSEMBLE_THRESHOLD])
    result = client.post("/predict/batch?model=ensemble", json=[row()]).json()[0]
    assert result["fraud_probability"] == ensemble.ENSEMBLE_THRESHOLD
    assert result["is_fraud"] is True
    assert result["risk_label"] == "HIGH"


def test_single_model_responses_keep_previous_json_shape(ensemble_client):
    client, _, _, _ = ensemble_client
    expected = {"fraud_probability", "risk_label", "is_fraud", "threshold", "model_version"}
    for model in ("xgboost", "random_forest"):
        result = client.post(f"/predict/batch?model={model}", json=[row()])
        assert result.status_code == 200
        assert set(result.json()[0]) == expected
    assert set(client.post("/predict", json=row()).json()) == expected
    assert client.get("/model-info").json()["model_version"] == "xgboost-v1"


def test_ensemble_model_info_uses_recorded_comparison_shape(ensemble_client):
    client, _, _, metadata = ensemble_client
    response = client.get("/model-info?model=ensemble")
    assert response.status_code == 200
    assert response.json() == metadata.model_dump()


@pytest.mark.parametrize("failure", ["missing_forest", "invalid_forest", "invalid_xgboost", "metadata"])
def test_ensemble_fails_closed_without_silent_single_model_fallback(ensemble_client, monkeypatch, failure):
    client, xgboost, forest, _ = ensemble_client

    def unavailable(*_):
        raise RuntimeError("Private failure details")

    if failure == "missing_forest":
        monkeypatch.setattr(main, "load_alternative_model_artifacts", unavailable)
    elif failure == "metadata":
        monkeypatch.setattr(main, "load_ensemble_metadata", unavailable)
    elif failure == "invalid_forest":
        forest.values = np.array([float("nan")])
    else:
        xgboost.values = np.array([float("nan")])
    response = client.post("/predict/batch?model=ensemble", json=[row()])
    assert response.status_code == 503
    assert "Private" not in response.text
    if failure in {"missing_forest", "metadata"}:
        assert xgboost.calls == [] and forest.calls == []
        assert client.get("/model-info?model=ensemble").status_code == 503
    assert client.get("/health").status_code == 200


@pytest.fixture(scope="module")
def actual_bundles():
    return model_loader.load_model_artifacts(), model_loader.load_alternative_model_artifacts("random_forest")


def test_committed_components_match_archived_comparison(actual_bundles):
    info = ensemble.load_ensemble_metadata(*actual_bundles)
    assert info.model_version == ensemble.ENSEMBLE_VERSION
    assert info.threshold == ensemble.ENSEMBLE_THRESHOLD
    assert info.metrics.confusion_matrix == [[56849, 14], [18, 81]]
    assert info.metrics.f1 == pytest.approx(0.8350515463917526)


def test_committed_ensemble_endpoint_matches_both_actual_model_predictions(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("ML_API_KEY", raising=False)
    with TestClient(main.app) as client:
        inputs = [row(), {**row(), "V1": 1.0, "Amount": 20.0}]
        xgboost = client.post("/predict/batch?model=xgboost", json=inputs)
        forest = client.post("/predict/batch?model=random_forest", json=inputs)
        combined = client.post("/predict/batch?model=ensemble", json=inputs)
        info = client.get("/model-info?model=ensemble")
        assert xgboost.status_code == forest.status_code == combined.status_code == info.status_code == 200
        for xgb, rf, result in zip(xgboost.json(), forest.json(), combined.json(), strict=True):
            assert result["fraud_probability"] == pytest.approx((xgb["fraud_probability"] + rf["fraud_probability"]) / 2)
            assert result["models_agree"] == (xgb["is_fraud"] == rf["is_fraud"])
            assert result["threshold"] == info.json()["threshold"]
            assert [item["fraud_probability"] for item in result["model_breakdown"]] == [xgb["fraud_probability"], rf["fraud_probability"]]


@pytest.mark.parametrize("change", ["version", "threshold", "metrics", "feature_order"])
def test_changed_component_cannot_claim_archived_ensemble_metrics(actual_bundles, change):
    xgboost, forest = actual_bundles
    changed = list(xgboost)
    if change == "version":
        changed[3] = "different-model-v2"
    elif change == "threshold":
        changed[1] = 0.5
    elif change == "metrics":
        changed[2] = {**changed[2], "f1": 1.0}
    else:
        changed[0] = Scores([0.2])
    with pytest.raises(ValueError, match="recorded ensemble"):
        ensemble.load_ensemble_metadata(tuple(changed), forest)


def test_changed_artifact_is_rejected_even_with_same_model_version(actual_bundles, tmp_path, monkeypatch):
    changed = tmp_path / "model.joblib"
    changed.write_bytes(b"different-estimator")
    monkeypatch.setattr(model_loader, "MODEL_PATH", changed)
    with pytest.raises(ValueError, match="recorded ensemble"):
        ensemble.load_ensemble_metadata(*actual_bundles)


def test_comparison_dataset_must_match_component_provenance(actual_bundles, tmp_path, monkeypatch):
    source = model_loader.ARTIFACTS_DIR
    comparison = json.loads((source / "random_forest_comparison.json").read_text())
    comparison["dataset_sha256"] = "unrelated-dataset"
    (tmp_path / "random_forest").mkdir()
    (tmp_path / "random_forest_comparison.json").write_text(json.dumps(comparison))
    (tmp_path / "random_forest/provenance.json").write_bytes((source / "random_forest/provenance.json").read_bytes())
    monkeypatch.setattr(model_loader, "ARTIFACTS_DIR", tmp_path)
    with pytest.raises(ValueError, match="comparison is incompatible"):
        ensemble.load_ensemble_metadata(*actual_bundles)
