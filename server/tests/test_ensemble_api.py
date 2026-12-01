"""Ensemble contract checks using isolated accounts and a stubbed model service."""

from copy import deepcopy
from unittest.mock import patch

import httpx

from tests.api_test_support import ApiTestCase


FEATURES = {"Time": 1, **{f"V{i}": 0 for i in range(1, 29)}, "Amount": 19.99}
ENSEMBLE = {
    "fraud_probability": 0.15,
    "risk_label": "MEDIUM",
    "is_fraud": False,
    "threshold": 0.23956320851322158,
    "model_version": "xgboost-random-forest-ensemble-v1",
    "model_breakdown": [
        {"model": "xgboost", "model_version": "xgboost-v1", "fraud_probability": 0.2,
         "threshold": 0.07952085882425308, "is_fraud": True},
        {"model": "random_forest", "model_version": "random-forest-v1", "fraud_probability": 0.1,
         "threshold": 0.29292822656415335, "is_fraud": False},
    ],
    "models_agree": False,
}


class EnsembleApiTests(ApiTestCase):
    def batch(self, prediction, *, model="ensemble"):
        with patch("app.main.ml_call", return_value=[prediction]) as provider:
            response = self.client.post(
                "/api/predictions/batch",
                json={"model": model, "transactions": [FEATURES]},
                headers=self.headers,
            )
        return response, provider

    def test_combined_prediction_keeps_component_thresholds_and_does_not_save_rows(self):
        response, provider = self.batch(ENSEMBLE)
        self.assertEqual(response.status_code, 200, response.text)
        provider.assert_called_once_with("POST", "/predict/batch", [FEATURES], params={"model": "ensemble"})
        item = response.json()["items"][0]
        self.assertEqual(item, {
            "index": 0, "fraudProbability": 0.15, "riskLabel": "MEDIUM", "isFlagged": False,
            "threshold": ENSEMBLE["threshold"], "modelVersion": ENSEMBLE["model_version"],
            "modelBreakdown": [
                {"model": "xgboost", "modelVersion": "xgboost-v1", "fraudProbability": 0.2,
                 "threshold": ENSEMBLE["model_breakdown"][0]["threshold"], "isFlagged": True},
                {"model": "random_forest", "modelVersion": "random-forest-v1", "fraudProbability": 0.1,
                 "threshold": ENSEMBLE["model_breakdown"][1]["threshold"], "isFlagged": False},
            ],
            "modelsAgree": False,
        })
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_malformed_or_inconsistent_component_comparisons_fail_closed(self):
        cases = []
        for key, value in (
            ("model_breakdown", None), ("model_breakdown", []),
            ("model_breakdown", list(reversed(ENSEMBLE["model_breakdown"]))),
            ("models_agree", True), ("models_agree", 0), ("fraud_probability", 0.9),
            ("is_fraud", True), ("risk_label", "HIGH"),
        ):
            prediction = deepcopy(ENSEMBLE)
            prediction[key] = value
            cases.append((key + repr(value), prediction))
        for key, value in (
            ("model", "random_forest"), ("fraud_probability", -0.1),
            ("fraud_probability", True), ("fraud_probability", float("nan")),
            ("threshold", float("inf")), ("threshold", True),
            ("model_version", ""), ("is_fraud", "true"), ("is_fraud", False),
        ):
            prediction = deepcopy(ENSEMBLE)
            prediction["model_breakdown"][0][key] = value
            cases.append((key + repr(value), prediction))
        for name, prediction in cases:
            with self.subTest(name=name):
                response, _ = self.batch(prediction)
                self.assertEqual(response.status_code, 503, response.text)
                self.assertEqual(response.json()["error"]["code"], "ML_UNAVAILABLE")
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_component_unavailability_fails_without_single_model_fallback(self):
        with patch("app.main.ml_call", side_effect=RuntimeError("component unavailable")) as provider:
            response = self.client.post(
                "/api/predictions/batch", json={"model": "ensemble", "transactions": [FEATURES]},
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 503)
        provider.assert_called_once()

    def test_single_model_responses_keep_the_existing_public_shape(self):
        expected_keys = {"index", "fraudProbability", "riskLabel", "isFlagged", "threshold", "modelVersion"}
        for model in ("xgboost", "random_forest"):
            with self.subTest(model=model):
                response, provider = self.batch(ENSEMBLE, model=model)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(set(response.json()["items"][0]), expected_keys)
                self.assertEqual(provider.call_args.kwargs, {"params": {"model": model}})

    def test_ensemble_model_info_is_selected_explicitly_and_requires_sign_in(self):
        metadata = {"model_version": ENSEMBLE["model_version"], "threshold": ENSEMBLE["threshold"]}
        with patch("app.main.ml_call", return_value=metadata) as provider:
            anonymous = self.client.get("/api/model-info?model=ensemble")
            self.assertEqual(anonymous.status_code, 401)
            provider.assert_not_called()
            response = self.client.get("/api/model-info?model=ensemble", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), metadata)
        provider.assert_called_once_with("GET", "/model-info", params={"model": "ensemble"})

    def test_ensemble_batch_requires_sign_in_and_full_historical_features(self):
        body = {"model": "ensemble", "transactions": [FEATURES]}
        with patch("app.main.ml_call") as provider:
            self.assertEqual(self.client.post("/api/predictions/batch", json=body).status_code, 401)
            response = self.client.post(
                "/api/predictions/batch", json={"model": "ensemble", "transactions": [{"Amount": 19.99}]},
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 422)
            provider.assert_not_called()

    def test_ensemble_routes_use_the_real_model_client_before_the_stubbed_network(self):
        metadata = {"model_version": ENSEMBLE["model_version"], "threshold": ENSEMBLE["threshold"]}
        def model_response(method, url, **kwargs):
            self.assertEqual(kwargs["params"], {"model": "ensemble"})
            self.assertEqual(kwargs["headers"], {"X-API-Key": "test-only-model-key"})
            if method == "GET" and url == "http://model.invalid/model-info":
                result = metadata
            else:
                self.assertEqual((method, url), ("POST", "http://model.invalid/predict/batch"))
                self.assertEqual(kwargs["json"], [FEATURES])
                result = [ENSEMBLE]
            return httpx.Response(200, json=result, request=httpx.Request(method, url))

        # Keep both ml_call and request_model real: their selector guards must
        # be exercised before the one mocked boundary, the external HTTP call.
        with patch("app.ml_client.httpx.request", side_effect=model_response) as transport:
            info = self.client.get("/api/model-info?model=ensemble", headers=self.headers)
            self.assertEqual(info.status_code, 200, info.text)
            self.assertEqual(info.json(), metadata)
            response = self.client.post(
                "/api/predictions/batch", json={"model": "ensemble", "transactions": [FEATURES]},
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["items"][0]["fraudProbability"], 0.15)
            self.assertEqual(len(response.json()["items"][0]["modelBreakdown"]), 2)
            self.assertEqual(transport.call_count, 2)
