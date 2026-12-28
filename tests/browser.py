"""Optional real-browser checks. Run explicitly with pytest tests/browser.py."""

import os
import socket
from threading import Thread
from uuid import uuid4

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from ledger.main import create_app


@pytest.fixture(scope="module")
def application(tmp_path_factory):
    db = tmp_path_factory.mktemp("browser") / "ledger.db"
    app = create_app(f"sqlite:///{db}")
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    # Bind before starting the thread to avoid a race for the ephemeral port.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            worker.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    name = os.getenv("PENNY_BROWSER", "chromium")
    with sync_playwright() as playwright:
        if name == "chrome":
            instance = playwright.chromium.launch(channel="chrome")
        else:
            instance = getattr(playwright, name).launch()
        yield instance
        instance.close()


@pytest.fixture
def page(application, browser):
    context = browser.new_context(base_url=application, locale="en-GB", reduced_motion="reduce")
    tab = context.new_page()
    errors = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    tab.goto("/")
    expect(tab.locator("#send")).to_be_enabled(timeout=15000)
    balances(tab, "£10.00", "£0.00", 1)
    yield tab
    context.close()
    assert not errors


def balances(page, alice, bob, rows):
    expect(page.locator("#aliceBalance")).to_have_text(alice)
    expect(page.locator("#bobBalance")).to_have_text(bob)
    expect(page.locator("#total")).to_have_text("£10.00")
    expect(page.locator("#history li")).to_have_count(rows)


def transfer(page, status=201, button="#send"):
    with page.expect_response("**/transfers") as result:
        page.locator(button).click()
    response = result.value
    assert response.status == status
    expect(page.locator("#transfer")).to_have_attribute("aria-busy", "false")
    return response.json()


def test_transfer_retry_reverse_and_reset(page):
    original = transfer(page)
    assert original["amount_pence"] == 275
    balances(page, "£7.25", "£2.75", 2)
    expect(page.locator("#http")).to_have_text("HTTP 201")
    page.reload()
    expect(page.locator("#retry")).to_be_enabled()
    assert transfer(page, 200, "#retry") == original
    expect(page.locator("#http")).to_have_text("HTTP 200")
    balances(page, "£7.25", "£2.75", 2)
    page.locator("#request summary").click()
    expect(page.locator("#requestData")).to_contain_text(original["id"])

    page.locator("#another").click()
    page.get_by_role("button", name="Swap sender and recipient").click()
    page.get_by_label("Amount in pence").fill("1")
    reverse = transfer(page)
    assert reverse["source_id"] == original["destination_id"]
    balances(page, "£7.26", "£2.74", 3)

    page.locator("#reset").click()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()
    balances(page, "£7.26", "£2.74", 3)
    page.locator("#reset").click()
    with page.expect_response("**/fund") as funding:
        page.get_by_role("dialog").get_by_role("button", name="Reset demo").click()
    assert funding.value.json()["destination_id"] != original["source_id"]
    balances(page, "£10.00", "£0.00", 1)
    old = "/accounts/" + original["source_id"]
    assert page.request.get(old).json()["balance_pence"] == 726
    assert len(page.request.get(old + "/history").json()) == 3


