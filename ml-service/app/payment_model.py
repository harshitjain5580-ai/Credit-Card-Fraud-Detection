"""Optional, explicitly activated merchant-scoped model. No sample fallback."""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import hashlib
import json
import logging
import os
from pathlib import Path
import warnings

import joblib
import pandas as pd
from sklearn.exceptions import InconsistentVersionWarning
import sklearn

from app.model_loader import predict_probabilities
from app.payment_features import FEATURE_SCHEMA, PaymentFeatures, feature_frame
from app.schemas import ModelMetrics


logger = logging.getLogger("fraud_detection_api")
DEFAULT_DIRECTORY = Path(__file__).resolve().parents[1] / "private-payment-model"
STATUSES = {"untrained", "disabled", "invalid", "scope_mismatch", "expired", "ready", "unsupported_features"}


@dataclass
class PaymentModel:
    status: str = "untrained"
    model: object | None = None
    metadata: dict | None = None

    def status_for(self, merchant_id: str) -> str:
        if self.metadata and merchant_id != self.metadata["merchant_id"]:
            return "scope_mismatch"
        if self.metadata and datetime.now(timezone.utc) >= datetime.fromisoformat(self.metadata["expires_at"]):
            return "expired"
        return self.status

    def info(self, merchant_id: str) -> dict:
        status = self.status_for(merchant_id)
        # Do not reveal another merchant's dataset metrics or supported features.
        metadata = self.metadata if status not in {"invalid", "scope_mismatch"} else None
        return {
            "status": status, "ready": status == "ready", "reason": "payment_model_" + status,
            "feature_schema": FEATURE_SCHEMA,
            "model_version": metadata["model_version"] if metadata else None,
            "trained_at": metadata["trained_at"] if metadata else None,
            "threshold": metadata["threshold"] if metadata else None,
            "metrics": metadata["test_metrics"] if metadata else None,
            "supported_currency": "INR",
            "supported_methods": metadata["supported_methods"] if metadata else [],
        }

    def predict(self, features: PaymentFeatures) -> dict:
        status = self.status_for(features.merchant_id)
        if status != "ready":
            return {"status": status, "reason": "payment_model_" + status}
        metadata = self.metadata
        if (features.method not in metadata["supported_methods"] or
                not metadata["amount_minor_min"] <= features.amount_minor <= metadata["amount_minor_max"]):
            return {"status": "unsupported_features", "reason": "payment_model_unsupported_features"}
        try:
            row = feature_frame(pd.DataFrame([features.model_dump()]))
            probability = float(predict_probabilities(self.model, row)[0])
        except Exception:
            # No raw payment fields or estimator exceptions enter logs/responses.
            logger.error("Payment model could not produce a valid probability.")
            return {"status": "invalid", "reason": "payment_model_invalid"}
        threshold = metadata["threshold"]
        return {
            "status": "ready", "fraud_probability": probability,
            "risk_label": "HIGH" if probability >= threshold else "MEDIUM" if probability >= threshold / 2 else "LOW",
            "is_fraud": probability >= threshold, "threshold": threshold,
            "model_version": metadata["model_version"],
        }


