"""Local dashboard resources shipped alongside the REST API."""
from pathlib import Path

STATIC_DIR = Path(__file__).with_name("static")
HTML = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
