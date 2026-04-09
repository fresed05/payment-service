from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PaymentCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    amount: Decimal = Field(..., gt=0, decimal_places=2)
    currency: str = Field(..., pattern="^(RUB|USD|EUR)$")
    description: str = Field(..., min_length=1, max_length=500)
    metadata: dict[str, Any] | None = None
    webhook_url: str = Field(..., min_length=1, max_length=2048)


class PaymentResponse(BaseModel):
    id: UUID
    amount: Decimal
    currency: str
    description: str
    metadata: dict[str, Any] | None
    status: str
    idempotency_key: str
    webhook_url: str
    created_at: datetime
    processed_at: datetime | None

    @classmethod
    def from_orm(cls, payment) -> "PaymentResponse":
        """Создание response из SQLAlchemy модели с маппингом payment_metadata."""
        return cls(
            id=payment.id,
            amount=payment.amount,
            currency=payment.currency,
            description=payment.description,
            metadata=payment.payment_metadata,
            status=payment.status,
            idempotency_key=payment.idempotency_key,
            webhook_url=payment.webhook_url,
            created_at=payment.created_at,
            processed_at=payment.processed_at,
        )
