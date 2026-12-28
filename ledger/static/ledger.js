"use strict";

const $ = id => document.getElementById(id);
const storageKey = "penny-ledger.session.v1";
const treasury = "00000000-0000-0000-0000-000000000000";
const gbp = new Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" });
const date = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"
});
const money = pence => gbp.format(pence / 100);
const names = ["Alice", "Bob"];
const accountPath = id => "/accounts/" + encodeURIComponent(id);

const amountField = $("amount");
let rejectedEdit = false;

function pence(text) {
  if (!/^[0-9]{1,12}$/.test(text)) return null;
  const amount = Number(text);
  return amount > 0 && amount <= 100_000_000_000 ? amount : null;
}

// Reject an entire invalid edit. Stripping punctuation could turn a pasted
// "1e3" into 13 or "-50" into a positive transfer.
function rejectEdit(event, text) {
  if (!/[^0-9]/.test(text)) return;
  event.preventDefault();
  rejectedEdit = true;
  problem("amount", "Use digits only. Enter 275 for £2.75.");
  updateControls();
}

amountField.addEventListener("beforeinput", event => {
  if (event.data) rejectEdit(event, event.data);
});
amountField.addEventListener("paste", event => rejectEdit(event, event.clipboardData.getData("text")));
amountField.addEventListener("drop", event => rejectEdit(event, event.dataTransfer.getData("text")));
amountField.addEventListener("input", event => {
  // Some keyboards and autofill edits skip cancellable beforeinput.
  if (/[^0-9]/.test(amountField.value)) {
    const text = amountField.value;
    amountField.value = "";
    rejectEdit(event, text);
    return;
  }
  rejectedEdit = false;
  clearErrors();
  updateControls();
});

function makeKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, "0")).join("");
}

function readDemo() {
  if (window.pennySession) return window.pennySession.restore();
  try {
    const saved = JSON.parse(sessionStorage.getItem(storageKey));
    if (saved?.ids?.length === 2 || saved?.setup?.key) return saved;
  } catch {
    $("storageWarning").hidden = false;
  }
  return {};
}

function saveDemo() {
  if (window.pennySession) return window.pennySession.save(demo);
  try {
    sessionStorage.setItem(storageKey, JSON.stringify(demo));
  } catch {
    $("storageWarning").hidden = false;
  }
}

let demo = readDemo();
let accounts = [];
let historyRows = [];
let sender = 0;
let filter = "all";
let visibleRows = 6;
let busy = false;
let stale = false;

async function api(path, body, key) {
  const options = { cache: "no-store", signal: AbortSignal.timeout(12000) };
  if (body) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    if (key) options.headers["Idempotency-Key"] = key;
    options.body = JSON.stringify(body);
  }
  const response = await (window.pennyRequest || fetch)(path, options);
  const data = await response.json();
  if (!response.ok) {
    const message = typeof data.detail === "string" ? data.detail : "Request rejected.";
    throw Object.assign(new Error(message), { status: response.status, code: data.error });
  }
  return { data, status: response.status };
}

function updateControls() {
  $("transfer").setAttribute("aria-busy", String(busy));
  if (window.pennySession?.stopped) return;
  $("controls").disabled = busy || stale || !accounts.length;
  $("refresh").disabled = busy || !demo.ids;
  $("reset").disabled = busy;
  $("retry").disabled = busy;
  $("another").disabled = busy;
  $("recover").disabled = busy;
  const value = rejectedEdit ? null : pence(amountField.value);
  $("send").disabled = rejectedEdit;
  $("sendText").textContent = !accounts.length ? (busy ? "Preparing demo…" : "Demo unavailable")
    : busy ? "Working…" : value ? "Send " + money(value) : "Send transfer";
}

async function run(action) {
  if (busy) return;
  busy = true;
  updateControls();
  try {
    await action();
  } finally {
    busy = false;
    updateControls();
  }
}

