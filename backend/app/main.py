"""FastAPI application for missing-source-demo.

Run from the repository root with:
    .venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from app.banner import BANNER, RESULTS_LABEL
from app.config import (
    confidence_threshold,
    extractor_name,
    frontend_dist,
    r6_fp_budget,
    r6_min_routing_precision,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.extractors.claude import ExtractorConfigurationError
from app.models import ReviewDecisionError
from app import service


@asynccontextmanager
async def lifespan(_app: FastAPI):
    print(BANNER)
    print(f"{RESULTS_LABEL} - extractor={extractor_name()}")
    yield


app = FastAPI(
    title="missing-source-demo",
    description="SYNTHETIC DEMO - NOT REAL DATA. Financial review evidence routing and learning loop.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RuleToggle(BaseModel):
    enabled: bool


@app.exception_handler(ExtractorConfigurationError)
async def extractor_config_error(_request, exc: ExtractorConfigurationError):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "extractor": extractor_name(),
        "anthropic_api_key_set": bool(os.getenv("ANTHROPIC_API_KEY")),
        "model_name_set": bool(os.getenv("MODEL_NAME")),
        "confidence_threshold": confidence_threshold(),
        "rule_cluster_threshold": rule_cluster_threshold(),
        "rule_min_precision": rule_min_precision(),
        "rule_min_support": rule_min_support(),
        "r6_min_routing_precision": r6_min_routing_precision(),
        "r6_fp_budget": r6_fp_budget(),
    }


@app.get("/api/walkthrough")
def walkthrough() -> dict:
    return service.get_walkthrough()


@app.get("/api/queue")
def queue() -> dict:
    return service.get_queue()


@app.get("/api/records/{record_id}")
def record_detail(record_id: str) -> dict:
    try:
        return service.get_record_detail(record_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/records/{record_id}/review")
def review(record_id: str, payload: dict) -> dict:
    try:
        return service.submit_review(record_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/audit")
def audit(limit: int | None = None) -> dict:
    return service.get_audit_log(limit)


@app.get("/api/eval")
def eval_view() -> dict:
    return service.get_eval_view()


@app.get("/api/rules")
def rules_view() -> dict:
    return service.get_rules_view()


@app.post("/api/rules/{rule_id}/toggle")
def toggle_rule(rule_id: str, payload: RuleToggle) -> dict:
    try:
        return service.toggle_rule(rule_id, payload.enabled)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Built React frontend (optional in dev; Vite proxies /api to this server)
# ---------------------------------------------------------------------------

DIST = frontend_dist()


@app.get("/{full_path:path}", include_in_schema=False)
def frontend(full_path: str):
    if full_path.startswith("api"):
        raise HTTPException(status_code=404, detail="Not found")
    if DIST.exists():
        if full_path:
            candidate = (DIST / full_path).resolve()
            try:
                candidate.relative_to(DIST.resolve())
            except ValueError:
                candidate = Path("/nonexistent")
            if candidate.is_file():
                return FileResponse(candidate)
        index = DIST / "index.html"
        if index.exists():
            return FileResponse(index)
    return HTMLResponse(
        "<h1>missing-source-demo API is running</h1>"
        "<p>SYNTHETIC DEMO - NOT REAL DATA</p>"
        "<p>The frontend has not been built yet. Run <code>make setup</code> then "
        "<code>make run</code>, or run the Vite dev server from <code>frontend/</code>.</p>",
        status_code=200,
    )
