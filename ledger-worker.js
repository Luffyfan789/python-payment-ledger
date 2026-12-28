"use strict";

// No API listens on the public internet. The Python service, SQLite file and
// all payment requests live inside this dedicated worker for the current tab.
const distribution = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/";
let send;

async function textFile(path) {
  const response = await fetch(path);
  if (!response.ok) throw Error("Could not load " + path);
  return response.text();
}

async function start(snapshot) {
  const paths = ["ledger/__init__.py", "ledger/main.py", "ledger/service.py",
    "ledger/db.py", "ledger/dashboard.py", "index.html", "bridge.py"];
  const files = Promise.all(paths.map(textFile));
  const { loadPyodide } = await import(distribution + "pyodide.mjs");
  const py = await loadPyodide({ indexURL: distribution });
  postMessage({ type: "progress", text: "Loading FastAPI and SQLite…" });
  await py.loadPackage(["fastapi", "httpx", "sqlalchemy"]);
  const contents = await files;
  py.FS.mkdirTree("ledger/static");
  for (let i = 0; i < paths.length; i++) {
    const path = paths[i] === "index.html" ? "ledger/static/index.html" : paths[i];
    py.FS.writeFile(path, contents[i]);
  }
  if (snapshot) {
    const bytes = Uint8Array.from(atob(snapshot), c => c.charCodeAt(0));
    py.FS.writeFile("ledger.db", bytes);
  }
  postMessage({ type: "progress", text: "Opening your ledger…" });
  await py.runPythonAsync(contents.at(-1) + "\nawait start()", { filename: "bridge.py" });
  send = py.globals.get("send");
  postMessage({ type: "ready" });
}

let queue = Promise.resolve();
self.onmessage = ({ data }) => {
  queue = queue.then(async () => {
    if (data.type === "start") return start(data.snapshot);
    const result = JSON.parse(await send(JSON.stringify(data.request)));
    postMessage({ type: "response", id: data.id, ...result });
  }).catch(error => {
    postMessage({ type: "failure", id: data.id, error: String(error) });
  });
};