def test_amount_accepts_only_integer_pence(page):
    field = page.get_by_label("Amount in pence")
    send = page.locator("#send")
    expect(field).to_have_attribute("inputmode", "numeric")
    expect(field).to_have_value("275")
    expect(send).to_have_text("Send £2.75")
    field.focus()
    for text in ("x", "e", "+", "-", ".", ",", " ", "£"):
        field.press_sequentially(text)
        expect(field).to_have_value("275")
        expect(send).to_be_disabled()
        expect(page.locator("#amountError")).to_contain_text("digits only")
    # A rejected edit cannot accidentally post the previously visible amount.
    field.press("Enter")
    balances(page, "£10.00", "£0.00", 1)
    field.press("End")  # Focus alone can leave the caret at the start.
    field.press("Backspace")
    expect(send).to_have_text("Send £0.27")
    for kind in ("paste", "drop"):
        prevented = field.evaluate("""(field, kind) => {
            const e = new Event(kind, {bubbles: true, cancelable: true});
            const data = {getData: () => "1e3"};
            Object.defineProperty(e, kind === "paste" ? "clipboardData" : "dataTransfer",
                                  {value: data});
            return !field.dispatchEvent(e);
        }""", kind)
        assert prevented
        expect(field).to_have_value("27")
        expect(send).to_be_disabled()
    for text in ("-50", "1.0", "1e3", "1 2", "£2", "１", "1,000"):
        field.evaluate("""(el, text) => {
            el.value = text;
            el.dispatchEvent(new Event("input", {bubbles: true}));
        }""", text)
        expect(field).to_have_value("")
        expect(send).to_be_disabled()
    field.press_sequentially("105")
    expect(send).to_have_text("Send £1.05")
    assert transfer(page)["amount_pence"] == 105
    balances(page, "£8.95", "£1.05", 2)


def test_rejected_requests_and_precise_amounts(page):
    for text in ("", "0", "000", "100000000001", "1000000000000"):
        page.locator("#amount").fill(text)
        page.locator("#send").click()
        expect(page.locator("#amount")).to_have_attribute("aria-invalid", "true")
    page.locator("#amount").fill("29")
    page.locator("#advanced summary").click()
    page.locator("#key").fill("spaces not allowed")
    page.locator("#send").click()
    expect(page.locator("#keyError")).to_be_visible()
    page.locator("#newKey").click()
    key = page.locator("#key").input_value()
    assert transfer(page)["amount_pence"] == 29
    page.locator("#another").click()
    page.locator("#advanced summary").click()
    page.locator("#key").fill(key)
    assert transfer(page, 409)["error"] == "idempotency_conflict"
    expect(page.locator("#keyError")).to_contain_text("HTTP 409")
    page.locator("#newKey").click()
    page.locator("#amount").fill("10000")
    assert transfer(page, 409)["error"] == "insufficient_funds"
    expect(page.locator("#amountError")).to_contain_text("insufficient funds")
    expect(page.locator("#amount")).to_have_value("10000")
    balances(page, "£9.71", "£0.29", 2)


def test_successful_post_but_lost_response(page):
    posted = []

    def drop_confirmation(route):
        posted.append(route.fetch().json())
        route.abort()

    page.route("**/transfers", drop_confirmation, times=1)
    page.locator("#send").click()
    expect(page.locator("#resultTitle")).to_have_text("Outcome unknown")
    expect(page.locator("#another")).to_be_hidden()
    page.reload()
    expect(page.locator("#resultTitle")).to_have_text("Outcome unknown")
    assert transfer(page, 200, "#retry") == posted[0]
    balances(page, "£7.25", "£2.75", 2)


def test_failed_read_preserves_receipt(page):
    page.route("**/accounts/*/history?*", lambda route: route.abort(), times=1)
    result = transfer(page)
    expect(page.locator("#notice")).to_contain_text("Couldn’t refresh")
    expect(page.locator("#http")).to_have_text("HTTP 201")
    page.locator("#recover").click()
    expect(page.locator("#notice")).to_be_hidden()
    balances(page, "£7.25", "£2.75", 2)
    page.locator("#history summary").first.click()
    expect(page.locator("#history dl").first).to_contain_text(result["id"])


def test_funding_retry_reuses_the_same_key(page):
    committed = []

    def drop_confirmation(route):
        committed.append(route.fetch().json())
        route.abort()

    page.route("**/fund", drop_confirmation, times=1)
    page.locator("#reset").click()
    page.get_by_role("dialog").get_by_role("button", name="Reset demo").click()
    expect(page.locator("#recover")).to_have_text("Retry setup")
    with page.expect_response("**/fund") as funding:
        page.locator("#recover").click()
    assert funding.value.status == 200
    assert funding.value.json() == committed[0]
    expect(page.locator("#notice")).to_be_hidden()
    balances(page, "£10.00", "£0.00", 1)