function warning(text, action) {
  if (window.pennySession?.stopped) return; // Preserve the browser worker’s reload action.
  $("notice").hidden = !text;
  $("warning").textContent = text;
  $("recover").onclick = action ? () => run(action) : null;
  $("recover").hidden = !action;
  $("recover").textContent = action === setup ? "Retry setup" : "Refresh";
}

function announce(text) {
  $("announcement").textContent = text;
}

function showDirection() {
  $("from").textContent = names[sender];
  $("to").textContent = names[1 - sender];
  $("available").textContent = accounts.length
    ? money(accounts[sender].balance_pence) + " available" : "";
}

function label(id) {
  if (id === treasury) return "Demo treasury";
  const index = demo.ids.indexOf(id);
  return index === -1 ? "Account " + id.slice(0, 8) : names[index];
}

function fields(list, entries) {
  list.replaceChildren();
  for (const [key, value] of entries) {
    const term = document.createElement("dt");
    const detail = document.createElement("dd");
    term.textContent = key;
    detail.textContent = value;
    list.append(term, detail);
  }
}

function activityRow(row) {
  const item = $("row").content.firstElementChild.cloneNode(true);
  const funding = row.source_id === treasury;
  const find = selector => item.querySelector(selector);
  item.classList.toggle("funding", funding);
  find(".symbol use").setAttribute("href", funding ? "#fund" : "#swapIcon");
  find(".transaction strong").textContent = label(row.source_id) + " → " + label(row.destination_id);
  find(".kind").textContent = funding ? "Demo funding" : "Transfer";
  find(".reference").textContent = row.id.slice(0, 8);
  find("time").dateTime = row.created_at;
  find("time").textContent = date.format(new Date(row.created_at));
  find(".amount").textContent = (funding ? "+" : "") + money(row.amount_pence);
  fields(find("dl"), [
    ["Transfer ID", row.id], ["Posted (UTC)", row.created_at],
    ["From", row.source_id], ["To", row.destination_id], ["Pence", row.amount_pence]
  ]);
  return item;
}

function renderActivity() {
  const rows = historyRows.filter(row => filter === "all" ||
    (filter === "funding") === (row.source_id === treasury));
  document.querySelectorAll("[data-filter]").forEach(button =>
    button.setAttribute("aria-pressed", String(button.dataset.filter === filter)));
  $("history").replaceChildren(...rows.slice(0, visibleRows).map(activityRow));
  $("more").hidden = rows.length <= visibleRows;
  $("empty").hidden = rows.length !== 0;
  $("empty").textContent = !accounts.length ? "Activity unavailable."
    : filter === "transfer" ? "No recent transfers. Send a payment to see it here."
    : filter === "funding" ? "No recent funding." : "No recent activity.";
}

function showAll() {
  filter = "all";
  visibleRows = 6;
}

async function refresh() {
  // A read failure must never undo a confirmed write or hide its receipt.
  try {
    const paths = demo.ids.map(accountPath);
    const [alice, bob, first, second] = await Promise.all([
      ...paths.map(path => api(path)),
      ...paths.map(path => api(path + "/history?limit=50"))
    ]);
    accounts = [alice.data, bob.data];
    historyRows = [...new Map([...first.data, ...second.data].map(row => [row.id, row])).values()]
      .sort((a, b) => b.created_at.slice(0, -1).localeCompare(a.created_at.slice(0, -1))
        || b.id.localeCompare(a.id));
    const [a, b] = accounts.map(account => account.balance_pence);
    $("aliceBalance").textContent = money(a);
    $("bobBalance").textContent = money(b);
    $("total").textContent = money(a + b);
    const note = document.querySelector(".note");
    note.classList.toggle("large", a + b >= 10_000);
    note.classList.toggle("wide", a + b >= 100_000_000);
    stale = false;
    warning("");
    showDirection();
    renderActivity();
    announce("Balances updated. Alice " + money(a) + ", Bob " + money(b) + ".");
  } catch (error) {
    stale = true;
    if (!accounts.length) $("empty").textContent = "Activity unavailable.";
    if (error.status === 404) {
      warning("These accounts are no longer available. Reset the demo for a fresh pair.", null);
    } else {
      warning("Couldn’t refresh the ledger. Balances and activity may be out of date.", refresh);
    }
  }
}

