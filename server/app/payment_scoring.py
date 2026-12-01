"""Payment-model boundary: verified provider fields only, no sample substitution."""

from datetime import datetime, timezone
import math
import re

from app.ml_client import request_model


FEATURE_SCHEMA = "razorpay-payment-v1"
MODEL_STATES = {"untrained", "disabled", "invalid", "scope_mismatch", "expired", "unsupported_features"}


def provider_features(payment: dict, merchant_id: str) -> dict | None:
    """Call only after the order, capture, amount and currency checks succeed."""
    amount, created = payment.get("amount"), payment.get("created_at")
    method, currency = payment.get("method"), payment.get("currency")
    if (type(amount) is not int or not 1 <= amount <= 10_000_000_000
            or type(created) is not int or not 1_483_228_800 <= created <= datetime.now(timezone.utc).timestamp() + 300
            or not isinstance(method, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,31}", method) is None
            or not isinstance(currency, str) or currency.upper() != "INR"):
        return None
    # Raw provider payloads may contain email, contact, card and bank data. Never
    # persist or forward them to the model, nor accept model inputs from checkout.
    return {"merchant_id": str(merchant_id), "amount_minor": amount,
            "currency": "INR", "method": method, "created_at": created}


def pending(reason: str) -> dict:
    return {"fraudProbability": None, "riskLabel": "UNSCORED", "isFlagged": True,
            "scoringStatus": "pending_review", "scoringReason": reason, "modelVersion": ""}


def payment_prediction(features: dict) -> dict:
    try:
        result = request_model("POST", "/predict/payment", features)
        if not isinstance(result, dict):
            raise ValueError("Invalid model response")
        state = result.get("status")
        if state in MODEL_STATES:
            return pending("payment_model_" + state)
        probability, threshold = result.get("fraud_probability"), result.get("threshold")
        risk, flagged, version = result.get("risk_label"), result.get("is_fraud"), result.get("model_version")
        if (state != "ready" or type(probability) not in (int, float) or not math.isfinite(probability)
                or not 0 <= probability <= 1 or type(threshold) not in (int, float)
                or not math.isfinite(threshold) or not 0 < threshold < 1
                or risk not in {"LOW", "MEDIUM", "HIGH"} or not isinstance(flagged, bool)
                or not isinstance(version, str) or not 1 <= len(version) <= 200
                or flagged != (probability >= threshold) or (risk == "HIGH") != flagged):
            raise ValueError("Invalid model response")
        return {"fraudProbability": float(probability), "riskLabel": risk, "isFlagged": flagged,
                "scoringStatus": "scored", "scoringReason": None, "modelVersion": version}
    except Exception:
        # Never turn model/configuration failure into a fabricated risk score.
        return pending("payment_model_unavailable")


def payment_model_info(merchant_id: str) -> dict:
    fallback = {"status": "unavailable", "ready": False, "reason": "payment_model_unavailable",
                "feature_schema": FEATURE_SCHEMA, "model_version": None, "threshold": None,
                "trained_at": None, "metrics": None, "supported_currency": "INR", "supported_methods": []}
    try:
        result = request_model("GET", "/payment-model-info", params={"merchant_id": str(merchant_id)})
        if not isinstance(result, dict) or result.get("status") not in MODEL_STATES | {"ready"}:
            return fallback
        if result.get("ready") is not (result["status"] == "ready") or result.get("feature_schema") != FEATURE_SCHEMA:
            return fallback
        # Whitelist the public contract. Do not expose a model's merchant ID,
        # artifact path, dataset hash or free-form exception/configuration text.
        info = {key: result.get(key) for key in fallback}
        info["reason"] = None if info["ready"] else "payment_model_" + info["status"]
        if info["ready"]:
            metrics, methods, threshold = info["metrics"], info["supported_methods"], info["threshold"]
            metric_names = ("precision", "recall", "f1", "roc_auc", "pr_auc")
            if (not isinstance(info["model_version"], str) or not 1 <= len(info["model_version"]) <= 200
                    or info["supported_currency"] != "INR" or type(threshold) not in (int, float)
                    or not math.isfinite(threshold) or not 0 < threshold < 1 or not isinstance(metrics, dict)
                    or any(type(metrics.get(key)) not in (int, float) or not math.isfinite(metrics[key])
                           or not 0 <= metrics[key] <= 1 for key in metric_names)
                    or not isinstance(methods, list) or not 1 <= len(methods) <= 100
                    or any(not isinstance(method, str) or re.fullmatch(r"[a-z][a-z0-9_]{0,31}", method) is None for method in methods)):
                return fallback
            matrix = metrics.get("confusion_matrix")
            if (not isinstance(matrix, list) or len(matrix) != 2
                    or any(not isinstance(row, list) or len(row) != 2 for row in matrix)
                    or any(type(count) is not int or count < 0 for row in matrix for count in row)):
                return fallback
            trained = datetime.fromisoformat(info["trained_at"])
            if trained.tzinfo is None or trained > datetime.now(timezone.utc):
                return fallback
            info["metrics"] = {key: metrics[key] for key in (*metric_names, "confusion_matrix")}
        else:
            for key in ("model_version", "threshold", "trained_at", "metrics"):
                info[key] = None
            info["supported_methods"] = []
        return info
    except Exception:
        return fallback
