import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from database import async_session
from models import Payment
from payment_gateway import PaymentGatewayError, process_payment
from webhook import send_webhook

logger = logging.getLogger(__name__)


async def handle_payment_message(body: dict) -> None:
    """
    Основной обработчик consumer. Выполняет всё:
    1. Обработка платежа через эмулированный шлюз
    2. Обновление статуса платежа в БД
    3. Отправка webhook-уведомления
    """
    payment_id = body.get("payment_id")
    amount = body.get("amount")
    currency = body.get("currency")
    webhook_url = body.get("webhook_url")

    logger.info(f"Обработка платежа {payment_id}")

    # Идемпотентность: пропустить, если платёж уже в терминальном состоянии
    async with async_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == uuid.UUID(payment_id))
        )
        payment = result.scalar_one_or_none()
        if not payment:
            logger.error(f"Платёж {payment_id} не найден в БД")
            raise ValueError(f"Платёж {payment_id} не найден")

        if payment.status in ("succeeded", "failed"):
            logger.info(
                f"Платёж {payment_id} уже в терминальном состоянии "
                f"({payment.status}), пропуск"
            )
            return

    # Шаг 1: Обработка платежа через шлюз
    try:
        await process_payment(payment_id, amount, currency)
        status = "succeeded"
    except PaymentGatewayError as e:
        logger.error(f"Платёж {payment_id} не прошёл обработку: {e}")
        raise  # nack -> цепочка retry

    # Шаг 2: Обновление статуса платежа в БД
    async with async_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == uuid.UUID(payment_id))
        )
        payment = result.scalar_one_or_none()
        if not payment:
            raise ValueError(f"Платёж {payment_id} не найден")

        payment.status = status
        processed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        payment.processed_at = processed_at
        await session.commit()

    logger.info(f"Статус платежа {payment_id} обновлён на {status}")

    # Шаг 3: Отправка webhook-уведомления
    webhook_payload = {
        "payment_id": payment_id,
        "status": status,
        "amount": amount,
        "currency": currency,
        "processed_at": processed_at.isoformat(),
    }

    webhook_success = await send_webhook(webhook_url, webhook_payload)
    if not webhook_success:
        logger.error(
            f"Не удалось отправить webhook для платежа {payment_id} после всех попыток"
        )