async function setup(fresh = false) {
  // Keep the previous session intact until both accounts exist and Alice is funded.
  // Only an explicit reset abandons a draft. A retry must keep its funding key.
  if (fresh || !demo.setup) demo.setup = { ids: [], key: makeKey() };
  const draft = demo.setup;
  saveDemo();
  try {
    for (const name of names.slice(draft.ids.length)) {
      const account = await api("/accounts", { name });
      draft.ids.push(account.data.id);
      saveDemo();
    }
    await api("/demo" + accountPath(draft.ids[0]) + "/fund", { amount_pence: 1000 }, draft.key);
  } catch (error) {
    if (error.status === 404) {
      warning("The setup accounts are no longer available. Reset the demo for a fresh pair.", null);
    } else {
      warning("Couldn’t finish setting up the demo. Any previous accounts are unchanged.", setup);
    }
    if (!accounts.length) $("empty").textContent = "Activity unavailable.";
    return;
  }
  demo = { ids: draft.ids };
  saveDemo();
  accounts = [];
  historyRows = [];
  sender = 0;
  $("total").textContent = $("aliceBalance").textContent = $("bobBalance").textContent = "—";
  $("history").replaceChildren();
  showAll();
  showForm();
  await refresh();
}

function clearErrors() {
  for (const id of ["amount", "key"]) {
    if (id === "amount" && rejectedEdit) continue;
    $(id).removeAttribute("aria-invalid");
    $(id + "Error").hidden = true;
  }
}

function problem(id, text) {
  if (id === "key") $("advanced").open = true;
  $(id).setAttribute("aria-invalid", "true");
  $(id + "Error").textContent = text;
  $(id + "Error").hidden = false;
  requestAnimationFrame(() => $(id).focus());
}

function showForm(order) {
  $("receipt").hidden = true;
  $("payment").hidden = false;
  $("transfer").setAttribute("aria-labelledby", "transferTitle");
  $("advanced").open = false;
  rejectedEdit = false;
  clearErrors();
  amountField.value = order ? String(order.body.amount_pence) : "275";
  $("key").value = order ? order.key : makeKey();
  if (order) sender = demo.ids.indexOf(order.body.source_id);
  showDirection();
}

function showReceipt() {
  const { body, key, result } = demo.order;
  const replay = result?.status === 200;
  $("payment").hidden = true;
  $("receipt").hidden = false;
  $("transfer").setAttribute("aria-labelledby", "resultTitle");
  $("receipt").classList.toggle("uncertain", !result);
  $("resultIcon").setAttribute("href", result ? "#tick" : "#attention");
  $("resultTitle").textContent = !result ? "Outcome unknown"
    : replay ? "Already posted" : "Transfer complete";
  $("http").textContent = result ? "HTTP " + result.status : "";
  $("paid").textContent = money(body.amount_pence);
  $("route").textContent = label(body.source_id) + " → " + label(body.destination_id);
  $("explanation").textContent = !result
    ? "No confirmation received. Retry with the same key to check safely, without paying twice."
    : replay ? "The API returned the original transfer. No money moved again."
    : "Posted to both accounts. A retry uses the same key and won’t pay twice.";
  $("request").open = false;
  const entries = [["Idempotency key", key]];
  if (result) entries.unshift(["Transfer ID", result.data.id], ["Posted (UTC)", result.data.created_at]);
  fields($("requestData"), entries);
  $("another").hidden = !result;
  $("retry").querySelector("span").textContent = result ? "Retry transfer" : "Retry safely";
}

