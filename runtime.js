"use strict";

(() => {
  const sessionKey = "penny-ledger.browser.v1";
  const element = id => document.getElementById(id);
  const requests = new Map();
  let counter = 0;
  let worker;
  let started = false;
  let stopped = false;
  let state = {};
  let temporary = false;
  let timeout;

  function failure(message) {
    if (stopped) return;
    stopped = true;
    clearTimeout(timeout);
    worker?.terminate();
    console.error(message);
    for (const { reject, release } of requests.values()) {
      release();
      reject(new Error("Ledger worker unavailable"));
    }
    requests.clear();
    for (const id of ["controls", "refresh", "reset", "retry", "another"]) {
      element(id).disabled = true;
    }
    element("notice").hidden = false;
    element("warning").textContent = started
      ? "The browser ledger stopped. Reload to recover your last saved state."
      : "The Python ledger couldn’t start. Check your connection and reload the demo.";
    element("recover").hidden = false;
    element("recover").disabled = false;
    element("recover").textContent = "Reload demo";
    element("recover").onclick = () => location.reload();
    element("sendText").textContent = "Demo unavailable";
    element("empty").textContent = "Activity unavailable.";
  }

  // A single write checkpoints the exact request and its matching database.
  // Never pair a newer receipt with an older database after a quota error.
  function memoryOnly() {
    temporary = true;
    element("storageWarning").hidden = false;
    element("storageWarning").textContent =
      "This tab can’t save more changes. A reload will lose unsaved transfers.";
  }

  function checkpoint() {
    if (temporary) return;
    try {
      sessionStorage.setItem(sessionKey, JSON.stringify(state));
    } catch {
      memoryOnly();
    }
  }

  try {
    const previous = JSON.parse(sessionStorage.getItem(sessionKey));
    if (previous?.snapshot && typeof previous.snapshot === "string") state = previous;
  } catch {
    memoryOnly();
  }

  window.pennySession = {
    get stopped() { return stopped; },
    restore: () => state.demo || {},
    save(demo) {
      state.demo = demo;
      checkpoint();
    }
  };

  // Match the Fetch response shape used by the self-hosted dashboard.
  window.pennyRequest = (path, { method = "GET", headers = {}, body, signal }) =>
    new Promise((resolve, reject) => {
      if (stopped) return reject(new Error("Ledger worker unavailable"));
      const id = ++counter;
      const abort = () => {
        requests.delete(id);
        reject(signal.reason);
      };
      requests.set(id, { resolve, reject, release: () => signal.removeEventListener("abort", abort) });
      signal.addEventListener("abort", abort, { once: true });
      worker.postMessage({ type: "request", id, request: { method, path, headers, body } });
    });

  function receive({ data }) {
    if (stopped) return;
    if (data.type === "progress") {
      element("sendText").textContent = data.text;
      return;
    }
    if (data.type === "ready" && !started) {
      clearTimeout(timeout);
      started = true;
      const script = document.createElement("script");
      script.src = "./ledger/static/ledger.js";
      script.onerror = () => failure("Dashboard could not load");
      document.head.append(script);
      return;
    }
    // A response may arrive just after the UI timeout. Keep its committed
    // database, so the same-key retry can safely return that receipt.
    if (data.snapshot) {
      state.snapshot = data.snapshot;
      checkpoint();
    }
    if (data.type === "failure" && !data.id) return failure(data.error);
    const waiting = requests.get(data.id);
    if (!waiting) return;
    requests.delete(data.id);
    waiting.release();
    if (data.type === "failure") {
      console.error(data.error);
      waiting.reject(new Error("Could not complete the ledger request"));
    } else {
      waiting.resolve(new Response(data.body, { status: data.status }));
    }
  }

  try {
    worker = new Worker("./ledger-worker.js", { type: "module" });
    worker.onmessage = receive;
    worker.onerror = event => failure(event.message);
    timeout = setTimeout(() => failure("Startup timed out"), 90000);
    worker.postMessage({ type: "start", snapshot: state.snapshot });
  } catch (error) {
    failure(error);
  }
})();
