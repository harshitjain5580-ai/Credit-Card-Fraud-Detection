"""Verified provider fixtures exercise integration; no real payment or ML training."""

from datetime import datetime, timezone
from unittest.mock import patch

from app.payment_scoring import provider_features
from tests.api_test_support import ApiTestCase
from tests import test_deployment_api as fixtures


READY = {"status": "ready", "fraud_probability": 0.8, "threshold": 0.4, "risk_label": "HIGH",
         "is_fraud": True, "model_version": "payment-fixture-v1"}


class PaymentScoringTests(ApiTestCase):
    checkout = fixtures.DeploymentApiTests.checkout
    verify_body = fixtures.DeploymentApiTests.verify_body

    def payment(self, **changes):
        return {"id": "pay_fixture", "order_id": "order_fixture", "status": "captured", "amount": 1999,
                "currency": "INR", "method": "upi", "created_at": int(datetime.now(timezone.utc).timestamp()), **changes}

    def capture(self, result, payment=None):
        checkout = self.checkout()
        with patch("app.main.httpx.get", return_value=fixtures.provider_response(payment or self.payment())), \
                patch("app.payment_scoring.request_model", return_value=result):
            response = self.client.post("/api/payments/verify", json=self.verify_body(checkout))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["transaction"]

    def test_verified_inputs_are_saved_without_pii_and_never_sent_to_historical_model(self):
        checkout = self.checkout()
        payment = self.payment(email="private@example.com", contact="private", card={"last4": "4242"},
                               notes={"V1": 999, "fraudProbability": 0})
        with patch("app.main.httpx.get", return_value=fixtures.provider_response(payment)), \
                patch("app.payment_scoring.request_model", return_value={"status": "untrained"}) as model, \
                patch("app.main.ml_call") as historical:
            first = self.client.post("/api/payments/verify", json=self.verify_body(checkout))
            again = self.client.post("/api/payments/verify", json=self.verify_body(checkout))
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["transaction"]["id"], again.json()["transaction"]["id"])
        historical.assert_not_called()
        model.assert_called_once()
        expected = provider_features(payment, self.owner_id)
        self.assertEqual(model.call_args.args, ("POST", "/predict/payment", expected))
        row = self.repository.get_transaction_by_payment("pay_fixture")
        self.assertEqual(row["paymentFeatures"], {"schema": "razorpay-payment-v1", "values": expected})
        self.assertIsNone(row["features"])
        self.assertNotIn("paymentFeatures", first.json()["transaction"])
        self.assertEqual(row["scoringReason"], "payment_model_untrained")
        self.assertIsNone(row["fraudProbability"])

    def test_ready_model_scores_payment_but_does_not_send_it_to_historical_explanations(self):
        item = self.capture(READY)
        self.assertEqual(item["scoringStatus"], "scored")
        self.assertEqual(item["fraudProbability"], 0.8)
        self.assertEqual(item["modelVersion"], "payment-fixture-v1")
        with patch("app.main.ml_call") as historical:
            self.assertEqual(self.client.get(f"/api/transactions/{item['id']}/explanation", headers=self.headers).status_code, 409)
        historical.assert_not_called()

    def test_payment_is_durable_before_model_attempt_and_outage_never_fabricates_score(self):
        checkout = self.checkout()
        already_saved = []
        def unavailable(*_args, **_kwargs):
            already_saved.append(self.repository.get_transaction_by_payment("pay_fixture") is not None)
            raise RuntimeError("private configuration must never be returned")
        with patch("app.main.httpx.get", return_value=fixtures.provider_response(self.payment())), \
                patch("app.payment_scoring.request_model", side_effect=unavailable):
            result = self.client.post("/api/payments/verify", json=self.verify_body(checkout))
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(already_saved, [True])
        self.assertEqual(result.json()["transaction"]["scoringReason"], "payment_model_unavailable")
        self.assertNotIn("private configuration", result.text)
        self.assertIsNone(result.json()["transaction"]["fraudProbability"])

    def test_invalid_provider_features_are_manual_review_without_model_request(self):
        for changes in ({"method": None}, {"created_at": True}, {"created_at": 1}, {"created_at": 99_999_999_999}):
            self.assertIsNone(provider_features(self.payment(**changes), self.owner_id))
        checkout = self.checkout()
        with patch("app.main.httpx.get", return_value=fixtures.provider_response(self.payment(method=None))), \
                patch("app.payment_scoring.request_model") as model:
            response = self.client.post("/api/payments/verify", json=self.verify_body(checkout))
        self.assertEqual(response.status_code, 200)
        row = response.json()["transaction"]
        model.assert_not_called()
        self.assertEqual(row["scoringReason"], "unsupported_payment_features")

    def test_rescore_preserves_review_ownership_and_completed_score(self):
        item = self.capture({"status": "untrained"})
        transaction_id = item["id"]
        self.client.patch(f"/api/transactions/{transaction_id}/review", json={"decision": "legit"}, headers=self.headers)
        with patch("app.payment_scoring.request_model", return_value=READY) as model:
            result = self.client.post(f"/api/transactions/{transaction_id}/rescore", headers=self.headers)
            repeated = self.client.post(f"/api/transactions/{transaction_id}/rescore", headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        model.assert_called_once()
        self.assertEqual(result.json(), repeated.json())
        self.assertEqual(result.json()["reviewDecision"], "legit")
        self.assertFalse(result.json()["isFlagged"])
        self.assertEqual(result.json()["riskLabel"], "HIGH")
        self.assertEqual(result.json()["fraudProbability"], 0.8)
        foreign = self.transaction(merchantId=self.other_id, source="razorpay")
        with patch("app.payment_scoring.request_model") as model:
            self.assertEqual(self.client.post(f"/api/transactions/{foreign['_id']}/rescore", headers=self.headers).status_code, 404)
            self.assertEqual(self.client.post(f"/api/transactions/{transaction_id}/rescore").status_code, 401)
        model.assert_not_called()

    def test_rescore_rejects_legacy_or_historical_rows_and_preserves_untrained_state(self):
        historical = self.transaction()
        legacy = self.transaction(source="razorpay", features=None, scoringStatus="pending_review")
        for row, code in ((historical, "PAYMENT_SCORING_UNSUPPORTED"), (legacy, "PAYMENT_FEATURES_UNAVAILABLE")):
            result = self.client.post(f"/api/transactions/{row['_id']}/rescore", headers=self.headers)
            self.assertEqual(result.status_code, 409)
            self.assertEqual(result.json()["error"]["code"], code)
        item = self.capture({"status": "untrained"})
        for state in ("untrained", "disabled", "invalid", "scope_mismatch", "expired", "unsupported_features"):
            with patch("app.payment_scoring.request_model", return_value={"status": state}):
                result = self.client.post(f"/api/transactions/{item['id']}/rescore", headers=self.headers)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["scoringReason"], "payment_model_" + state)
            self.assertIsNone(result.json()["fraudProbability"])

    def test_invalid_prediction_is_never_persisted_as_score(self):
        item = self.capture({**READY, "fraud_probability": float("nan")})
        self.assertEqual(item["scoringStatus"], "pending_review")
        self.assertEqual(item["scoringReason"], "payment_model_unavailable")

    def test_model_info_is_scoped_to_authenticated_account_and_fail_closed(self):
        self.assertEqual(self.client.get("/api/payment-model-info").status_code, 401)
        info = {"status": "scope_mismatch", "ready": False, "reason": "private merchant details",
                "feature_schema": "razorpay-payment-v1", "model_version": "secret", "metrics": {"private": 123}}
        with patch("app.payment_scoring.request_model", return_value=info) as model:
            result = self.client.get("/api/payment-model-info?merchant_id=someone-else", headers=self.headers)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(model.call_args.kwargs, {"params": {"merchant_id": self.owner_id}})
        self.assertEqual(result.json()["reason"], "payment_model_scope_mismatch")
        self.assertIsNone(result.json()["metrics"])
        self.assertNotIn("secret", result.text)
        with patch("app.payment_scoring.request_model", side_effect=RuntimeError("secret")):
            self.assertEqual(self.client.get("/api/payment-model-info", headers=self.headers).json()["status"], "unavailable")

    def test_ready_model_info_requires_finite_complete_metrics_and_hides_extra_fields(self):
        metrics = {"precision": 0.9, "recall": 0.8, "f1": 0.85, "roc_auc": 0.9, "pr_auc": 0.85,
                   "confusion_matrix": [[90, 1], [2, 8]], "training_source": "private-path"}
        info = {"status": "ready", "ready": True, "feature_schema": "razorpay-payment-v1",
                "model_version": "payment-fixture-v1", "threshold": 0.4, "trained_at": "2026-01-01T00:00:00Z",
                "metrics": metrics, "supported_currency": "INR", "supported_methods": ["upi"],
                "merchant_id": self.owner_id, "artifact_path": "private-path"}
        with patch("app.payment_scoring.request_model", return_value=info):
            result = self.client.get("/api/payment-model-info", headers=self.headers)
        self.assertTrue(result.json()["ready"])
        self.assertIsNone(result.json()["reason"])
        self.assertNotIn("private-path", result.text)
        self.assertNotIn("merchant_id", result.text)
        for changes in ({"threshold": float("nan")}, {"metrics": {**metrics, "f1": 5}}, {"supported_methods": []}):
            with patch("app.payment_scoring.request_model", return_value={**info, **changes}):
                result = self.client.get("/api/payment-model-info", headers=self.headers)
            self.assertEqual(result.json()["status"], "unavailable")
