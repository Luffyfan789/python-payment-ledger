"""Persistence model: one immutable transfer represents two equal and opposite legs."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class Transfer(Base):
    __tablename__ = "transfers"
    __table_args__ = (
        CheckConstraint("amount_pence > 0 AND amount_pence <= 100000000000", name="valid_amount"),
        CheckConstraint("source_id <> destination_id", name="distinct_accounts"),
        Index("ix_transfer_source_created", "source_id", "created_at"),
        Index("ix_transfer_destination_created", "destination_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    destination_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), nullable=False)
    amount_pence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )


TREASURY_ID = "00000000-0000-0000-0000-000000000000"


def make_database(url: str):
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def sqlite_settings(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()
    sessions = sessionmaker(engine, expire_on_commit=False)
    return engine, sessions


def initialize(engine, sessions):
    from sqlalchemy import insert
    Base.metadata.create_all(engine)
    with sessions.begin() as session:
        if session.get(Account, TREASURY_ID) is None:
            session.execute(insert(Account).values(id=TREASURY_ID, name="Demo treasury"))
