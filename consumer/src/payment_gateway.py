import asyncio
import logging
import random

logger = logging.getLogger(__name__)


class PaymentGatewayError(Exception):
    """Ошибка эмулированного платёжного шлюза."""


async def process_payment(payment_id: str, amount: str, currency: str) -> bool:
    """
    Эмуляция обработки платежа через внешний шлюз.
    Занимает 2-5 секунд. 90% успех, 10% случайный сбой.
    """
    delay = random.uniform(2, 5)
    logger.info(
        f"Обработка платежа {payment_id} ({amount} {currency}), "
        f"эмулированная задержка: {delay:.1f}с"
    )
    await asyncio.sleep(delay)

    # 90% успех, 10% сбой
    if random.random() < 0.1:
        error_msg = random.choice(
            [
                "Таймаут шлюза",
                "Недостаточно средств",
                "Карта отклонена",
                "Ошибка сети",
                "Шлюз недоступен",
            ]
        )
        logger.warning(f"Платёж {payment_id} не прошёл: {error_msg}")
        raise PaymentGatewayError(error_msg)

    logger.info(f"Платёж {payment_id} успешно обработан")
    return True
