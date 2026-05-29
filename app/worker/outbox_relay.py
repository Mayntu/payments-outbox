import asyncio

import structlog
from faststream.rabbit import ExchangeType, RabbitBroker, RabbitExchange, RabbitQueue

from app.core.config import settings
from app.db.session import AsyncSessionFactory
from app.db.unit_of_work import SqlAlchemyUnitOfWork

logger = structlog.get_logger(__name__)

_EXCHANGE = "payments"
_ROUTING_KEY = "payment.created"
_MAX_PUBLISH_ATTEMPTS = 10

_payments_exchange = RabbitExchange(
    name=_EXCHANGE,
    type=ExchangeType.DIRECT,
    durable=True,
)
_payments_queue = RabbitQueue(
    name="payments.new",
    routing_key=_ROUTING_KEY,
    durable=True,
    arguments={"x-dead-letter-exchange": "payments.dlq"},
)


class OutboxRelay:
    def __init__(self) -> None:
        self._broker = RabbitBroker(settings.rabbitmq_url)
        self._poll_interval = settings.outbox_poll_interval

    async def run(self) -> None:
        await self._broker.connect()

        exchange = await self._broker.declare_exchange(_payments_exchange)
        queue = await self._broker.declare_queue(_payments_queue)
        await queue.bind(exchange, routing_key=_ROUTING_KEY)

        logger.info("outbox_relay.started", poll_interval=self._poll_interval)
        try:
            while True:
                try:
                    await self._process_batch()
                except Exception as exc:
                    logger.error("outbox_relay.batch_error", error=str(exc))
                await asyncio.sleep(self._poll_interval)
        finally:
            await self._broker.close()
            logger.info("outbox_relay.stopped")

    async def _process_batch(self) -> None:
        async with SqlAlchemyUnitOfWork(AsyncSessionFactory) as uow:
            events = await uow.outbox.fetch_pending(limit=100)

            for event in events:
                if event.attempts >= _MAX_PUBLISH_ATTEMPTS:
                    logger.error(
                        "outbox_relay.event_abandoned",
                        event_id=str(event.id),
                        attempts=event.attempts,
                    )
                    await uow.outbox.mark_published(event.id)
                    continue

                try:
                    await self._broker.publish(
                        event.payload,
                        exchange=_EXCHANGE,
                        routing_key=_ROUTING_KEY,
                    )
                    await uow.outbox.mark_published(event.id)
                    logger.info(
                        "outbox_relay.published",
                        event_id=str(event.id),
                        event_type=event.event_type,
                        aggregate_id=str(event.aggregate_id),
                    )
                except Exception as exc:
                    await uow.outbox.increment_attempts(event.id)
                    logger.error(
                        "outbox_relay.publish_failed",
                        event_id=str(event.id),
                        attempts=event.attempts + 1,
                        error=str(exc),
                    )

            await uow.commit()
