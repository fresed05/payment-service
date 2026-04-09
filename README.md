# Payment Service — Асинхронный сервис процессинга платежей

Микросервис для асинхронной обработки платежей. Принимает запросы на оплату, обрабатывает их через внешний платёжный шлюз (эмуляцию) и уведомляет клиента о результате через webhook.

## Стек технологий

- **API**: FastAPI + Pydantic v2
- **ORM**: SQLAlchemy 2.0 (асинхронный режим)
- **БД**: PostgreSQL
- **Брокер**: RabbitMQ (FastStream)
- **Миграции**: Alembic
- **Контейнеризация**: Docker + docker-compose

## Архитектура

```
┌─────────┐     POST /api/v1/payments     ┌──────────┐
│ Client  │ ─────────────────────────────► │   API    │
│         │ ◄───────────────────────────── │(FastAPI) │
└─────────┘         202 Accepted           └────┬─────┘
                                                │
                                     ┌──────────▼──────────┐
                                     │  DB (Payment+Outbox) │
                                     │  в одной транзакции  │
                                     └──────────┬───────────┘
                                                │
                                     ┌──────────▼──────────┐
                                     │  Outbox Publisher    │
                                     │  (poll → RabbitMQ)   │
                                     └──────────┬───────────┘
                                                │
                                     ┌──────────▼──────────┐
                                     │   RabbitMQ           │
                                     │  payments.new queue  │
                                     └──────────┬───────────┘
                                                │
                                     ┌──────────▼──────────┐
                                     │    Consumer          │
                                     │  (process → DB →     │
                                     │   webhook → ack/nack)│
                                     └─────────────────────┘
```

## Ключевые паттерны

### Outbox Pattern
Payment и Outbox запись создаются в одной DB транзакции. Фоновый процесс опрашивает неопубликованные записи и публикует в RabbitMQ. Гарантирует, что если коммит в БД прошёл — событие будет опубликовано.

### Идемпотентность
Уникальный constraint на `idempotency_key`. При повторном запросе с тем же ключом возвращается существующий платёж. Защита от параллельных запросов через перехват `IntegrityError`.

### Retry + Dead Letter Queue
- Consumer обрабатывает сообщение: эмулирует платёж (2-5 сек, 90% успех, 10% ошибка), обновляет статус в БД, отправляет webhook
- При ошибке обработки сообщение nack'ится и попадает в цепочку retry через DLX: `payments.new` → `retry.1` → `retry.2` → `dlq`
- После 3 попыток сообщение уходит в Dead Letter Queue (`payments.new.dlq`)
- Webhook retry: 3 попытки с экспоненциальной задержкой (1с, 2с)
- Consumer проверяет терминальное состояние — уже обработанные платежи пропускаются (защита от дублей outbox)

### Аутентификация
Статический API ключ в заголовке `X-API-Key` для всех эндпоинтов.

## Запуск

### 1. Клонирование и настройка

```bash
cd payment-service
cp .env.example .env
# При необходимости измените API_KEY
```

### 2. Запуск через Docker Compose

```bash
docker compose up -d --build
```

Сервисы:
- **API**: http://localhost:8000
- **RabbitMQ Management**: http://localhost:15672 (guest/guest)
- **PostgreSQL**: localhost:5432

### 3. Проверка здоровья

```bash
curl http://localhost:8000/health -H "X-API-Key: super-secret-api-key"
```

## API Endpoints

### Создание платежа

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "Content-Type: application/json" \
  -H "X-API-Key: super-secret-api-key" \
  -H "Idempotency-Key: unique-key-123" \
  -d '{
    "amount": "1500.00",
    "currency": "RUB",
    "description": "Оплата заказа #42",
    "metadata": {"order_id": 42, "user_id": "abc-123"},
    "webhook_url": "https://webhook.site/your-unique-url"
  }'
```

**Ответ (202 Accepted):**
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440000",
  "amount": "1500.00",
  "currency": "RUB",
  "description": "Оплата заказа #42",
  "metadata": {"order_id": 42, "user_id": "abc-123"},
  "status": "pending",
  "idempotency_key": "unique-key-123",
  "webhook_url": "https://webhook.site/your-unique-url",
  "created_at": "2025-01-01T12:00:00",
  "processed_at": null
}
```

### Получение платежа

```bash
curl http://localhost:8000/api/v1/payments/550e8400-e29b-41d4-a716-446655440000 \
  -H "X-API-Key: super-secret-api-key"
```

### Идемпотентность (повторный запрос)

```bash
# Тот же Idempotency-Key — вернёт тот же платёж
curl -X POST http://localhost:8000/api/v1/payments \
  -H "Content-Type: application/json" \
  -H "X-API-Key: super-secret-api-key" \
  -H "Idempotency-Key: unique-key-123" \
  -d '{
    "amount": "1500.00",
    "currency": "RUB",
    "description": "Оплата заказа #42",
    "webhook_url": "https://webhook.site/your-unique-url"
  }'
```

### Ошибка авторизации

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "Content-Type: application/json" \
  -H "X-API-Key: wrong-key" \
  -H "Idempotency-Key: test-key" \
  -d '{"amount": "100", "currency": "RUB", "description": "test", "webhook_url": "http://example.com"}'
```

**Ответ (401 Unauthorized):**
```json
{"detail": "Неверный API-ключ"}
```

## RabbitMQ Topology

| Resource | Name | Purpose |
|---|---|---|
| Exchange | `payments` (direct) | Основная очередь платежей |
| Queue | `payments.new` | Новые платежи |
| Queue | `payments.new.retry.1` | Retry #1 (TTL 1с) |
| Queue | `payments.new.retry.2` | Retry #2 (TTL 2с) |
| Queue | `payments.new.retry.2` | Retry #2 (последняя) |
| Exchange | `payments.dlx` (direct) | Dead letter exchange |
| Queue | `payments.new.dlq` | Мёртвая очередь (после 3 retry) |

Цепочка retry: `payments.new` → `retry.1` → `retry.2` → `dlq`

## Локальная разработка (без Docker)

```bash
# Миграции
cd migrations
alembic upgrade head

# API
cd api
uv sync
cd src
uvicorn main:app --reload

# Consumer (в отдельном терминале)
cd consumer
uv sync
cd src
python -m main
```

## Структура проекта

```
payment-service/
├── docker-compose.yml
├── migrations.Dockerfile
├── .env / .env.example
├── alembic.ini
├── api/
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── src/
│       ├── main.py              # FastAPI app, lifespan, outbox publisher
│       ├── config.py            # Настройки
│       ├── database.py          # Асинхронный движок, сессия
│       ├── models.py            # SQLAlchemy модели
│       ├── schemas.py           # Pydantic схемы
│       ├── dependencies.py      # API key auth
│       └── routers/
│           └── payments.py      # POST + GET эндпоинты
├── consumer/
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── src/
│       ├── main.py              # Consumer (FastStream)
│       ├── config.py            # Настройки
│       ├── database.py          # Асинхронный движок, сессия
│       ├── models.py            # SQLAlchemy модели
│       ├── handler.py           # Основной обработчик платежей
│       ├── payment_gateway.py   # Эмуляция шлюза (2-5с, 90/10)
│       └── webhook.py           # Webhook sender с retry
└── migrations/
    ├── env.py
    ├── script.py.mako
    └── versions/
        └── 001_initial.py
```
