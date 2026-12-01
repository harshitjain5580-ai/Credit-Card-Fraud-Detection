"""Pure conversions at the database/API and model/API boundaries.

Keep these helpers independent of requests and storage so every transaction
endpoint uses the same public shape and rejects malformed model responses.
"""

from datetime import timezone
import math


def serialize_transaction(item: dict) -> dict:
    """Expose only contract fields; internal features and account IDs stay private."""
    return {
        "id": str(item.get("_id", item.get("id"))),
        "createdAt": (
            item["createdAt"]
            .astimezone(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        ),
        "displayAmount": float(item["displayAmount"]),
        "currency": item["currency"],
        "source": item["source"],
        "fraudProbability": item.get("fraudProbability"),
        "riskLabel": item.get("riskLabel", "UNSCORED"),
        "isFlagged": bool(item.get("isFlagged", False)),
        "scoringStatus": item.get("scoringStatus", "pending_review"),
        "scoringReason": item.get("scoringReason"),
        "paymentMode": item.get("paymentMode"),
        "modelVersion": item.get("modelVersion", ""),
        "reviewDecision": item.get("reviewDecision"),
        "stripePaymentIntentId": item.get("stripePaymentIntentId"),
        "razorpayPaymentId": item.get("razorpayPaymentId"),
    }


def validate_prediction(result: dict) -> dict:
    """Reject invalid scores before they become saved or displayed predictions."""
    if not isinstance(result, dict):
        raise RuntimeError("The ML service returned an invalid score.")
    probability = result.get("fraud_probability")
    threshold = result.get("threshold")
    if (
        # bool is a subclass of int, but True/False are not valid numeric scores.
        type(probability) not in (int, float)
        or not math.isfinite(probability)
        or not 0 <= probability <= 1
        or result.get("risk_label") not in {"LOW", "MEDIUM", "HIGH"}
        or not isinstance(result.get("is_fraud"), bool)
        or type(threshold) not in (int, float)
        or not math.isfinite(threshold)
        or not 0 <= threshold <= 1
        or not isinstance(result.get("model_version"), str)
    ):
        raise RuntimeError("The ML service returned an invalid score.")
    return result


def ensemble_details(result: dict) -> dict:
    """Validate both model outputs before exposing an ensemble comparison.

    Only batch analysis calls this helper. Component predictions are never added
    to the stored Transaction contract or used to invent scores for payments.
    """
    components = result.get("model_breakdown")
    if not isinstance(components, list) or len(components) != 2:
        raise RuntimeError("The ML service returned an invalid ensemble.")

    breakdown = []
    for component, expected_model in zip(components, ("xgboost", "random_forest")):
        if not isinstance(component, dict):
            raise RuntimeError("The ML service returned an invalid ensemble.")
        probability = component.get("fraud_probability")
        threshold = component.get("threshold")
        version = component.get("model_version")
        flagged = component.get("is_fraud")
        if (
            component.get("model") != expected_model
            or type(probability) not in (int, float)
            or not math.isfinite(probability)
            or not 0 <= probability <= 1
            or type(threshold) not in (int, float)
            or not math.isfinite(threshold)
            or not 0 <= threshold <= 1
            or not isinstance(version, str) or not version.strip()
            or type(flagged) is not bool
            or flagged != (probability >= threshold)
        ):
            raise RuntimeError("The ML service returned an invalid ensemble.")
        breakdown.append({
            "model": expected_model,
            "modelVersion": version,
            "fraudProbability": float(probability),
            "threshold": float(threshold),
            "isFlagged": flagged,
        })

    mean_probability = sum(item["fraudProbability"] for item in breakdown) / 2
    models_agree = breakdown[0]["isFlagged"] == breakdown[1]["isFlagged"]
    risk_label = (
        "HIGH" if result["fraud_probability"] >= result["threshold"]
        else "MEDIUM" if result["fraud_probability"] >= result["threshold"] / 2
        else "LOW"
    )
    if (
        type(result.get("models_agree")) is not bool
        or result["models_agree"] != models_agree
        or not math.isclose(result["fraud_probability"], mean_probability, rel_tol=1e-9, abs_tol=1e-12)
        or result["is_fraud"] != (result["fraud_probability"] >= result["threshold"])
        or result["risk_label"] != risk_label
        or not result["model_version"].strip()
    ):
        raise RuntimeError("The ML service returned an inconsistent ensemble.")
    return {"modelBreakdown": breakdown, "modelsAgree": models_agree}
