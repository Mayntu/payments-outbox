from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog

from app.core.enums import PaymentStatus
from app.core.exceptions import DuplicatePaymentError, PaymentNotFoundError
from app.db.unit_of_work import AbstractUnitOfWork
from app.schemas.payment import PaymentCreateRequest, PaymentCreateResponse, PaymentDetailResponse

if TYPE_CHECKING:
    from app.models.payment import Payment

logger = structlog.get_logger(__name__)

_EVENT_TYPE_PAYMENT_CREATED = "payment.created"


class PaymentService:
    def __init__(self, uow: AbstractUnitOfWork) -> None:
        self._uow = uow

    async def create_payment(
        self,
        idempotency_key: str,
        request: PaymentCreateRequest,
    ) -> PaymentCreateResponse:
        async with self._uow:
            existing = await self._uow.payments.get_by_idempotency_key(idempotency_key)
            if existing is not None:
                logger.bind(
                    payment_id=str(existing.id),
                    idempotency_key=idempotency_key,
                ).info("payment.idempotent_return")
                return PaymentCreateResponse(
                    payment_id=existing.id,
                    status=existing.status,
                    created_at=existing.created_at,
                )

            try:
                payment = await self._uow.payments.create(
                    id=uuid.uuid4(),
                    idempotency_key=idempotency_key,
                    amount=request.amount,
                    currency=request.currency,
                    description=request.description,
                    metadata=request.metadata,
                    status=PaymentStatus.PENDING,
                    webhook_url=str(request.webhook_url),
                )
                await self._uow.outbox.create(
                    id=uuid.uuid4(),
                    aggregate_id=payment.id,
                    event_type=_EVENT_TYPE_PAYMENT_CREATED,
                    payload=_build_payment_snapshot(payment),
                )
                await self._uow.commit()
            except DuplicatePaymentError:
                await self._uow.rollback()
                existing = await self._uow.payments.get_by_idempotency_key(idempotency_key)
                if existing is None:
                    raise
                logger.bind(
                    idempotency_key=idempotency_key,
                ).info("payment.idempotent_return_after_conflict")
                return PaymentCreateResponse(
                    payment_id=existing.id,
                    status=existing.status,
                    created_at=existing.created_at,
                )

        logger.bind(payment_id=str(payment.id)).info("payment.created")
        return PaymentCreateResponse(
            payment_id=payment.id,
            status=payment.status,
            created_at=payment.created_at,
        )

    async def get_payment(self, payment_id: uuid.UUID) -> PaymentDetailResponse:
        async with self._uow:
            payment = await self._uow.payments.get_by_id(payment_id)
            if payment is None:
                raise PaymentNotFoundError(str(payment_id))
            return _to_detail_response(payment)

    async def process_payment(
        self,
        payment_id: uuid.UUID,
        succeeded: bool,
    ) -> Payment | None:
        async with self._uow:
            payment = await self._uow.payments.get_by_id(payment_id)
            if payment is None or payment.status != PaymentStatus.PENDING:
                return None

            payment.status = PaymentStatus.SUCCEEDED if succeeded else PaymentStatus.FAILED
            payment.processed_at = datetime.now(UTC)
            await self._uow.payments.save(payment)
            await self._uow.commit()

        logger.bind(
            payment_id=str(payment_id),
            status=payment.status.value,
        ).info("payment.processed")
        return payment


def _build_payment_snapshot(payment: Payment) -> dict[str, Any]:
    return {
        "payment_id": str(payment.id),
        "amount": str(payment.amount),
        "currency": payment.currency.value,
        "description": payment.description,
        "status": payment.status.value,
        "webhook_url": payment.webhook_url,
    }


def _to_detail_response(payment: Payment) -> PaymentDetailResponse:
    return PaymentDetailResponse(
        id=payment.id,
        amount=payment.amount,
        currency=payment.currency,
        description=payment.description,
        metadata=payment.metadata_,
        status=payment.status,
        webhook_url=payment.webhook_url,
        created_at=payment.created_at,
        processed_at=payment.processed_at,
    )
