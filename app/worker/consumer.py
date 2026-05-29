from __future__ import annotations

import asyncio
import random
from typing import TYPE_CHECKING, Any
from uuid import UUID

import httpx
import structlog
from faststream import FastStream
from faststream.rabbit import ExchangeType, RabbitBroker, RabbitExchange, RabbitQueue

from app.core.config import settings
from app.core.exceptions import WebhookDeliveryError
from app.core.logging import configure_logging
from app.db.session import AsyncSessionFactory
from app.db.unit_of_work import SqlAlchemyUnitOfWork
from app.services.payment import PaymentService
from app.worker.outbox_relay import OutboxRelay
from app.worker.webhook import send_webhook

if TYPE_CHECKING:
    from app.models.payment import Payment

configure_logging()
logger = structlog.get_logger(__name__)

_payments_exchange = RabbitExchange(
    name="payments",
    type=ExchangeType.DIRECT,
    durable=True,
)
_dlq_exchange = RabbitExchange(
    name="payments.dlq",
    type=ExchangeType.DIRECT,
    durable=True,
)
_payments_queue = RabbitQueue(
    name="payments.new",
    routing_key="payment.created",
    durable=True,
    arguments={"x-dead-letter-exchange": "payments.dlq"},
)
_dead_queue = RabbitQueue(
    name="payments.dead",
    routing_key="payment.created",
    durable=True,
)

_ROUTING_KEY = "payment.created"

broker = RabbitBroker(settings.rabbitmq_url)
app = FastStream(broker)

_http_client: httpx.AsyncClient | None = None


@broker.subscriber(_payments_queue, _payments_exchange)
async def handle_payment(message: dict[str, Any]) -> None:
    payment_id_raw: str | None = message.get("payment_id")
    if not payment_id_raw:
        logger.warning("consumer.missing_payment_id")
        return

    try:
        payment_id = UUID(payment_id_raw)
    except ValueError:
        logger.warning("consumer.invalid_payment_id", payment_id=payment_id_raw)
        return

    log = logger.bind(payment_id=str(payment_id))

    succeeded = random.random() < settings.gateway_success_rate
    delay = random.uniform(2.0, 5.0)
    log.info("consumer.gateway_simulating", delay=round(delay, 2), will_succeed=succeeded)
    await asyncio.sleep(delay)

    payment = await _process_with_retry(payment_id, succeeded, log)
    if payment is None:
        return

    client = _http_client
    if client is None:
        log.error("consumer.http_client_not_initialized")
        raise RuntimeError("HTTP client not initialized")

    webhook_payload = {
        "payment_id": str(payment.id),
        "status": payment.status.value,
        "amount": str(payment.amount),
        "currency": payment.currency.value,
        "processed_at": payment.processed_at.isoformat() if payment.processed_at else None,
    }
    try:
        await send_webhook(payment.webhook_url, webhook_payload, client=client)
    except WebhookDeliveryError as exc:
        log.error("consumer.webhook_failed", error=str(exc))


async def _process_with_retry(
    payment_id: UUID,
    succeeded: bool,
    log: structlog.BoundLogger,
    *,
    max_attempts: int = 3,
) -> Payment | None:
    """Call process_payment with exponential backoff: 1s → 2s on failure."""
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            service = PaymentService(SqlAlchemyUnitOfWork(AsyncSessionFactory))
            return await service.process_payment(payment_id, succeeded)
        except Exception as exc:
            last_exc = exc
            log.warning(
                "consumer.attempt_failed",
                attempt=attempt,
                max_attempts=max_attempts,
                error=str(exc),
            )
            if attempt < max_attempts:
                await asyncio.sleep(2 ** (attempt - 1))  # 1s, 2s

    log.error("consumer.max_retries_exceeded", error=str(last_exc))
    raise last_exc  # type: ignore[misc]


async def _declare_infrastructure() -> None:
    dlq_exchange = await broker.declare_exchange(_dlq_exchange)
    dead_queue = await broker.declare_queue(_dead_queue)
    await dead_queue.bind(dlq_exchange, routing_key=_ROUTING_KEY)
    logger.info("consumer.dlq_declared")


async def _run_worker() -> None:
    global _http_client

    await broker.connect()
    await _declare_infrastructure()

    async with httpx.AsyncClient(timeout=10.0) as client:
        _http_client = client
        relay = OutboxRelay()
        relay_task = asyncio.create_task(relay.run())
        try:
            await app.run()
        finally:
            relay_task.cancel()
            try:
                await relay_task
            except asyncio.CancelledError:
                pass

    _http_client = None


if __name__ == "__main__":
    asyncio.run(_run_worker())
