"""Vercel FastAPI framework-preset entrypoint.

Vercel detects FastAPI from requirements.txt and looks for a top-level ASGI
`app` in supported entrypoints (index.py, app.py, server.py, main.py, wsgi.py,
asgi.py). This file puts the backend package on sys.path and exports the same
FastAPI application used by local uvicorn and Docker.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

from app.main import app  # noqa: E402,F401
