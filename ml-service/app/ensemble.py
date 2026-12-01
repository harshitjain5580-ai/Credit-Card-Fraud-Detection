"""Opt-in reproduction of the recorded, fixed 50:50 historical comparison."""

from datetime import datetime
import hashlib
import json

from app import model_loader
from app.model_loader import ModelBundle, predict_probabilities
from app.schemas import ModelInfoResponse, ModelMetrics


ENSEMBLE_VERSION = "xgboost-random-forest-ensemble-v1"
ENSEMBLE_THRESHOLD = 0.23956320851322158
COMPONENT_VERSIONS = ("xgboost-v1", "random-forest-v1")
DATASET_DIGEST = "76274b691b16a6c49d3f159c883398e03ccd6d1ee12d9d8ee38f4b4b98551a89"
# These artifacts are the actual estimators used in the archived comparison.
# Replacing either estimator requires a new evaluation before serving this option.
COMPONENT_DIGESTS = (
    "af1d8bbdf3a5d2d9e8339a68330759bb6039472b0c80ee5040720770aa2b03ba",
    "8ff8d94d7fea9676c4290f5224b5ea1ef4b1532186ad079521009759d2ef8601",
)


def load_ensemble_metadata(xgboost: ModelBundle, random_forest: ModelBundle) -> ModelInfoResponse:
    """Bind archived metrics to the current component artifacts, not just names."""
    directory = model_loader.ARTIFACTS_DIR
    comparison = json.loads((directory / "random_forest_comparison.json").read_text(encoding="utf-8"))
    provenance = json.loads((directory / "random_forest/provenance.json").read_text(encoding="utf-8"))
    if (
        comparison.get("default_model") != "xgboost"
        or comparison.get("threshold_selection") != "validation only; precision floor 0.80"
        or comparison.get("ensemble") != "Fixed 50:50 average, evaluated only; not deployed"
        or comparison.get("dataset_sha256") != DATASET_DIGEST
        or comparison.get("dataset_sha256") != provenance.get("dataset_sha256")
        or provenance.get("features") != model_loader.FEATURE_COLUMNS
    ):
        raise ValueError("The historical ensemble comparison is incompatible.")

    component_paths = (model_loader.MODEL_PATH, directory / "random_forest/model.joblib")
    for name, bundle, path, expected_version, digest in zip(
        ("xgboost", "random_forest"),
        (xgboost, random_forest),
        component_paths,
        COMPONENT_VERSIONS,
        COMPONENT_DIGESTS,
        strict=True,
    ):
        estimator, threshold, metrics, version, settings = bundle
        if (
            version != expected_version
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
            or list(getattr(estimator, "feature_names_in_", [])) != model_loader.FEATURE_COLUMNS
            or threshold != comparison["thresholds"][name]
            or settings.get("min_precision") != 0.8
            or ModelMetrics.model_validate(metrics) != ModelMetrics.model_validate(comparison["test"][name])
        ):
            raise ValueError("A model no longer matches the recorded ensemble comparison.")

    threshold = comparison["thresholds"]["equal_weight_ensemble"]
    evaluated_at = comparison["evaluated_at"]
    if type(threshold) not in (int, float) or threshold != ENSEMBLE_THRESHOLD:
        raise ValueError("The ensemble threshold no longer matches its evaluation.")
    if datetime.fromisoformat(evaluated_at).tzinfo is None:
        raise ValueError("The ensemble evaluation timestamp must include a timezone.")
    return ModelInfoResponse(
        model_version=ENSEMBLE_VERSION,
        threshold=threshold,
        min_precision=0.8,
        # This fixed combiner has no separate fit; the contract uses trained_at
        # for the archived evaluation timestamp. It is not a new training claim.
        trained_at=evaluated_at,
        metrics=ModelMetrics.model_validate(comparison["test"]["equal_weight_ensemble"]),
    )


def predict_components(xgboost: ModelBundle, random_forest: ModelBundle, rows):
    """Require both valid model outputs; never silently substitute one model."""
    return (
        predict_probabilities(xgboost[0], rows),
        predict_probabilities(random_forest[0], rows),
    )
