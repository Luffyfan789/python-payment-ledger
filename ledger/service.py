"""Domain rules and transaction boundaries, separate from the HTTP transport."""
from uuid import uuid4
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from .db import Account, Transfer, TREASURY_ID


class LedgerError(Exception):
    def __init__(self, code: str, detail: str, status: int):
        self.code, self.detail, self.status = code, detail, status


def balance(session, account_id: str) -> int:
    signed = case(
        (Transfer.source_id == account_id, -Transfer.amount_pence),
        else_=Transfer.amount_pence,
    )
    return int(session.scalar(select(func.coalesce(func.sum(signed), 0)).where(
        or_(Transfer.source_id == account_id, Transfer.destination_id == account_id)
    )))


def account_required(session, account_id):
    account = session.get(Account, account_id)
    if account is None:
        raise LedgerError("unknown_account", "Account does not exist.", 404)
    return account


def create_account(sessions, name):
    with sessions.begin() as session:
        account = Account(id=str(uuid4()), name=name)
        session.add(account)
        return account


def existing_transfer(session, key, source, destination, amount):
    existing = session.scalar(select(Transfer).where(Transfer.idempotency_key == key))
    if existing:
        if (existing.source_id, existing.destination_id, existing.amount_pence) != (
            source, destination, amount
        ):
            raise LedgerError("idempotency_conflict", "Key already used for different transfer.", 409)
        return existing
    return None


def post_transfer(sessions, source, destination, amount, key, *, allow_treasury=False):
    if source == destination:
        raise LedgerError("same_account", "Source and destination must differ.", 422)
    if destination == TREASURY_ID or (source == TREASURY_ID and not allow_treasury):
        raise LedgerError("treasury_restricted", "Treasury is reserved for demo funding.", 422)

    try:
        with sessions.begin() as session:
            # SQLite's row-level FOR UPDATE is a no-op. Take its single writer lock
            # before reading. PostgreSQL locks only the two rows in a stable order.
            if session.bind.dialect.name == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            accounts = list(session.scalars(select(Account).where(
                Account.id.in_([source, destination])
            ).order_by(Account.id).with_for_update()))
            if len(accounts) != 2:
                raise LedgerError("unknown_account", "Source or destination does not exist.", 404)

            existing = existing_transfer(session, key, source, destination, amount)
            if existing:
                return existing, True
            if source != TREASURY_ID and balance(session, source) < amount:
                raise LedgerError("insufficient_funds", "Transfer would overdraw source account.", 409)
            transfer = Transfer(
                id=str(uuid4()), source_id=source, destination_id=destination,
                amount_pence=amount, idempotency_key=key,
            )
            session.add(transfer)
            session.flush()
            return transfer, False
    except IntegrityError:
        # A duplicate key using different account pairs can race even though
        # the account locks do not overlap. The unique constraint resolves it.
        # The transaction above has rolled back; read the winner independently.
        with sessions() as session:
            existing = existing_transfer(session, key, source, destination, amount)
            if existing:
                return existing, True
        raise
