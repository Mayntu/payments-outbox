from abc import ABC, abstractmethod
from types import TracebackType

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.outbox import AbstractOutboxRepository, SqlAlchemyOutboxRepository
from app.repositories.payment import AbstractPaymentRepository, SqlAlchemyPaymentRepository


class AbstractUnitOfWork(ABC):
    @property
    @abstractmethod
    def payments(self) -> AbstractPaymentRepository: ...

    @property
    @abstractmethod
    def outbox(self) -> AbstractOutboxRepository: ...

    async def __aenter__(self) -> "AbstractUnitOfWork":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    @abstractmethod
    async def commit(self) -> None: ...

    @abstractmethod
    async def rollback(self) -> None: ...


class SqlAlchemyUnitOfWork(AbstractUnitOfWork):
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None
        self._payments_repo: SqlAlchemyPaymentRepository | None = None
        self._outbox_repo: SqlAlchemyOutboxRepository | None = None

    @property
    def payments(self) -> AbstractPaymentRepository:
        if self._payments_repo is None:
            raise RuntimeError("UoW not entered. Use 'async with uow:'")
        return self._payments_repo

    @property
    def outbox(self) -> AbstractOutboxRepository:
        if self._outbox_repo is None:
            raise RuntimeError("UoW not entered. Use 'async with uow:'")
        return self._outbox_repo

    async def __aenter__(self) -> "SqlAlchemyUnitOfWork":
        self._session = self._session_factory()
        self._payments_repo = SqlAlchemyPaymentRepository(self._session)
        self._outbox_repo = SqlAlchemyOutboxRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await super().__aexit__(exc_type, exc_val, exc_tb)
        if self._session is not None:
            await self._session.close()
        self._payments_repo = None
        self._outbox_repo = None

    async def commit(self) -> None:
        if self._session is not None:
            await self._session.commit()

    async def rollback(self) -> None:
        if self._session is not None:
            await self._session.rollback()