def test_external_accounts_history_and_filters(page):
    payment = transfer(page)
    outsider = page.request.post("/accounts", data={"name": "Another account"}).json()["id"]
    url = "/accounts/" + payment["source_id"]
    for _ in range(6):
        sent = page.request.post("/transfers", headers={"Idempotency-Key": str(uuid4())}, data={
            "source_id": payment["source_id"], "destination_id": outsider, "amount_pence": 1,
        })
        assert sent.status == 201
    page.get_by_role("button", name="Refresh balances").click()
    expect(page.locator("#total")).to_have_text("£9.94")
    expect(page.locator("#history li")).to_have_count(6)
    expect(page.locator("#history strong").first).to_contain_text("Account " + outsider[:8])
    page.locator("#more").click()
    expect(page.locator("#history li")).to_have_count(8)
    page.get_by_role("button", name="Funding", exact=True).click()
    expect(page.locator("#history li")).to_have_count(1)
    page.get_by_role("button", name="Transfers", exact=True).click()
    page.locator("#more").click()
    expect(page.locator("#history li")).to_have_count(7)
    assert len(page.request.get(url + "/history").json()) == 8


def test_keyboard_mobile_and_expanded_details(page):
    page.locator("#swap").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#from")).to_have_text("Bob")
    page.keyboard.press("Space")
    expect(page.locator("#from")).to_have_text("Alice")
    page.locator("#advanced summary").click()
    page.locator("#history summary").first.click()
    page.evaluate("document.fonts.ready")
    for width, height in [(320, 568), (375, 812), (844, 390), (768, 1024),
                          (861, 800), (1024, 768), (1440, 900)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.locator("#send").bounding_box()["height"] >= 44
    page.set_viewport_size({"width": 375, "height": 812})
    page.locator("#amount").fill("150")
    page.keyboard.press("Enter")
    balances(page, "£8.50", "£1.50", 2)
    expect(page.locator("#resultTitle")).to_be_focused()
    page.locator("#request summary").click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#another").click()
    expect(page.locator("#amount")).to_be_focused()


def test_confirmed_reset_discards_an_unrecoverable_draft(page):
    # An interrupted setup can outlive a deleted or replaced local database.
    page.evaluate("""ids => {
        const storage = "penny-ledger.session.v1";
        const demo = JSON.parse(sessionStorage.getItem(storage));
        demo.setup = {ids, key: "old-funding-request"};
        sessionStorage.setItem(storage, JSON.stringify(demo));
    }""", [str(uuid4()), str(uuid4())])
    page.reload()
    expect(page.locator("#recover")).to_have_text("Retry setup")
    with page.expect_response("**/fund") as missing:
        page.locator("#recover").click()
    assert missing.value.status == 404
    page.locator("#reset").click()
    with page.expect_response("**/fund") as fresh:
        page.get_by_role("dialog").get_by_role("button", name="Reset demo").click()
    assert fresh.value.status == 201
    expect(page.locator("#notice")).to_be_hidden()
    balances(page, "£10.00", "£0.00", 1)


@pytest.mark.skipif(
    not (os.getenv("GITHUB_ACTIONS") or os.getenv("PENNY_TEST_DEMO")),
    reason="The browser build downloads Pyodide. Set PENNY_TEST_DEMO=1 to include it.",
)
def test_static_demo(browser, tmp_path, capsys):
    """Serve only the release files under a project path, with no API server."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    from demo.build import build

    build(tmp_path / "python-payment-ledger")
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        context = browser.new_context(locale="en-GB", reduced_motion="reduce",
                                      viewport={"width": 375, "height": 812})
        try:
            tab = context.new_page()
            errors, posts = [], []
            context.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
            context.on("requestfailed", lambda r: errors.append(f"{r.url} {r.failure}"))
            context.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
            tab.on("pageerror", lambda error: errors.append(str(error)))
            tab.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            tab.goto(f"http://127.0.0.1:{server.server_port}/python-payment-ledger/")
            expect(tab.locator(".simulation")).to_contain_text("No real money")
            expect(tab.locator("#send:enabled, #notice:not([hidden])")).to_be_visible(timeout=95000)
            if not tab.locator("#send").is_enabled():
                pytest.fail("\n".join(errors) or tab.locator("#notice").inner_text())
            balances(tab, "£10.00", "£0.00", 1)
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
            amount = tab.get_by_label("Amount in pence")
            amount.press_sequentially("e")
            expect(tab.locator("#send")).to_be_disabled()
            amount.fill("275")
            expect(tab.locator("#send")).to_have_text("Send £2.75")
            tab.locator("#send").click()
            expect(tab.locator("#http")).to_have_text("HTTP 201")
            balances(tab, "£7.25", "£2.75", 2)
            tab.locator("#request summary").click()
            original = tab.locator("#requestData dd").first.inner_text()
            key = tab.locator("#requestData dd").last.inner_text()
            tab.reload()
            expect(tab.locator("#retry")).to_be_visible(timeout=95000)
            expect(tab.locator("#retry")).to_be_enabled(timeout=95000)
            tab.locator("#retry").click()
            expect(tab.locator("#http")).to_have_text("HTTP 200")
            tab.locator("#request summary").click()
            expect(tab.locator("#requestData dd").first).to_have_text(original)
            balances(tab, "£7.25", "£2.75", 2)
            tab.locator("#another").click()
            # Produce the README preview from this isolated simulated session.
            tab.set_viewport_size({"width": 1280, "height": 840})
            amount.evaluate("(input) => input.blur()")
            tab.evaluate("document.fonts.ready")
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
            # Export this release's preview from the CI browser for the documentation commit.
            if os.getenv("GITHUB_ACTIONS"):
                import base64
                preview = base64.b64encode(tab.screenshot(full_page=True)).decode("ascii")
                with capsys.disabled():
                    print("\nREADME screenshot")
                    for i in range(0, len(preview), 4096):
                        print("PNG", i, preview[i:i + 4096])
                    print("End of README screenshot")
            tab.set_viewport_size({"width": 375, "height": 812})
            amount.fill("1")
            tab.locator("#advanced summary").click()
            tab.locator("#key").fill(key)
            tab.locator("#send").click()
            expect(tab.locator("#keyError")).to_contain_text("HTTP 409")
            tab.locator("#newKey").click()
            amount.fill("10000")
            tab.locator("#send").click()
            expect(tab.locator("#amountError")).to_contain_text("insufficient funds")
            balances(tab, "£7.25", "£2.75", 2)
            tab.locator("#swap").click()
            amount.fill("1")
            tab.locator("#send").click()
            balances(tab, "£7.26", "£2.74", 3)
            tab.locator("#reset").click()
            tab.get_by_role("dialog").get_by_role("button", name="Reset demo").click()
            balances(tab, "£10.00", "£0.00", 1)
            assert not posts, "A simulated payment left the browser"
            assert not errors

            # A failed refresh must not replace the fatal reload action with a
            # retry that posts to a dead worker. Simulate a worker crash once.
            tab.evaluate("""() => {
                Worker.prototype.postMessage = function () {
                    this.dispatchEvent(new ErrorEvent("error", {message: "test crash"}));
                };
            }""")
            tab.locator("#refresh").click()
            expect(tab.locator("#transfer")).to_have_attribute("aria-busy", "false")
            expect(tab.locator("#recover")).to_have_text("Reload demo")
            expect(tab.locator("#send")).to_be_disabled()
            expect(tab.locator("#refresh")).to_be_disabled()
        finally:
            context.close()
            server.shutdown()
            thread.join(timeout=5)
