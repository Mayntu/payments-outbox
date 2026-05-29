# Payment Service

Асинхронный микросервис обработки платежей на FastAPI + PostgreSQL + RabbitMQ.  
Реализует паттерн Transactional Outbox для гарантированной доставки событий.

---

## Архитектура

```
POST /api/v1/payments
        │
        ▼
┌───────────────────┐   одна транзакция   ┌──────────────────────┐
│   PaymentService  │────────────────────►│  PostgreSQL          │
│                   │   Payment +         │  payments            │
│   Unit of Work    │   OutboxEvent       │  outbox_events       │
└───────────────────┘                     └──────────┬───────────┘
                                                     │
                                          ┌──────────▼───────────┐
                                          │  OutboxRelay         │
                                          │  (каждые 2 сек)      │
                                          │  SELECT + publish    │
                                          └──────────┬───────────┘
                                                     │
                                          ┌──────────▼───────────┐
                                          │  RabbitMQ            │
                                          │  exchange: payments   │
                                          │  queue: payments.new  │
                                          └──────────┬───────────┘
                                                     │
                                          ┌──────────▼───────────┐
                                          │  Consumer            │
                                          │  (FastStream)        │
                                          │  gateway + webhook   │
                                          └──────────┬───────────┘
                                                     │ ошибка x3
                                          ┌──────────▼───────────┐
                                          │  payments.dead (DLQ) │
                                          └──────────────────────┘
```

**Как это работает:**

1. API создаёт `Payment` и `OutboxEvent` **в одной транзакции** — данные не потеряются даже при падении процесса.
2. `OutboxRelay` каждые 2 секунды читает неопубликованные события и отправляет их в RabbitMQ.
3. Consumer получает сообщение, эмулирует платёжный шлюз (2–5 сек, 90% успех), обновляет статус и зовёт webhook.
4. При ошибках — 3 попытки с задержками 1s → 2s → 4s, потом сообщение уходит в DLQ.

---

## Стек

| Слой | Технология |
|------|-----------|
| API | FastAPI + Pydantic v2 |
| БД | PostgreSQL 16 + SQLAlchemy 2.0 (asyncpg) |
| Миграции | Alembic |
| Брокер | RabbitMQ 3.13 + FastStream |
| Логирование | structlog (JSON / консоль) |
| Контейнеры | Docker + Compose |

---

## Структура файлов

```
payment-service/
├── app/                        # исходный код
├── tests/
│   └── unit/                   # unit-тесты (без БД и брокера)
├── docker/
│   ├── api.Dockerfile
│   └── worker.Dockerfile
├── alembic/                    # миграции
├── docker-compose.yml          # прод: всё в Docker
├── docker-compose.dev.yml      # дев: только инфраструктура
├── Makefile                    # удобные команды
├── requirements.txt            # прод-зависимости
├── requirements-test.txt       # тест/линтер зависимости
├── test.sh                     # e2e тест-скрипт
└── .env.example                # шаблон конфига
```

---

## Запуск на проде (Docker Compose)

Поднимает всё одной командой: PostgreSQL, RabbitMQ, API, Worker.  
Python локально не нужен.

```bash
cp .env.example .env
# Отредактировать .env: заменить все значения change-me на боевые

docker compose up --build -d
```

Проверить что всё запустилось:

```bash
docker compose ps
curl http://localhost:8000/health
```

Посмотреть логи:

```bash
docker compose logs -f api
docker compose logs -f worker
```

Остановить:

```bash
docker compose down
```

Полный сброс (удалить БД и очереди):

```bash
docker compose down -v
```

Пересобрать после изменений в коде:

```bash
docker compose up --build -d
```

---

## Локальная разработка

Инфраструктура (PostgreSQL + RabbitMQ) поднимается в Docker,  
API и Worker запускаются локально — есть hot-reload и удобная отладка.

### Первичная настройка

```bash
# 1. Создать виртуальное окружение
python3 -m venv .venv
source .venv/bin/activate        # Linux / macOS
# .venv\Scripts\activate         # Windows

# 2. Установить зависимости
pip install -r requirements.txt
pip install -r requirements-test.txt   # для тестов, линтера, mypy

# 3. Настроить переменные окружения
cp .env.example .env
# Поменяй значения change-me на любые пароли, HOST уже localhost
```

### Запуск через Make (рекомендуется)

```bash
# Поднять инфраструктуру + применить миграции + запустить API и Worker
make dev
```

Это единственная команда для полного старта. `Ctrl+C` останавливает всё.

Остальные команды Make:

```bash
make infra        # только поднять postgres + rabbitmq
make infra-down   # остановить инфраструктуру
make infra-reset  # остановить + удалить данные (чистый старт)
make migrate      # применить миграции
make api          # запустить только API с hot-reload
make worker       # запустить только Worker
make test         # запустить тесты
make lint         # проверить стиль (ruff)
make typecheck    # проверить типы (mypy)
```

### Запуск вручную (без Make)

Если Make недоступен — то же самое по шагам:

```bash
# Шаг 1 — инфраструктура
docker compose -f docker-compose.dev.yml up -d

# Шаг 2 — миграции
alembic upgrade head

# Шаг 3 — API (терминал 1)
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Шаг 4 — Worker (терминал 2)
python -m app.worker.consumer
```

