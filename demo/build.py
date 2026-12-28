"""Build the public demo from the dashboard and the real Python ledger."""
from pathlib import Path
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/Luffyfan789/python-payment-ledger"
# An allowlist keeps development databases, credentials and unrelated files out
# of the static site, even when building from a used checkout.
FILES = (
    "ledger/__init__.py", "ledger/dashboard.py", "ledger/db.py",
    "ledger/main.py", "ledger/service.py",
    "ledger/static/ledger.css", "ledger/static/ledger.js",
    "ledger/static/engraving.svg", "ledger/static/penny.svg",
    "ledger/static/fonts/instrument-sans.woff2",
    "ledger/static/fonts/instrument-sans-OFL.txt",
    "ledger/static/fonts/newsreader.woff2",
    "ledger/static/fonts/newsreader-OFL.txt",
)


def page(html):
    """Use project-relative assets, load the worker and label the public build."""
    replacements = (
        ('"/static/', '"./ledger/static/'),
        ('<script src="./ledger/static/ledger.js" defer></script>',
         '''<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>
  <meta name="description" content="Try a GBP transfer, replay it safely and follow the audit trail. A simulated Python ledger running in your browser.">
  <meta name="referrer" content="no-referrer">
  <script src="./runtime.js" defer></script>'''),
        ("LOCAL SIMULATION", "BROWSER SIMULATION"),
        ('href="/docs" target="_blank" rel="noopener">API docs',
         f'href="{REPO}" target="_blank" rel="noopener noreferrer">GitHub'),
        ('href="/docs"', f'href="{REPO}#rest-api"'),
        ("Preparing demo…", "Starting Python…"),
        ('<p id="empty">Loading activity…</p>',
         '<p id="empty" role="status">Starting a private ledger in this tab. '
         'The first load may take a moment.</p>'),
        ("  </main>", f'''    <footer style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;margin-top:28px;color:var(--muted);font-size:.875rem">
      <span id="runtime-label">Python and SQLite run in this tab.</span>
      <a href="{REPO}#rest-api" target="_blank" rel="noopener noreferrer">API guide</a>
    </footer>
  </main>'''),
    )
    for local, public in replacements:
        if local not in html:
            raise ValueError(f"Dashboard changed, update the demo template for {local!r}")
        html = html.replace(local, public)
    return html


def build(output):
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Choose an empty output directory: {output}")
    html = page((ROOT / "ledger/static/index.html").read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(ROOT / name, target)
    for name in ("runtime.js", "ledger-worker.js", "bridge.py"):
        copyfile(ROOT / "demo" / name, output / name)
    (output / "index.html").write_text(html, encoding="utf-8")
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    build(ROOT / "dist")
