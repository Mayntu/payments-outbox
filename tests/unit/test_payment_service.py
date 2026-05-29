"""Unit tests for PaymentService using a mock UoW (no DB required)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import TracebackType
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.enums import Currency, PaymentStatus
from app.core.exceptions import DuplicatePaymentError, PaymentNotFoundError
from app.db.unit_of_work import AbstractUnitOfWork
from app.repositories.outbox import AbstractOutboxRepository
from app.repositories.payment import AbstractPaymentRepository
from app.schemas.payment import PaymentCreateRequest
from app.services.payment import PaymentService


# ── helpers ────────────────────────────────────────────────────────────────


def _make_payment(**overrides: Any) -> MagicMock:
    p = MagicMock()
    p.id = overrides.get("id", uuid.uuid4())
    p.idempotency_key = overrides.get("idempotency_key", str(uuid.uuid4()))
    p.amount = overrides.get("amount", Decimal("100.00"))
    p.currency = overrides.get("currency", Currency.RUB)
    p.description = overrides.get("description", "test")
    p.metadata_ = overrides.get("metadata_", {})
    p.status = overrides.get("status", PaymentStatus.PENDING)
    p.webhook_url = overrides.get("webhook_url", "https://example.com/hook")
    p.created_at = overrides.get("created_at", datetime.now(timezone.utc))
    p.processed_at = overrides.get("processed_at", None)
    return p


def _make_request(**overrides: Any) -> PaymentCreateRequest:
    return PaymentCreateRequest(
        amount=overrides.get("amount", Decimal("100.00")),
        currency=overrides.get("currency", Currency.RUB),
        description=overrides.get("description", "test"),
        webhook_url=overrides.get("webhook_url", "https://example.com/hook"),  # type: ignore[arg-type]
    )


class MockUoW(AbstractUnitOfWork):
    """In-memory UoW that never touches a database."""

    def __init__(self) -> None:
        self._payments_mock: AbstractPaymentRepository = AsyncMock(spec=AbstractPaymentRepository)
        self._outbox_mock: AbstractOutboxRepository = AsyncMock(spec=AbstractOutboxRepository)
        self.committed = False
        self.rolled_back = False

    @property
    def payments(self) -> AbstractPaymentRepository:
        return self._payments_mock

    @property
    def outbox(self) -> AbstractOutboxRepository:
        return self._outbox_mock

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def __aenter__(self) -> "MockUoW":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()


# ── create_payment ──────────────────────────────────────────────────────────


async def test_create_payment_new() -> None:
    uow = MockUoW()
    payment = _make_payment()
    uow.payments.get_by_idempotency_key = AsyncMock(return_value=None)  # type: ignore[method-assign]
    uow.payments.create = AsyncMock(return_value=payment)  # type: ignore[method-assign]
    uow.outbox.create = AsyncMock(return_value=MagicMock())  # type: ignore[method-assign]

    service = PaymentService(uow)
    response = await service.create_payment("key-1", _make_request())

    assert response.payment_id == payment.id
    assert response.status == PaymentStatus.PENDING
    assert uow.committed is True


async def test_create_payment_idempotent_returns_existing() -> None:
    uow = MockUoW()
    existing = _make_payment(status=PaymentStatus.SUCCEEDED)
    uow.payments.get_by_idempotency_key = AsyncMock(return_value=existing)  # type: ignore[method-assign]

    service = PaymentService(uow)
    response = await service.create_payment("key-dup", _make_request())

    assert response.payment_id == existing.id
    assert response.status == PaymentStatus.SUCCEEDED
    assert uow.committed is False  # no write performed
    uow.payments.create.assert_not_called()  # type: ignore[attr-defined]


async def test_create_payment_concurrent_conflict_returns_existing() -> None:
    uow = MockUoW()
    existing = _make_payment()
    uow.payments.get_by_idempotency_key = AsyncMock(  # type: ignore[method-assign]
        side_effect=[None, existing]  # first call: none; second (after rollback): found
    )
    uow.payments.create = AsyncMock(side_effect=DuplicatePaymentError("key-race"))  # type: ignore[method-assign]

    service = PaymentService(uow)
    response = await service.create_payment("key-race", _make_request())

    assert response.payment_id == existing.id
    assert uow.rolled_back is True


# ── get_payment ─────────────────────────────────────────────────────────────


async def test_get_payment_not_found_raises() -> None:
    uow = MockUoW()
    uow.payments.get_by_id = AsyncMock(return_value=None)  # type: ignore[method-assign]

    service = PaymentService(uow)
    with pytest.raises(PaymentNotFoundError):
        await service.get_payment(uuid.uuid4())


async def test_get_payment_returns_detail() -> None:
    uow = MockUoW()
    payment = _make_payment(status=PaymentStatus.SUCCEEDED)
    uow.payments.get_by_id = AsyncMock(return_value=payment)  # type: ignore[method-assign]

    service = PaymentService(uow)
    detail = await service.get_payment(payment.id)

    assert detail.id == payment.id
    assert detail.status == PaymentStatus.SUCCEEDED


# ── process_payment ──────────────────────────────────────────────────────────


async def test_process_payment_success() -> None:
    uow = MockUoW()
    payment = _make_payment(status=PaymentStatus.PENDING)
    uow.payments.get_by_id = AsyncMock(return_value=payment)  # type: ignore[method-assign]
    uow.payments.save = AsyncMock(return_value=payment)  # type: ignore[method-assign]

    service = PaymentService(uow)
    result = await service.process_payment(payment.id, succeeded=True)

    assert result is not None
    assert result.status == PaymentStatus.SUCCEEDED
    assert uow.committed is True


async def test_process_payment_skips_already_processed() -> None:
    uow = MockUoW()
    payment = _make_payment(status=PaymentStatus.SUCCEEDED)
    uow.payments.get_by_id = AsyncMock(return_value=payment)  # type: ignore[method-assign]

    service = PaymentService(uow)
    result = await service.process_payment(payment.id, succeeded=True)

    assert result is None
    assert uow.committed is False


async def test_process_payment_not_found_returns_none() -> None:
    uow = MockUoW()
    uow.payments.get_by_id = AsyncMock(return_value=None)  # type: ignore[method-assign]

    service = PaymentService(uow)
    result = await service.process_payment(uuid.uuid4(), succeeded=True)

    assert result is None
