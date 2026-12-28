"""Vercel Python serverless entrypoint for the FastAPI app.

The React frontend is built as static output; all /api/* requests are
rewritten to this ASGI app by vercel.json.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import app  # noqa: E402,F401
