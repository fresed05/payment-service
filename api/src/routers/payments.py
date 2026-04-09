import json
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_session
from dependencies import verify_api_key
from models import Outbox, Payment
from schemas import PaymentCreate, PaymentResponse

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PaymentResponse,
)
async def create_payment(
    body: PaymentCreate,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_session),
    _api_key=Depends(verify_api_key),
):
    # Проверка существующего платежа с тем же ключом идемпотентности
    existing = await session.execute(
        select(Payment).where(Payment.idempotency_key == idempotency_key)
    )
    existing_payment = existing.scalar_one_or_none()
    if existing_payment:
        return PaymentResponse.from_orm(existing_payment)

    # Создание платежа
    payment = Payment(
        id=uuid.uuid4(),
        amount=body.amount,
        currency=body.currency,
        description=body.description,
        payment_metadata=body.metadata,
        status="pending",
        idempotency_key=idempotency_key,
        webhook_url=body.webhook_url,
    )
    session.add(payment)

    # Создание записи outbox (в той же транзакции)
    outbox = Outbox(
        id=uuid.uuid4(),
        event_type="payment.created",
        payload=json.dumps(
            {
                "payment_id": str(payment.id),
                "amount": str(body.amount),
                "currency": body.currency,
                "description": body.description,
                "webhook_url": body.webhook_url,
            }
        ),
        published=False,
    )
    session.add(outbox)

    try:
        await session.commit()
    except IntegrityError:
        # Параллельный запрос с тем же ключом идемпотентности — вернуть существующий
        await session.rollback()
        result = await session.execute(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        payment = result.scalar_one()
        return PaymentResponse.from_orm(payment)

    await session.refresh(payment)

    return PaymentResponse.from_orm(payment)


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
)
async def get_payment(
    payment_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _api_key=Depends(verify_api_key),
):
    result = await session.execute(select(Payment).where(Payment.id == payment_id))
    payment = result.scalar_one_or_none()
    if not payment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Платёж не найден",
        )
    return PaymentResponse.from_orm(payment)
