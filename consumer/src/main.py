import logging

from aio_pika import ExchangeType
from faststream import FastStream
from faststream.rabbit import RabbitBroker, RabbitExchange, RabbitQueue

from config import settings
from database import engine
from handler import handle_payment_message
from models import Base

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

broker = RabbitBroker(settings.rabbitmq_url)

# --- Топология RabbitMQ ---
# 3 попытки: original (payments.new) -> retry1 -> retry2 -> DLQ

main_exchange = RabbitExchange("payments", type=ExchangeType.DIRECT, durable=True)
dlx_exchange = RabbitExchange("payments.dlx", type=ExchangeType.DIRECT, durable=True)

# Попытка 1: основная очередь, при ошибке -> retry1
main_queue = RabbitQueue(
    "payments.new",
    durable=True,
    arguments={
        "x-dead-letter-exchange": "",
        "x-dead-letter-routing-key": "payments.new.retry.1",
    },
)

# Попытка 2: retry1, при ошибке -> retry2 (TTL 1с)
retry1_queue = RabbitQueue(
    "payments.new.retry.1",
    durable=True,
    arguments={
        "x-dead-letter-exchange": "",
        "x-dead-letter-routing-key": "payments.new.retry.2",
        "x-message-ttl": 1000,
    },
)

# Попытка 3: retry2 (последняя), при ошибке -> DLQ (TTL 2с)
retry2_queue = RabbitQueue(
    "payments.new.retry.2",
    durable=True,
    arguments={
        "x-dead-letter-exchange": "payments.dlx",
        "x-dead-letter-routing-key": "payment.failed",
        "x-message-ttl": 2000,
    },
)

# DLQ
dlq = RabbitQueue("payments.new.dlq", durable=True, routing_key="payment.failed")


async def process_payment_message(body: dict) -> None:
    """Общий обработчик для основной и retry-очередей."""
    payment_id = body.get("payment_id")
    logger.info(f"Получено сообщение для платежа {payment_id}")

    try:
        await handle_payment_message(body)
        logger.info(f"Платёж {payment_id} успешно обработан")
    except Exception as e:
        logger.error(f"Ошибка обработки платежа {payment_id}: {e}")
        raise  # nack -> цепочка retry/DLQ


@broker.subscriber(main_queue, exchange=main_exchange)
async def consume_payment(body: dict) -> None:
    await process_payment_message(body)


@broker.subscriber(retry1_queue)
async def retry1_handler(body: dict) -> None:
    await process_payment_message(body)


@broker.subscriber(retry2_queue)
async def retry2_handler(body: dict) -> None:
    await process_payment_message(body)


@broker.subscriber(dlq, exchange=dlx_exchange)
async def dlq_handler(body: dict) -> None:
    payment_id = body.get("payment_id")
    logger.error(
        f"Платёж {payment_id} отправлен в DLQ после исчерпания всех попыток"
    )


async def on_startup():
    """Создание таблиц БД при запуске."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Таблицы БД готовы")


async def on_shutdown():
    await broker.close()


app = FastStream(broker, on_startup=[on_startup], on_shutdown=[on_shutdown])
