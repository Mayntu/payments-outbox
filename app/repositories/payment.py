from abc import abstractmethod
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import Currency, PaymentStatus
from app.core.exceptions import DuplicatePaymentError
from app.models.payment import Payment
from app.repositories.base import AbstractRepository


class AbstractPaymentRepository(AbstractRepository[Payment]):
    @abstractmethod
    async def get_by_idempotency_key(self, key: str) -> Payment | None: ...

    @abstractmethod
    async def create(
        self,
        *,
        id: UUID,
        idempotency_key: str,
        amount: Decimal,
        currency: Currency,
        description: str,
        metadata: dict[str, Any],
        status: PaymentStatus,
        webhook_url: str,
    ) -> Payment: ...


class SqlAlchemyPaymentRepository(AbstractPaymentRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, payment_id: UUID) -> Payment | None:
        result = await self._session.execute(
            select(Payment).where(Payment.id == payment_id)
        )
        return result.scalar_one_or_none()

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        result = await self._session.execute(
            select(Payment).where(Payment.idempotency_key == key)
        )
        return result.scalar_one_or_none()

    async def save(self, payment: Payment) -> Payment:
        self._session.add(payment)
        await self._session.flush()
        await self._session.refresh(payment)
        return payment

    async def create(
        self,
        *,
        id: UUID,
        idempotency_key: str,
        amount: Decimal,
        currency: Currency,
        description: str,
        metadata: dict[str, Any],
        status: PaymentStatus,
        webhook_url: str,
    ) -> Payment:
        try:
            payment = Payment(
                id=id,
                idempotency_key=idempotency_key,
                amount=amount,
                currency=currency,
                description=description,
                metadata_=metadata,
                status=status,
                webhook_url=webhook_url,
            )
            self._session.add(payment)
            await self._session.flush()
            await self._session.refresh(payment)
            return payment
        except IntegrityError as exc:
            raise DuplicatePaymentError(idempotency_key) from exc
