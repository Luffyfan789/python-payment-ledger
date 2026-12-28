# Penny Ledger

**[Try the live demo →](https://luffyfan789.github.io/python-payment-ledger/)** · No installation or sign-in. The first visit loads Python and SQLite in your browser.

A small GBP payment simulator built with Python, FastAPI and SQLAlchemy. Send a payment, repeat the same request and check the resulting balances against the audit trail. The dashboard and local API docs use the same ledger.

[![Penny Ledger dashboard with Alice and Bob's balances, the transfer form and recorded activity](docs/dashboard.png)](https://luffyfan789.github.io/python-payment-ledger/)

**Simulation only.** All funds are fictional. The API has unrestricted demo funding, no authentication and no connection to banks, cards or payment providers. Keep the server on a trusted local machine.

## Online demo

The [public demo](https://luffyfan789.github.io/python-payment-ledger/) runs the same FastAPI handlers, SQLAlchemy models and transfer rules in a dedicated [Pyodide](https://pyodide.org/) worker. SQLite data stays in the browser tab. Refreshing restores the session when browser storage is available. A new tab can start a separate demo. No shared funding endpoint is exposed.

The browser handles requests one at a time. For concurrent requests, PostgreSQL or interactive Swagger documentation, run the server locally. The [browser adapter](demo/) loads a pinned Python runtime from jsDelivr and keeps all transfers inside the tab.

## Run locally

With Python 3.11 or later and SQLite, run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
python -m uvicorn ledger.main:app --host 127.0.0.1 --port 8000
```

On Windows, activate with `.venv\Scripts\Activate.ps1`. Open the [dashboard](http://127.0.0.1:8000/) or [FastAPI docs](http://127.0.0.1:8000/docs). The default database is `./ledger.db`. The dashboard serves its scripts, fonts and illustrations locally. No front-end build is required.

To run with PostgreSQL 16 and Docker Compose, use `docker compose up --build` instead. Open the same links and stop with `docker compose down`. The named volume retains the ledger. Compose uses disposable demo credentials on an internal database network and binds the API to loopback.

For a separately managed database, set `DATABASE_URL` to a SQLAlchemy SQLite URL or a `postgresql+psycopg://` URL before starting the app. Keep connection credentials out of Git.

## Try it

The dashboard uses the REST API to create a pair of demo accounts and fund Alice with £10 on first use. The browser tab keeps the account IDs and current payment request in session storage. Reloading the tab resumes the same demo.

Enter **whole pence** using digits only. The Send button shows the amount in pounds before you confirm.

| Action | What to check |
| --- | --- |
| Enter `275` to send £2.75 from Alice to Bob | HTTP 201. Alice has £7.25 and Bob has £2.75. Open the activity row to see the ID, timestamp and both accounts. |
| Choose **Retry transfer** | HTTP 200. The original ID and timestamp return, with no additional posting. |
| Start a **New transfer** for £100 (`10000` pence) | HTTP 409 for insufficient funds. Balances and history stay unchanged. |
| Copy a successful key from **Request details** and enter it for a different amount | HTTP 409 for an idempotency conflict. Generate a new key for a separate transfer. |
| Swap the direction and send £0.01 (`1` penny) | Bob pays Alice a penny. The combined balance stays at £10. |
| Confirm **Reset demo** | The dashboard switches to a fresh pair. The earlier accounts and transfers remain in the database. |

If the transfer response is lost, **Retry safely** uses the original key, amount and account IDs. A failed balance refresh leaves the last confirmed receipt intact. Recent activity merges the latest 50 records from each account and shows each transfer once.

## REST API

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Check the database connection |
| `POST /accounts` | Create an empty account with `{"name":"Alice"}` |
| `GET /accounts/{id}` | Read the account and its computed balance in pence |
| `POST /demo/accounts/{id}/fund` | Credit simulated funds from the treasury |
| `POST /transfers` | Move integer pence between two accounts |
| `GET /accounts/{id}/history?limit=50&offset=0` | Read entries in reverse chronological order |

Both posting routes require an `Idempotency-Key` header. Try these requests against two fresh account IDs from `POST /accounts`. Use unique keys for each new example.

```sh
BASE=http://127.0.0.1:8000
ALICE='<alice-id>'
BOB='<bob-id>'
curl -i -X POST "$BASE/demo/accounts/$ALICE/fund" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: sample-fund-1' \
  -d '{"amount_pence":1000}'
curl -i -X POST "$BASE/transfers" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: sample-transfer-1' \
  -d "{\"source_id\":\"$ALICE\",\"destination_id\":\"$BOB\",\"amount_pence\":275}"
curl "$BASE/accounts/$ALICE/history"
```

A new posting returns 201. An identical replay returns 200. Unknown accounts return 404, key conflicts and overdrafts return 409, and invalid inputs return 422.

## How balances stay consistent

- **Integer pence.** The API accepts positive integers up to 100,000,000,000 pence. Browser input is split into whole pounds and fractional digits before submission.
- **One row per posting.** Each transfer records both its source and destination. One row represents equal and opposite entries. Balances are derived from signed history, including the treasury. The dashboard total covers just the two demo accounts.
- **Atomic writes.** PostgreSQL locks both accounts in stable ID order before checking available funds. SQLite uses `BEGIN IMMEDIATE` to serialise writers.
- **Idempotency.** The service checks the key before checking funds. A unique constraint also covers the case where disjoint account pairs race to use the same key. The losing transaction rolls back before reading the winning entry.
- **Audit history.** The API appends transfers and provides no edit or delete operation. The simulation has no database-level tamper protection.

The HTTP routes live in [main.py](ledger/main.py), transaction rules in [service.py](ledger/service.py) and schema in [db.py](ledger/db.py). The [dashboard](ledger/static/) uses native HTML, CSS and JavaScript. This educational, AI-assisted project assumes PostgreSQL read-committed isolation and a single schema initialiser. Summing history for every balance is intentionally straightforward and grows more expensive as the ledger grows.

## Tests

```sh
python -m pytest -q
```

The API suite defaults to disposable SQLite databases. It exercises money validation, conservation across the treasury and accounts, idempotency, pagination, overdrafts and concurrent spending. [GitHub Actions](.github/workflows/ci.yml) also runs it against PostgreSQL.

**Only set `TEST_DATABASE_URL` to a disposable database.** The tests drop and recreate the ledger tables. With the Compose database running, create a separate test database once and run

```sh
docker compose exec db createdb -U ledger ledger_test
docker compose run --rm --user root -v "$PWD:/source" -w /source api sh -c \
'pip install -e ".[test]" && TEST_DATABASE_URL=postgresql+psycopg://ledger:local-demo-only@db:5432/ledger_test python -m pytest -q'
```

The optional browser checks start a real loopback Uvicorn server with an isolated SQLite database. They cover the payment flow, response loss, refresh failures, reset, history filters, keyboard controls and mobile layouts.

```sh
python -m pip install -e '.[test,browser]'
python -m playwright install chromium webkit
python -m pytest -q tests/browser.py
PENNY_BROWSER=webkit python -m pytest -q tests/browser.py
```

Set `PENNY_BROWSER=chrome` to use an existing local Chrome installation. CI runs the browser checks in Chrome and smoke-tests both the Compose service and a standalone SQLite container.

## Browser build

Run the following from a fresh checkout to preview the [published files](https://github.com/Luffyfan789/python-payment-ledger/tree/gh-pages) on a local static server. The build writes only to an empty or new `dist/` directory.

```sh
python demo/build.py
python -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Open [the static preview](http://127.0.0.1:8080/). To exercise this build in Chrome, run `PENNY_BROWSER=chrome PENNY_TEST_DEMO=1 python -m pytest -q tests/browser.py` with the browser dependencies installed. The test needs internet access to load Pyodide. It checks transfer, refresh, same-key retry, conflict, overdraft, reversal and reset, and verifies that no payment is posted over the network. Set `PENNY_SCREENSHOT=docs/dashboard.png` on the test command to refresh the README preview.

## Type and illustration

The original penny mark and banknote linework are SVGs. [Instrument Sans](ledger/static/fonts/instrument-sans-OFL.txt) and [Newsreader](ledger/static/fonts/newsreader-OFL.txt) are bundled as Latin variable WOFF2 fonts from Fontsource under the SIL Open Font License 1.1.
