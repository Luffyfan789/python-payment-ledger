"""FastAPI application factory; no external services or real money."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID
import os

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_serializer
from sqlalchemy import or_, select, text

from .dashboard import HTML, STATIC_DIR
from .db import Transfer, TREASURY_ID, initialize, make_database
from .service import LedgerError, account_required, balance, create_account, post_transfer

Money = Annotated[int, Field(strict=True, gt=0, le=100_000_000_000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]


class AccountInput(BaseModel):
    name: Name


class AmountInput(BaseModel):
    amount_pence: Money


class TransferInput(AmountInput):
    source_id: UUID
    destination_id: UUID


class AccountView(BaseModel):
    id: str
    name: str
    currency: str = "GBP"
    balance_pence: int


class TransferView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    source_id: str
    destination_id: str
    amount_pence: int
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime):
        # SQLite returns naive timestamps; stored values are always UTC.
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def create_app(database_url: str | None = None):
    engine, sessions = make_database(database_url or os.getenv(
        "DATABASE_URL", "sqlite:///./ledger.db"
    ))

    @asynccontextmanager
    async def lifespan(_app):
        initialize(engine, sessions)
        yield
        engine.dispose()

    app = FastAPI(title="Penny Ledger", version="0.1.0", lifespan=lifespan,
                  description="A simulated GBP ledger for learning, not a payments provider.")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(LedgerError)
    async def domain_error(_request: Request, error: LedgerError):
        return JSONResponse(status_code=error.status, content={
            "error": error.code, "detail": error.detail
        })

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard():
        return HTML

    @app.get("/health")
    def health():
        with sessions() as session:
            session.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.post("/accounts", status_code=201, response_model=AccountView)
    def add_account(payload: AccountInput):
        account = create_account(sessions, payload.name)
        return AccountView(id=account.id, name=account.name, balance_pence=0)

    @app.get("/accounts/{account_id}", response_model=AccountView)
    def get_account(account_id: UUID):
        with sessions() as session:
            account = account_required(session, str(account_id))
            return AccountView(id=account.id, name=account.name,
                               balance_pence=balance(session, account.id))

    @app.post("/demo/accounts/{account_id}/fund", status_code=201, response_model=TransferView)
    def fund(account_id: UUID, payload: AmountInput, key: Key, response: Response):
        transfer, replayed = post_transfer(sessions, TREASURY_ID, str(account_id),
                                          payload.amount_pence, key, allow_treasury=True)
        if replayed:
            response.status_code = 200
        return transfer

    @app.post("/transfers", status_code=201, response_model=TransferView)
    def transfer(payload: TransferInput, key: Key, response: Response):
        created, replayed = post_transfer(sessions, str(payload.source_id),
                                         str(payload.destination_id), payload.amount_pence, key)
        if replayed:
            response.status_code = 200
        return created

    @app.get("/accounts/{account_id}/history", response_model=list[TransferView])
    def history(account_id: UUID, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                offset: Annotated[int, Query(ge=0)] = 0):
        account_id = str(account_id)
        with sessions() as session:
            account_required(session, account_id)
            return list(session.scalars(select(Transfer).where(or_(
                Transfer.source_id == account_id, Transfer.destination_id == account_id
            )).order_by(Transfer.created_at.desc(), Transfer.id.desc()).limit(limit).offset(offset)))

    return app


app = create_app()