def validate_metadata(metadata: dict) -> None:
    if (metadata.get("feature_schema") != FEATURE_SCHEMA or metadata.get("data_origin") != "real_provider_payments"
            or metadata.get("eligible_for_activation") is not True or metadata.get("currency") != "INR"
            or metadata.get("sklearn_version") != sklearn.__version__):
        raise ValueError("Unsupported payment model provenance or runtime.")
    # Reuse request validation for merchant scope and feature-domain bounds.
    trained = datetime.fromisoformat(metadata["trained_at"])
    expires = datetime.fromisoformat(metadata["expires_at"])
    if (trained.tzinfo is None or expires.tzinfo is None or trained > datetime.now(timezone.utc) + timedelta(minutes=5)
            or not trained < expires <= trained + timedelta(days=90)):
        raise ValueError("Invalid model lifetime.")
    methods = metadata["supported_methods"]
    if not isinstance(methods, list) or not 1 <= len(methods) <= 32 or len(set(methods)) != len(methods):
        raise ValueError("Invalid supported methods.")
    for method in methods:
        for bound in ("amount_minor_min", "amount_minor_max"):
            PaymentFeatures(merchant_id=metadata["merchant_id"], amount_minor=metadata[bound], currency="INR",
                            method=method, created_at=int(trained.timestamp()))
    if metadata["amount_minor_min"] > metadata["amount_minor_max"]:
        raise ValueError("Invalid amount domain.")
    if not isinstance(metadata.get("model_version"), str) or not metadata["model_version"].startswith("payment-lr-"):
        raise ValueError("Invalid payment version.")
    if type(metadata.get("threshold")) not in {int, float} or not 0 < metadata["threshold"] < 1:
        raise ValueError("Invalid payment threshold.")
    for stage in ("validation_metrics", "test_metrics"):
        metrics = ModelMetrics.model_validate(metadata[stage])
        # Hard floors cannot be lowered by editing a training CLI parameter.
        if metrics.precision < 0.8 or metrics.recall < 0.5 or metrics.pr_auc <= metadata["split_summary"][stage.split('_')[0]]["fraud_rate"]:
            raise ValueError("Payment model does not pass acceptance floors.")
    for stage in ("train", "calibration", "validation", "test"):
        summary = metadata["split_summary"][stage]
        if type(summary["fraud"]) is not int or type(summary["legitimate"]) is not int or min(summary["fraud"], summary["legitimate"]) < 20:
            raise ValueError("Insufficient labelled outcomes in a time split.")
        if (type(summary.get("fraud_rate")) not in {int, float} or not 0 < summary["fraud_rate"] < 1
                or type(summary.get("first_created_at")) is not int or type(summary.get("last_created_at")) is not int
                or not 1483228800 <= summary["first_created_at"] <= summary["last_created_at"] <= int(trained.timestamp())):
            raise ValueError("Invalid time-split metadata.")
    for earlier, later in (("train", "calibration"), ("calibration", "validation"), ("validation", "test")):
        if metadata["split_summary"][earlier]["last_created_at"] >= metadata["split_summary"][later]["first_created_at"]:
            raise ValueError("Overlapping payment evaluation periods.")
    data_end = datetime.fromtimestamp(metadata["split_summary"]["test"]["last_created_at"], timezone.utc)
    if expires > data_end + timedelta(days=90):
        raise ValueError("Artifact lifetime cannot extend stale data.")
    if sum(metadata["split_summary"][stage]["fraud"] + metadata["split_summary"][stage]["legitimate"] for stage in ("train", "calibration", "validation", "test")) < 1000:
        raise ValueError("Insufficient training records.")


def load_payment_model() -> PaymentModel:
    directory = Path(os.getenv("PAYMENT_MODEL_DIR", str(DEFAULT_DIRECTORY)))
    manifest_path, model_path = directory / "manifest.json", directory / "model.joblib"
    if not manifest_path.exists() and not model_path.exists():
        return PaymentModel()
    try:
        # Artifacts are operator-installed only. Never load pickle uploads or URLs.
        if manifest_path.stat().st_size > 128_000 or model_path.stat().st_size > 25_000_000:
            raise ValueError("Oversized payment model artifact.")
        metadata = json.loads(manifest_path.read_text(encoding="utf-8"))
        validate_metadata(metadata)
        if hashlib.sha256(model_path.read_bytes()).hexdigest() != metadata["model_sha256"]:
            raise ValueError("Payment model digest mismatch.")
        state = PaymentModel("disabled", metadata=metadata)
        if os.getenv("PAYMENT_MODEL_ENABLED", "false") != "true":
            return state
        if state.status_for(metadata["merchant_id"]) == "expired":
            return state
        with warnings.catch_warnings():
            warnings.simplefilter("error", InconsistentVersionWarning)
            model = joblib.load(model_path)
        state = PaymentModel("ready", model=model, metadata=metadata)
        probe = PaymentFeatures(merchant_id=metadata["merchant_id"], amount_minor=metadata["amount_minor_min"],
                                currency="INR", method=metadata["supported_methods"][0], created_at=int(datetime.now(timezone.utc).timestamp()))
        if state.predict(probe)["status"] != "ready":
            raise ValueError("Payment prediction readiness check failed.")
        return state
    except Exception:
        logger.error("Payment model rejected; historical dataset scoring remains available.")
        return PaymentModel("invalid")