Остановить инфраструктуру:

```bash
docker compose -f docker-compose.dev.yml down        # остановить
docker compose -f docker-compose.dev.yml down -v     # остановить + удалить данные
```

---

## Переменные окружения

| Переменная | Описание | Пример |
|------------|----------|--------|
| `API_KEY` | Ключ авторизации (заголовок `X-API-Key`) | `supersecretapikey` |
| `DB_USER` | Пользователь PostgreSQL | `payments` |
| `DB_PASSWORD` | Пароль PostgreSQL | `strongpassword` |
| `DB_NAME` | Имя базы данных | `payments` |
| `DB_HOST` | Хост PostgreSQL (для локального запуска питона) | `localhost` |
| `RABBITMQ_USER` | Пользователь RabbitMQ | `guest` |
| `RABBITMQ_PASSWORD` | Пароль RabbitMQ | `strongpassword` |
| `RABBITMQ_HOST` | Хост RabbitMQ (для локального запуска питона) | `localhost` |
| `DATABASE_URL` | Полный DSN asyncpg (для локального питона) | `postgresql+asyncpg://user:pass@localhost:5432/db` |
| `RABBITMQ_URL` | Полный AMQP URL (для локального питона) | `amqp://user:pass@localhost:5672/` |
| `OUTBOX_POLL_INTERVAL` | Интервал опроса outbox в секундах | `2` |
| `GATEWAY_SUCCESS_RATE` | Вероятность успеха эмулированного шлюза | `0.9` |
| `LOG_FORMAT` | Формат логов: `json` (прод) или `console` (дев) | `console` |

---

## API

### Создать платёж

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: supersecretapikey" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "250.00",
    "currency": "RUB",
    "description": "Заказ #42",
    "metadata": {"order_id": 42},
    "webhook_url": "https://example.com/hook"
  }'
```

Ответ `202 Accepted`:
```json
{
  "payment_id": "550e8400-e29b-41d4-a716-446655440001",
  "status": "pending",
  "created_at": "2024-01-01T00:00:00Z"
}
```

### Получить статус платежа

```bash
curl http://localhost:8000/api/v1/payments/550e8400-e29b-41d4-a716-446655440001 \
  -H "X-API-Key: supersecretapikey"
```

Ответ `200 OK`:
```json
{
  "id": "550e8400-e29b-41d4-a716-446655440001",
  "amount": "250.0000",
  "currency": "RUB",
  "description": "Заказ #42",
  "metadata": {"order_id": 42},
  "status": "succeeded",
  "webhook_url": "https://example.com/hook",
  "created_at": "2024-01-01T00:00:00Z",
  "processed_at": "2024-01-01T00:00:05Z"
}
```

### Health check (без авторизации)

```bash
curl http://localhost:8000/health
# {"status": "ok"}
```

Swagger UI: http://localhost:8000/docs

---

## Тесты

### Unit-тесты

Не требуют запущенной БД или RabbitMQ — всё мокируется.

```bash
make test
# или: pytest tests/ -v
```

### End-to-end тест (test.sh)

Проверяет весь сценарий на живом сервисе: auth, создание платежа, идемпотентность, валидации, 404, и ждёт пока consumer обработает платёж.

Требует запущенного API (`make dev` или `docker compose up`).

```bash
# Сделать исполняемым (один раз)
chmod +x test.sh

# Запустить
./test.sh
```

Скрипт прогоняет 15 сценариев и выводит `[PASS]` / `[FAIL]` по каждому.  
Для проверки webhook — передай реальный URL в тест вручную:

```bash
curl -X POST http://localhost:8000/api/v1/payments \
  -H "X-API-Key: supersecretapikey" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": "100.00",
    "currency": "RUB",
    "description": "test",
    "webhook_url": "https://webhook.site/твой-id"
  }'
```

---

## Линтинг и типизация

```bash
make lint        # ruff check app/ tests/
make typecheck   # mypy app/
```

---

## Архитектурные решения

- **Transactional Outbox вместо прямой публикации** — Payment и OutboxEvent записываются в одной транзакции. Если процесс упадёт после записи в БД, OutboxRelay подхватит событие при следующем опросе. Прямая публикация в RabbitMQ создавала бы окно потери.

- **Unit of Work + абстрактные репозитории** — сервисный слой работает через интерфейсы, не знает о SQLAlchemy. Транзакция управляется UoW: репозитории делают `flush()`, commit только один — в конце.

- **Идемпотентность через DB UNIQUE constraint** — уникальный индекс на `idempotency_key` защищает от дублей на уровне БД. Гонка двух одновременных запросов с одним ключом обрабатывается через `IntegrityError` → `rollback` → возврат существующего платежа.

- **DLQ на уровне брокера** — очередь `payments.new` объявлена с `x-dead-letter-exchange`. После 3 неудачных попыток RabbitMQ сам роутит сообщение в `payments.dead`. Никакого try/catch в бизнес-логике.

- **Exponential backoff** — задержки между повторными попытками обработки: 1s → 2s. Снижает нагрузку при сбоях.