function rejection(error, order) {
  delete demo.order;
  saveDemo();
  showForm(order);
  const prefix = "HTTP " + error.status + " · ";
  if (error.code === "idempotency_conflict") {
    problem("key", prefix + "This key belongs to a different transfer. Generate a new key.");
  } else if (error.code === "insufficient_funds") {
    problem("amount", prefix + names[sender] + " has insufficient funds. No money moved.");
  } else {
    problem("amount", prefix + error.message);
  }
}

async function post(order) {
  // Persist the exact payload before sending. A lost response is not a rejection.
  demo.order = order;
  saveDemo();
  try {
    order.result = await api($("payment").getAttribute("action"), order.body, order.key);
    saveDemo();
  } catch (error) {
    if (!order.result && [404, 409, 422].includes(error.status)) {
      rejection(error, order);
      return;
    }
    showReceipt();
    if (order.result) $("explanation").textContent =
      "The retry could not be confirmed. Your original receipt is shown here.";
    $("resultTitle").focus();
    return;
  }
  showReceipt();
  $("resultTitle").focus();
  showAll();
  await refresh();
}

$("payment").addEventListener("submit", event => {
  event.preventDefault();
  if (busy || stale || !accounts.length || demo.order || rejectedEdit) return;
  clearErrors();
  const amount = pence(amountField.value);
  if (amount === null) {
    problem("amount", "Enter 1 to 100,000,000,000 pence using digits only.");
    return;
  }
  const key = $("key").value;
  if (!/^[A-Za-z0-9._:-]{1,128}$/.test(key)) {
    problem("key", "Use 1–128 letters, numbers, dots, underscores, colons or hyphens.");
    return;
  }
  const body = {
    source_id: demo.ids[sender],
    destination_id: demo.ids[1 - sender],
    amount_pence: amount
  };
  run(() => post({ body, key }));
});

$("key").addEventListener("input", clearErrors);
$("newKey").addEventListener("click", () => {
  $("key").value = makeKey();
  clearErrors();
  announce("New idempotency key generated.");
});
$("swap").addEventListener("click", () => {
  sender = 1 - sender;
  clearErrors();
  showDirection();
  announce("From " + names[sender] + " to " + names[1 - sender] + ".");
});
$("retry").addEventListener("click", () => run(() => post(demo.order)));
$("another").addEventListener("click", () => {
  sender = demo.ids.indexOf(demo.order.body.source_id);
  delete demo.order;
  saveDemo();
  showForm();
  updateControls();
  amountField.focus();
  amountField.select();
});
$("refresh").addEventListener("click", () => run(refresh));
$("reset").addEventListener("click", () => {
  $("uncertainReset").hidden = !demo.order || Boolean(demo.order.result);
  $("confirmReset").setAttribute("aria-describedby",
    $("uncertainReset").hidden ? "resetInfo" : "resetInfo uncertainReset");
  $("confirmReset").returnValue = "";
  $("confirmReset").showModal();
});
$("confirmReset").addEventListener("close", () => {
  if ($("confirmReset").returnValue === "confirm") run(() => setup(true));
});
document.querySelectorAll("[data-filter]").forEach(button => {
  button.addEventListener("click", () => {
    filter = button.dataset.filter;
    visibleRows = 6;
    renderActivity();
    announce($("empty").hidden ? button.textContent + " activity shown." : $("empty").textContent);
  });
});
$("more").addEventListener("click", () => {
  const next = visibleRows;
  visibleRows += 6;
  renderActivity();
  $("history").children[next]?.querySelector("summary").focus();
});

// Loading HTML is read-only. Only a new browser session needs the demo endpoints.
run(async () => {
  if (demo.ids) {
    if (demo.order) showReceipt();
    else showForm();
    await refresh();
    if (demo.setup) warning("Setup was interrupted. Your previous accounts are still open.", setup);
  } else if (demo.setup) {
    warning("Demo setup was interrupted.", setup);
    $("empty").textContent = "Activity unavailable.";
  } else {
    await setup();
  }
});
