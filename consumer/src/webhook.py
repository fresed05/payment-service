import asyncio
import logging

import httpx

from config import settings

logger = logging.getLogger(__name__)


async def send_webhook(webhook_url: str, payload: dict) -> bool:
    """
    Отправка webhook-уведомления с экспоненциальной задержкой.
    Повторы до WEBHOOK_MAX_RETRIES раз с задержками: 1с, 2с, 4с, ...
    """
    max_retries = settings.webhook_max_retries
    base_delay = settings.webhook_base_delay

    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    webhook_url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
                if response.status_code < 300:
                    logger.info(f"Webhook успешно отправлен на {webhook_url}")
                    return True
                else:
                    logger.warning(
                        f"Webhook вернул статус {response.status_code} "
                        f"для {webhook_url} (попытка {attempt + 1}/{max_retries + 1})"
                    )
        except httpx.RequestError as e:
            logger.warning(
                f"Запрос webhook не удался для {webhook_url}: {e} "
                f"(попытка {attempt + 1}/{max_retries + 1})"
            )

        if attempt < max_retries:
            delay = base_delay * (2**attempt)
            logger.info(f"Повтор webhook через {delay}с (попытка {attempt + 2})")
            await asyncio.sleep(delay)

    logger.error(f"Webhook не доставлен после {max_retries + 1} попыток: {webhook_url}")
    return False
