"""Run the unmodified Penny Ledger FastAPI application in this browser tab."""
import base64
import json
import os
import sys
from pathlib import Path

import anyio.to_thread
import httpx

sys.path.insert(0, os.getcwd())
from ledger.main import app


# WebAssembly here has no native thread pool. The browser already runs this
# interpreter in a dedicated worker and serialises requests before dispatch.
async def inline(function, *args, **thread_options):
    return function(*args)


anyio.to_thread.run_sync = inline


async def start():
    global lifespan, client
    lifespan = app.router.lifespan_context(app)
    await lifespan.__aenter__()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://ledger.invalid",
        trust_env=False,
    )
    response = await client.get("/health")
    response.raise_for_status()


async def send(encoded):
    request = json.loads(encoded)
    response = await client.request(
        request["method"],
        request["path"],
        headers=request["headers"],
        content=request.get("body"),
    )
    result = {"status": response.status_code, "body": response.text}
    # SQLite commits to the virtual filesystem before returning HTTP 201.
    # Copy the file to sessionStorage so a tab refresh retains its audit log.
    if response.status_code == 201:
        result["snapshot"] = base64.b64encode(Path("ledger.db").read_bytes()).decode()
    return json.dumps(result)
