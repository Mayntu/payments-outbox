from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.deps import get_payment_service, verify_api_key
from app.core.exceptions import PaymentNotFoundError
from app.schemas.payment import PaymentCreateRequest, PaymentCreateResponse, PaymentDetailResponse
from app.services.payment import PaymentService

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/payments",
    tags=["payments"],
    dependencies=[Depends(verify_api_key)],
)


@router.post("", status_code=202, response_model=PaymentCreateResponse)
async def create_payment(
    body: PaymentCreateRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    service: PaymentService = Depends(get_payment_service),
) -> PaymentCreateResponse:
    try:
        UUID(idempotency_key)
    except ValueError:
        raise HTTPException(status_code=422, detail="Idempotency-Key must be a valid UUID")

    return await service.create_payment(idempotency_key, body)


@router.get("/{payment_id}", response_model=PaymentDetailResponse)
async def get_payment(
    payment_id: UUID,
    service: PaymentService = Depends(get_payment_service),
) -> PaymentDetailResponse:
    try:
        return await service.get_payment(payment_id)
    except PaymentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
