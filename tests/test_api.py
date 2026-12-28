import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from ledger.db import Base, TREASURY_ID
from ledger.main import create_app


@pytest.fixture
def client(tmp_path):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    engine = create_engine(url)
    # TEST_DATABASE_URL must point at a disposable database.
    Base.metadata.drop_all(engine)
    with TestClient(create_app(url)) as test_client:
        yield test_client
    Base.metadata.drop_all(engine)
    engine.dispose()


def account(client, name):
    response = client.post("/accounts", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


def fund(client, account_id, amount, key="fund"):
    return client.post(f"/demo/accounts/{account_id}/fund",
                       json={"amount_pence": amount}, headers={"Idempotency-Key": key})


def send(client, source, destination, amount, key=None):
    return client.post("/transfers", json={"source_id": source, "destination_id": destination,
                       "amount_pence": amount}, headers={"Idempotency-Key": key or str(uuid4())})


def balance(client, account_id):
    return client.get(f"/accounts/{account_id}").json()["balance_pence"]


def test_health_and_create_account(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert balance(client, account(client, "Alice")) == 0


def test_fund_and_transfer_preserve_signed_sum(client):
    a, b = account(client, "Alice"), account(client, "Bob")
    assert fund(client, a, 1000).status_code == 201
    assert send(client, a, b, 275).status_code == 201
    assert (balance(client, a), balance(client, b)) == (725, 275)
    assert balance(client, a) + balance(client, b) + balance(client, TREASURY_ID) == 0
    assert len(client.get(f"/accounts/{a}/history").json()) == 2


def test_idempotent_replay_and_conflict(client):
    a, b = account(client, "Alice"), account(client, "Bob")
    fund(client, a, 1000)
    first = send(client, a, b, 300, "a-b")
    replay = send(client, a, b, 300, "a-b")
    assert (first.status_code, replay.status_code) == (201, 200)
    assert first.json() == replay.json()
    assert send(client, a, b, 301, "a-b").status_code == 409
    assert balance(client, a) == 700


def test_funding_is_idempotent(client):
    a = account(client, "Alice")
    assert fund(client, a, 20).status_code == 201
    assert fund(client, a, 20).status_code == 200
    assert fund(client, a, 25).status_code == 409
    assert balance(client, a) == 20


def test_no_overdraft_and_no_audit_entry_on_failure(client):
    a, b = account(client, "Alice"), account(client, "Bob")
    fund(client, a, 10)
    response = send(client, a, b, 11)
    assert response.status_code == 409
    assert response.json()["error"] == "insufficient_funds"
    assert (balance(client, a), balance(client, b)) == (10, 0)
    assert client.get(f"/accounts/{b}/history").json() == []


@pytest.mark.parametrize("amount", [0, -1, 1.5, "100", True, 100_000_000_001])
def test_money_must_be_positive_integer_minor_units(client, amount):
    a, b = account(client, "Alice"), account(client, "Bob")
    assert send(client, a, b, amount).status_code == 422


def test_same_account_unknown_and_no_treasury_spending(client):
    a = account(client, "Alice")
    assert send(client, a, a, 10).status_code == 422
    assert send(client, a, str(uuid4()), 10).status_code == 404
    assert send(client, TREASURY_ID, a, 10).status_code == 422
    assert send(client, a, TREASURY_ID, 10).status_code == 422


def test_header_validation_and_history_pagination(client):
    a, b = account(client, "Alice"), account(client, "Bob")
    assert client.post("/transfers", json={"source_id": a, "destination_id": b,
                       "amount_pence": 5}).status_code == 422
    fund(client, a, 100)
    send(client, a, b, 10)
    send(client, a, b, 15)
    page1 = client.get(f"/accounts/{a}/history?limit=1").json()
    page2 = client.get(f"/accounts/{a}/history?limit=1&offset=1").json()
    assert len(page1) == len(page2) == 1
    assert page1[0]["id"] != page2[0]["id"]


def concurrent_calls(functions):
    start = Barrier(len(functions))
    def invoke(fn):
        start.wait(timeout=5)
        return fn()
    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return [f.result(timeout=15) for f in [pool.submit(invoke, fn) for fn in functions]]


def test_concurrent_spends_cannot_overdraw(client):
    a, b, c = [account(client, n) for n in ["Alice", "Bob", "Charlie"]]
    fund(client, a, 100)
    first, second = concurrent_calls([lambda: send(client, a, b, 80),
                                     lambda: send(client, a, c, 80)])
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    assert balance(client, a) == 20
    assert balance(client, b) + balance(client, c) == 80


def test_concurrent_retry_posts_once(client):
    a, b = account(client, "Alice"), account(client, "Bob")
    fund(client, a, 100)
    one, two = concurrent_calls([lambda: send(client, a, b, 40, "same"),
                                 lambda: send(client, a, b, 40, "same")])
    assert sorted([one.status_code, two.status_code]) == [200, 201]
    assert one.json()["id"] == two.json()["id"]
    assert balance(client, a) == 60


def test_disjoint_concurrent_key_conflict_rolls_back(client):
    a, b, c, d = [account(client, n) for n in ["A", "B", "C", "D"]]
    fund(client, a, 100, "fund-a")
    fund(client, c, 100, "fund-c")
    one, two = concurrent_calls([lambda: send(client, a, b, 30, "shared"),
                                 lambda: send(client, c, d, 40, "shared")])
    assert sorted([one.status_code, two.status_code]) == [201, 409]
    assert balance(client, a) + balance(client, b) == 100
    assert balance(client, c) + balance(client, d) == 100
    assert (balance(client, b), balance(client, d)) in [(30, 0), (0, 40)]


def test_dashboard(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "LOCAL SIMULATION" in response.text
    assert "/transfers" in response.text
