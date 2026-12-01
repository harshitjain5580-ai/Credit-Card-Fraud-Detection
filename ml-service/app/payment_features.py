"""The small, versioned feature space supplied by a verified payment provider."""

from datetime import datetime, timezone
import math
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator


FEATURE_SCHEMA = "razorpay-payment-v1"
INPUT_COLUMNS = ["amount_minor", "currency", "method", "created_at"]
NUMERIC_COLUMNS = ["log_amount_inr", "hour_sin", "hour_cos", "weekday_sin", "weekday_cos"]
MODEL_COLUMNS = [*NUMERIC_COLUMNS, "method"]
MAX_AMOUNT_MINOR = 10_000_000_000


class PaymentFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    amount_minor: int = Field(strict=True, ge=1, le=MAX_AMOUNT_MINOR)
    currency: Literal["INR"]
    method: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    created_at: int = Field(strict=True, ge=1483228800, le=4102444800)

    @field_validator("created_at")
    @classmethod
    def reject_future_payment(cls, value):
        if value > int(datetime.now(timezone.utc).timestamp()) + 300:
            raise ValueError("Payment time cannot be in the future.")
        return value


def feature_frame(rows: pd.DataFrame) -> pd.DataFrame:
    """Never include IDs, labels, capture outcomes, reviews or payment mode."""
    moments = pd.to_datetime(rows["created_at"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
    hours = moments.dt.hour + moments.dt.minute / 60
    weekdays = moments.dt.dayofweek
    return pd.DataFrame({
        "log_amount_inr": rows["amount_minor"].map(lambda amount: math.log1p(amount / 100)),
        "hour_sin": (hours * (2 * math.pi / 24)).map(math.sin),
        "hour_cos": (hours * (2 * math.pi / 24)).map(math.cos),
        "weekday_sin": (weekdays * (2 * math.pi / 7)).map(math.sin),
        "weekday_cos": (weekdays * (2 * math.pi / 7)).map(math.cos),
        "method": rows["method"],
    }, index=rows.index)[MODEL_COLUMNS]
