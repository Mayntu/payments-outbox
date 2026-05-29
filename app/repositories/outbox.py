from abc import abstractmethod
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.outbox import OutboxEvent
from app.repositories.base import AbstractRepository


class AbstractOutboxRepository(AbstractRepository[OutboxEvent]):
    @abstractmethod
    async def create(
        self,
        *,
        id: UUID,
        aggregate_id: UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> OutboxEvent: ...

    @abstractmethod
    async def fetch_pending(self, limit: int = 100) -> list[OutboxEvent]: ...

    @abstractmethod
    async def mark_published(self, event_id: UUID) -> None: ...

    @abstractmethod
    async def increment_attempts(self, event_id: UUID) -> None: ...


class SqlAlchemyOutboxRepository(AbstractOutboxRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, event_id: UUID) -> OutboxEvent | None:
        result = await self._session.execute(
            select(OutboxEvent).where(OutboxEvent.id == event_id)
        )
        return result.scalar_one_or_none()

    async def save(self, event: OutboxEvent) -> OutboxEvent:
        self._session.add(event)
        await self._session.flush()
        await self._session.refresh(event)
        return event

    async def create(
        self,
        *,
        id: UUID,
        aggregate_id: UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> OutboxEvent:
        event = OutboxEvent(
            id=id,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=payload,
            published=False,
        )
        self._session.add(event)
        await self._session.flush()
        await self._session.refresh(event)
        return event

    async def fetch_pending(self, limit: int = 100) -> list[OutboxEvent]:
        result = await self._session.execute(
            select(OutboxEvent)
            .where(OutboxEvent.published.is_(False))
            .order_by(OutboxEvent.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(result.scalars().all())

    async def mark_published(self, event_id: UUID) -> None:
        await self._session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(published=True, published_at=datetime.now(UTC))
        )

    async def increment_attempts(self, event_id: UUID) -> None:
        await self._session.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(attempts=OutboxEvent.attempts + 1)
        )
