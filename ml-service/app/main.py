"""Serve historical model predictions and a separate optional payment scorer."""

from contextlib import asynccontextmanager
import hmac
import logging
import os
import threading
from time import perf_counter
from typing import Annotated, Literal

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from app.ensemble import load_ensemble_metadata, predict_components
from app.model_loader import (
    FEATURE_COLUMNS,
    ModelBundle,
    load_alternative_model_artifacts,
    load_model_artifacts,
    predict_probabilities,
)
from app.payment_features import PaymentFeatures
from app.payment_model import load_payment_model
from app.schemas import (
    ComponentPrediction,
    ExplanationResponse,
    FeatureImpact,
    ModelInfoResponse,
    PredictionResponse,
    TransactionFeatures,
)


logger = logging.getLogger("fraud_detection_api")
MAX_BATCH_SIZE = 100
HistoricalModelName = Literal["xgboost", "random_forest", "ensemble"]


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Load the default artifact once; optional models have independent readiness."""
    application.state.ready = False
    if (
        os.getenv("APP_ENV", "development").strip().lower() == "production"
        and not os.getenv("ML_API_KEY", "").strip()
    ):
        raise RuntimeError("ML_API_KEY must be non-empty in production.")
    model, threshold, metrics, model_version, threshold_settings = load_model_artifacts()
    application.state.model = model
    application.state.threshold = threshold
    application.state.metrics = metrics
    application.state.model_version = model_version
    application.state.threshold_settings = threshold_settings
    application.state.alternative_models = {}
    application.state.alternative_model_lock = threading.Lock()
    # Historical PCA features cannot describe provider payments. An untrained
    # payment scorer must not borrow the historical model or its reported metrics.
    application.state.payment_model = load_payment_model()
    application.state.ready = True
    logger.info("Loaded fraud model version %s", model_version)
    try:
        yield
    finally:
        application.state.ready = False


app = FastAPI(title="Fraud Detection ML Service", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("CLIENT_URL", "http://localhost:5173")],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = perf_counter()
    try:
        response = await call_next(request)
    except Exception as error:
        logger.error(
            "Request failed: %s %s (%s)",
            request.method,
            request.url.path,
            type(error).__name__,
        )
        raise
    logger.info(
        "%s %s returned %s in %.2f ms",
        request.method,
        request.url.path,
        response.status_code,
        (perf_counter() - started) * 1000,
    )
    return response


def verify_api_key(
    api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    """Authenticate the backend service, independently of dashboard user tokens."""
    expected_key = os.getenv("ML_API_KEY") or None
    if (
        os.getenv("APP_ENV", "development").strip().lower() == "production"
        and not (expected_key or "").strip()
    ):
        raise HTTPException(status_code=503, detail="ML service authentication is not configured.")
    if expected_key is not None and (
        api_key is None or not hmac.compare_digest(api_key, expected_key)
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def historical_risk_label(probability: float, threshold: float) -> Literal["LOW", "MEDIUM", "HIGH"]:
    """Keep single-row and batch labels aligned with the saved model threshold."""
    if probability >= threshold:
        return "HIGH"
    if probability >= threshold / 2:
        return "MEDIUM"
    return "LOW"


def make_prediction(
    features: TransactionFeatures,
    request: Request,
) -> PredictionResponse:
    if not getattr(request.app.state, "ready", False):
        raise HTTPException(status_code=503, detail="The model is not ready.")
    row = pd.DataFrame(
        [[getattr(features, column) for column in FEATURE_COLUMNS]],
        columns=FEATURE_COLUMNS,
    )
    try:
        probability = float(predict_probabilities(request.app.state.model, row)[0])
    except Exception:
        logger.exception("Model prediction failed validation")
        raise HTTPException(status_code=503, detail="The model could not produce a valid prediction.") from None
    threshold = request.app.state.threshold
    return PredictionResponse(
        fraud_probability=probability,
        risk_label=historical_risk_label(probability, threshold),
        is_fraud=probability >= threshold,
        threshold=threshold,
        model_version=request.app.state.model_version,
    )


def make_explanation(
    features: TransactionFeatures,
    request: Request,
) -> ExplanationResponse:
    """Return TreeSHAP impacts for XGBoost or exact coefficient impacts for logistic regression."""
    if not getattr(request.app.state, "ready", False):
        raise HTTPException(status_code=503, detail="The model is not ready.")
    model = request.app.state.model
    steps = getattr(model, "named_steps", {})
    classifier = steps.get("classifier")
    preprocessor = steps.get("preprocessing")
    if classifier is None or preprocessor is None:
        raise HTTPException(
            status_code=501,
            detail="This model does not support local feature explanations.",
        )

    row = pd.DataFrame(
        [[getattr(features, column) for column in FEATURE_COLUMNS]],
        columns=FEATURE_COLUMNS,
    )
    transformed = preprocessor.transform(row)
    feature_names = list(preprocessor.get_feature_names_out())
    if hasattr(classifier, "get_booster"):
        from xgboost import DMatrix

        contributions = classifier.get_booster().predict(
            DMatrix(transformed), pred_contribs=True
        )[0]
        baseline_log_odds = float(contributions[-1])
        feature_impacts = contributions[:-1]
        explanation_method = "tree_shap"
    elif hasattr(classifier, "coef_") and hasattr(classifier, "intercept_"):
        # For logistic regression, coefficient * transformed input is the exact
        # feature contribution to the fraud-class log-odds.
        feature_impacts = np.asarray(transformed)[0] * classifier.coef_[0]
        baseline_log_odds = float(classifier.intercept_[0])
        explanation_method = "linear_coefficients"
    else:
        raise HTTPException(
            status_code=501,
            detail="This model does not support local feature explanations.",
        )

    if (
        len(feature_impacts) != len(feature_names)
        or not np.isfinite(baseline_log_odds)
        or not np.isfinite(feature_impacts).all()
    ):
        raise HTTPException(
            status_code=503,
            detail="The model could not produce a complete explanation.",
        )

    impacts = [
        FeatureImpact(
            feature=name,
            value=float(getattr(features, name)),
            impact=float(impact),
            direction="increases_risk" if impact >= 0 else "decreases_risk",
        )
        for name, impact in zip(feature_names, feature_impacts, strict=True)
    ]
    top_factors = sorted(impacts, key=lambda item: abs(item.impact), reverse=True)[:5]
    prediction = make_prediction(features, request)
    return ExplanationResponse(
        fraud_probability=prediction.fraud_probability,
        threshold=prediction.threshold,
        model_version=prediction.model_version,
        method=explanation_method,
        baseline_log_odds=baseline_log_odds,
        top_factors=top_factors,
    )


@app.get("/health")
async def health(request: Request) -> dict[str, str | bool]:
    """Report historical model availability without exposing private model details."""
    if not getattr(request.app.state, "ready", False):
        raise HTTPException(status_code=503, detail="The model is not ready.")
    return {
        "status": "model_loaded",
        "model_loaded": hasattr(request.app.state, "model"),
        "model_version": getattr(request.app.state, "model_version", ""),
    }


@app.get(
    "/model-info",
    response_model=ModelInfoResponse,
    dependencies=[Depends(verify_api_key)],
)
async def model_info(
    request: Request,
    model: HistoricalModelName = Query(default="xgboost"),
) -> ModelInfoResponse:
    if model == "ensemble":
        _, _, info = await ensemble_components(request)
        return info
    _, threshold, metrics, model_version, threshold_settings = await historical_model(request, model)
    return ModelInfoResponse(
        model_version=model_version,
        threshold=threshold,
        min_precision=threshold_settings["min_precision"],
        trained_at=metrics["trained_at"],
        metrics={
            name: metrics[name]
            for name in (
                "precision",
                "recall",
                "f1",
                "roc_auc",
                "pr_auc",
                "confusion_matrix",
            )
        },
    )


@app.post(
    "/predict",
    response_model=PredictionResponse,
    response_model_exclude_none=True,
    dependencies=[Depends(verify_api_key)],
)
async def predict(
    features: TransactionFeatures,
    request: Request,
) -> PredictionResponse:
    return make_prediction(features, request)


@app.post(
    "/explain",
    response_model=ExplanationResponse,
    dependencies=[Depends(verify_api_key)],
)
async def explain(
    features: TransactionFeatures,
    request: Request,
) -> ExplanationResponse:
    return make_explanation(features, request)


@app.post(
    "/predict/batch",
    response_model=list[PredictionResponse],
    response_model_exclude_none=True,
    dependencies=[Depends(verify_api_key)],
)
async def predict_batch(
    transactions: Annotated[
        list[TransactionFeatures],
        Field(min_length=1, max_length=MAX_BATCH_SIZE),
    ],
    request: Request,
    model: HistoricalModelName = Query(default="xgboost"),
) -> list[PredictionResponse]:
    rows = pd.DataFrame(
        [transaction.model_dump() for transaction in transactions],
        columns=FEATURE_COLUMNS,
    )
    if model == "ensemble":
        xgboost, random_forest, info = await ensemble_components(request)
        try:
            xgboost_scores, forest_scores = await run_in_threadpool(
                predict_components, xgboost, random_forest, rows,
            )
        except Exception:
            raise HTTPException(status_code=503, detail="Both models must produce valid ensemble predictions.") from None
        results = []
        for xgboost_score, forest_score in zip(xgboost_scores, forest_scores, strict=True):
            breakdown = [
                ComponentPrediction(
                    model=name,
                    model_version=bundle[3],
                    fraud_probability=float(score),
                    threshold=bundle[1],
                    is_fraud=bool(score >= bundle[1]),
                )
                for name, score, bundle in (
                    ("xgboost", xgboost_score, xgboost),
                    ("random_forest", forest_score, random_forest),
                )
            ]
            # Fixed weights reproduce the previous validation-only comparison.
            # Disagreement is shown explicitly; it is not proof of fraud.
            probability = float((xgboost_score + forest_score) / 2)
            results.append(PredictionResponse(
                fraud_probability=probability,
                threshold=info.threshold,
                model_version=info.model_version,
                risk_label=historical_risk_label(probability, info.threshold),
                is_fraud=probability >= info.threshold,
                model_breakdown=breakdown,
                models_agree=breakdown[0].is_fraud == breakdown[1].is_fraud,
            ))
        return results

    estimator, threshold, _, version, _ = await historical_model(request, model)
    try:
        # One vectorized call avoids rebuilding a frame and invoking 128 trees
        # separately for every row. Keep CPU work off the async request loop.
        probabilities = await run_in_threadpool(predict_probabilities, estimator, rows)
    except Exception:
        raise HTTPException(status_code=503, detail="The model could not produce valid predictions.") from None
    return [
        PredictionResponse(
            fraud_probability=float(probability),
            threshold=threshold,
            model_version=version,
            risk_label=historical_risk_label(probability, threshold),
            is_fraud=bool(probability >= threshold),
        )
        for probability in probabilities
    ]


async def ensemble_components(request: Request):
    """Resolve both models and their compatible recorded comparison together."""
    xgboost = await historical_model(request, "xgboost")
    random_forest = await historical_model(request, "random_forest")
    try:
        info = await run_in_threadpool(load_ensemble_metadata, xgboost, random_forest)
    except Exception:
        raise HTTPException(status_code=503, detail="The ensemble evaluation does not match the available models.") from None
    return xgboost, random_forest, info


async def historical_model(request: Request, name: str) -> ModelBundle:
    """Select an artifact without changing the process-wide default model."""
    if not getattr(request.app.state, "ready", False):
        raise HTTPException(status_code=503, detail="The model is not ready.")
    state = request.app.state
    if name == "xgboost":
        return state.model, state.threshold, state.metrics, state.model_version, state.threshold_settings

    def load_once() -> ModelBundle:
        # RF is optional and loaded lazily; default XGBoost startup stays small.
        # The lock prevents simultaneous first requests from loading it twice.
        with state.alternative_model_lock:
            if name not in state.alternative_models:
                state.alternative_models[name] = load_alternative_model_artifacts(name)
            return state.alternative_models[name]

    try:
        return await run_in_threadpool(load_once)
    except Exception:
        raise HTTPException(status_code=503, detail="The selected historical model is unavailable.") from None


@app.get("/payment-model-info", dependencies=[Depends(verify_api_key)])
def payment_model_info(
    request: Request,
    merchant_id: str = Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict:
    return request.app.state.payment_model.info(merchant_id)


@app.post("/predict/payment", dependencies=[Depends(verify_api_key)])
def predict_payment(features: PaymentFeatures, request: Request) -> dict:
    # A known untrained/disabled model is a normal readiness result, not a
    # retryable 503 that could delay recording a captured payment.
    return request.app.state.payment_model.predict(features)
