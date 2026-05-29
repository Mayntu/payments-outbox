from fastapi import Header, HTTPException

from app.core.config import settings
from app.db.session import AsyncSessionFactory
from app.db.unit_of_work import SqlAlchemyUnitOfWork
from app.services.payment import PaymentService


async def verify_api_key(x_api_key: str = Header(...)) -> None:
    if x_api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")


def get_payment_service() -> PaymentService:
    return PaymentService(SqlAlchemyUnitOfWork(AsyncSessionFactory))
