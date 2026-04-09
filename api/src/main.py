import asyncio
import logging
from contextlib import asynccontextmanager

import aio_pika
from fastapi import Depends, FastAPI
from sqlalchemy import func, select, update

from config import settings
from database import async_session, engine
from dependencies import verify_api_key
from models import Base, Outbox
from routers import payments

logger = logging.getLogger(__name__)

rabbitmq_connection: aio_pika.Connection | None = None
rabbitmq_channel: aio_pika.Channel | None = None
payments_exchange: aio_pika.Exchange | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global rabbitmq_connection, rabbitmq_channel, payments_exchange

    # Создание таблиц БД при запуске
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Подключение к RabbitMQ
    rabbitmq_connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    rabbitmq_channel = await rabbitmq_connection.channel()
    await rabbitmq_channel.set_qos(prefetch_count=10)

    # Объявление exchange (очереди объявляет consumer)
    payments_exchange = await rabbitmq_channel.declare_exchange(
        "payments", aio_pika.ExchangeType.DIRECT, durable=True
    )

    # Запуск outbox-публиковщика
    outbox_task = asyncio.create_task(outbox_publisher())

    yield

    # Очистка ресурсов
    outbox_task.cancel()
    try:
        await outbox_task
    except asyncio.CancelledError:
        pass
    if rabbitmq_connection:
        await rabbitmq_connection.close()


async def outbox_publisher():
    """Фоновая задача: опрашивает неопубликованные записи outbox и публикует в RabbitMQ."""
    while True:
        try:
            async with async_session() as session:
                result = await session.execute(
                    select(Outbox).where(Outbox.published == False).limit(100)
                )
                records = result.scalars().all()

                for record in records:
                    try:
                        message = aio_pika.Message(
                            body=record.payload.encode(),
                            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                            headers={"event_type": record.event_type},
                        )
                        await payments_exchange.publish(
                            message, routing_key="payments.new"
                        )

                        await session.execute(
                            update(Outbox)
                            .where(Outbox.id == record.id)
                            .values(published=True, published_at=func.now())
                        )
                        await session.commit()
                        logger.info(f"Опубликовано событие outbox {record.id}")
                    except Exception:
                        logger.exception(
                            f"Не удалось опубликовать событие outbox {record.id}"
                        )

        except Exception:
            logger.exception("Ошибка outbox-публиковщика")

        await asyncio.sleep(settings.outbox_poll_interval)


app = FastAPI(
    title="Payment Service",
    description="Микросервис асинхронной обработки платежей",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(payments.router)


@app.get("/health")
async def health(_api_key=Depends(verify_api_key)):
    return {"status": "ok"}
