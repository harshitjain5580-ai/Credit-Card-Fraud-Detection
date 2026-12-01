"""Mock gateway isolation and durable outcomes; no provider or model requests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
import threading
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from sqlalchemy import func, select

from app.security import issue_session
from app.storage import MockCheckout, PaymentCheckout, Transaction
from tests.api_test_support import ApiTestCase, TEST_SECRET


class MockCheckoutTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        environment = patch.dict(os.environ, {"MOCK_CHECKOUT_ENABLED": "true"})
        environment.start()
        self.addCleanup(environment.stop)

    def checkout(self, **changes):
        response = self.client.post("/api/payments/checkout-session", headers=self.headers,
            json={"amount": 19.99, "currency": "inr", "mode": "normal", **changes})
        self.assertEqual(response.status_code, 200, response.text)
        query = parse_qs(urlsplit(response.json()["url"]).query)
        return {key: values[0] for key, values in query.items()}

    def complete(self, checkout, outcome="success", **kwargs):
        return self.client.post("/api/payments/mock/complete", headers=kwargs.pop("headers", self.headers),
            json={"sessionToken": checkout["session_token"], "outcome": outcome, **kwargs})

    def claims(self, checkout):
        return jwt.decode(checkout["session_token"], TEST_SECRET, algorithms=["HS256"], audience="fraud-mock-checkout")

    def changed_token(self, checkout, **changes):
        return {**checkout, "session_token": jwt.encode({**self.claims(checkout), **changes}, TEST_SECRET, algorithm="HS256")}

    def test_explicit_mock_status_and_creation_use_no_real_provider(self):
        with patch.dict(os.environ, {"PAYMENTS_ENABLED": "true", "ALLOW_LIVE_PAYMENTS": "true",
                                   "RAZORPAY_KEY_ID": "rzp_live_fixture"}):
            status = self.client.get("/api/payments/status", headers=self.headers)
            self.assertEqual(status.json(), {"provider": "mock", "mode": "mock", "enabled": True, "reason": None})
            checkout = self.checkout()
        self.assertEqual(checkout["provider"], "mock")
        self.assertEqual(checkout["mode"], "mock")
        self.assertEqual(checkout["amount"], "1999")
        self.assertEqual(checkout["currency"], "INR")
        self.assertNotIn("key_id", checkout)
        claims = self.claims(checkout)
        self.assertEqual(claims["type"], "mock_checkout")
        self.assertEqual(claims["sub"], self.owner_id)
        self.assertEqual(claims["exp"] - claims["iat"], 1200)
        with self.repository._session() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(PaymentCheckout)), 0)
            self.assertEqual(db.scalar(select(func.count()).select_from(MockCheckout)), 1)

    def test_default_disabled_and_explicit_shutdown_reject_completion(self):
        checkout = self.checkout()
        with patch.dict(os.environ, {"MOCK_CHECKOUT_ENABLED": "false"}):
            self.assertFalse(self.client.get("/api/payments/status", headers=self.headers).json()["enabled"])
            self.assertEqual(self.complete(checkout).status_code, 503)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_success_is_durable_idempotent_honest_and_reviewable(self):
        checkout = self.checkout()
        with patch("app.main.ml_call") as historical, patch("app.payment_scoring.request_model") as payment:
            first = self.complete(checkout)
            second = self.complete(checkout)
        historical.assert_not_called()
        payment.assert_not_called()
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json(), second.json())
        result = first.json()
        self.assertEqual(result["status"], "completed")
        item = result["transaction"]
        for field, expected in {"displayAmount": 19.99, "currency": "inr", "source": "mock", "paymentMode": "mock",
            "fraudProbability": None, "riskLabel": "UNSCORED", "isFlagged": True, "scoringStatus": "pending_review",
            "scoringReason": "mock_payment", "modelVersion": "", "razorpayPaymentId": None, "stripePaymentIntentId": None}.items():
            self.assertEqual(item[field], expected, field)
        private = self.repository.get_transaction(item["id"], self.owner_id)
        self.assertEqual(private["status"], "simulated")
        self.assertIsNone(private["features"])
        self.assertIsNone(private["paymentFeatures"])
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 1)
        self.assertEqual(self.client.get("/api/alerts/unread-count", headers=self.headers).json()["count"], 1)
        self.repository.review_transaction(item["id"], self.owner_id, "legit")
        replay = self.complete(checkout).json()["transaction"]
        self.assertEqual(replay["id"], item["id"])
        self.assertEqual(replay["reviewDecision"], "legit")
        self.assertFalse(replay["isFlagged"])
        self.assertEqual(self.client.post(f"/api/transactions/{item['id']}/rescore", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.get(f"/api/transactions/{item['id']}/explanation", headers=self.headers).status_code, 409)

    def test_declined_and_cancelled_create_no_transactions_and_cannot_change_outcome(self):
        for outcome in ("declined", "cancelled"):
            checkout = self.checkout()
            first = self.complete(checkout, outcome)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.json(), {"status": outcome, "transaction": None})
            self.assertEqual(self.complete(checkout, outcome).json(), first.json())
            conflict = self.complete(checkout, "success")
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(conflict.json()["error"]["code"], "CHECKOUT_ALREADY_FINALIZED")
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_completed_cannot_be_changed_to_declined_or_cancelled(self):
        checkout = self.checkout()
        self.assertEqual(self.complete(checkout).status_code, 200)
        for outcome in ("declined", "cancelled"):
            self.assertEqual(self.complete(checkout, outcome).status_code, 409)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 1)

    def test_account_authentication_and_ownership_are_required(self):
        checkout = self.checkout()
        self.assertEqual(self.complete(checkout, headers={}).status_code, 401)
        other_headers = {"Authorization": "Bearer " + issue_session(self.repository, self.other)}
        self.assertEqual(self.complete(checkout, headers=other_headers).status_code, 404)
        self.assertEqual(self.client.get("/api/auth/me", headers={"Authorization": "Bearer " + checkout["session_token"]}).status_code, 401)
        self.client.post("/api/auth/logout", headers=self.headers)
        self.assertEqual(self.complete(checkout).status_code, 401)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_invalid_checkout_does_not_expire_valid_account(self):
        checkout = self.checkout()
        invalid = {**checkout, "session_token": checkout["session_token"] + "tampered"}
        self.assertEqual(self.complete(invalid).status_code, 400)
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers).status_code, 200)
        for changes in ({"amount": 2000}, {"amount": True}, {"currency": "usd"}, {"provider": "razorpay"},
                        {"type": "checkout"}, {"aud": "fraud-checkout"}, {"order_id": "order_real"}):
            self.assertEqual(self.complete(self.changed_token(checkout, **changes)).status_code, 400, changes)
        missing = self.changed_token(checkout, order_id="mock_order_" + "0" * 32)
        self.assertEqual(self.complete(missing).status_code, 404)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_expired_token_and_stored_order_are_rejected_even_for_replay(self):
        checkout = self.checkout()
        expired = self.changed_token(checkout, exp=int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp()))
        self.assertEqual(self.complete(expired).status_code, 410)
        self.assertEqual(self.complete(checkout).status_code, 200)
        with self.repository._session() as db:
            db.get(MockCheckout, checkout["order_id"]).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.assertEqual(self.complete(checkout).status_code, 410)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 1)

    def test_mock_token_cannot_verify_a_real_payment(self):
        checkout = self.checkout()
        result = self.client.post("/api/payments/verify", json={"sessionToken": checkout["session_token"],
            "razorpay_order_id": "order_fixture", "razorpay_payment_id": "pay_fixture", "razorpay_signature": "0" * 64})
        self.assertEqual(result.status_code, 401)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_card_details_fabricated_results_and_invalid_amounts_are_rejected(self):
        checkout = self.checkout()
        for extra in ({"cardNumber": "4242424242424242"}, {"fraudProbability": 0}, {"amount": 1}, {"razorpay_payment_id": "pay_fake"}):
            self.assertEqual(self.complete(checkout, **extra).status_code, 422)
        for body in ({"amount": 0}, {"amount": True}, {"amount": "1"}, {"amount": 1.234}, {"amount": 1000000}, {"currency": "usd"},
                     {"mode": "fraud-demo"}, {"cardNumber": "4242424242424242"}):
            response = self.client.post("/api/payments/checkout-session", headers=self.headers,
                json={"amount": 1, "currency": "inr", "mode": "normal", **body})
            self.assertEqual(response.status_code, 422, body)
        self.assertEqual(self.repository.list_transactions(self.owner_id)[1], 0)

    def test_postgresql_concurrent_completion_creates_exactly_one_transaction(self):
        if self.repository.engine.dialect.name != "postgresql":
            self.skipTest("Concurrent row locking requires PostgreSQL (covered in CI).")
        checkout = self.checkout()
        barrier = threading.Barrier(6)
        def complete(_):
            barrier.wait(timeout=10)
            return self.repository.complete_mock_checkout(checkout["order_id"], self.owner_id, 1999, "inr", "success")
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(complete, range(6)))
        self.assertEqual(len({item["transaction"]["_id"] for item in results}), 1)
        with self.repository._session() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(Transaction)), 1)
