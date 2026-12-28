"""FastAPI application for grounded-review.

Run from the repository root with:
    .venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from app import service
from app.banner import BANNER, RESULTS_LABEL
from app.config import (
    confidence_threshold,
    extractor_name,
    frontend_dist,
    frontend_public_dir,
    max_request_body_bytes,
    nightly_reset_schedule,
    public_mode,
    r6_fp_budget,
    r6_min_routing_precision,
    rate_limit_max_requests,
    rate_limit_mutation_max_requests,
    rate_limit_window_seconds,
    rule_cluster_threshold,
    rule_min_precision,
    rule_min_support,
)
from app.extractors.claude import ExtractorConfigurationError
from app.models import ReviewDecisionError
from app.security import (
    PUBLIC_MODE_REVIEW_MESSAGE,
    PUBLIC_MODE_TOGGLE_MESSAGE,
    SECURITY_HEADERS,
    PublicModeError,
    body_too_large,
    client_key,
    get_limiters,
    reset_rate_limiters,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    print(BANNER)
    print(
        f"{RESULTS_LABEL} - extractor={extractor_name()} public_mode={public_mode()}"
    )
    yield


app = FastAPI(
    title="grounded-review",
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


def _error_response(
    status_code: int, detail: str, extra_headers: dict[str, str] | None = None
) -> JSONResponse:
    headers = dict(SECURITY_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    return JSONResponse(status_code=status_code, content={"detail": detail}, headers=headers)


@app.middleware("http")
async def security_rate_limit_and_input_limits(request: Request, call_next):
    path = request.url.path
    rate_headers: dict[str, str] = {}
    if path.startswith("/api/"):
        if body_too_large(request.headers.get("content-length")):
            return _error_response(
                413,
                f"Request body too large; maximum is {max_request_body_bytes()} bytes.",
            )
        limiters = get_limiters()
        is_mutation = request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        limiter = limiters["mutation"] if is_mutation else limiters["general"]
        allowed, info = limiter.allow(client_key(request.headers, request.client.host if request.client else None))
        rate_headers = {
            "X-RateLimit-Limit": str(limiter.max_requests),
            "X-RateLimit-Remaining": str(info.get("remaining", 0)),
        }
        if not allowed:
            retry_after = str(info.get("retry_after", 1))
            return _error_response(
                429,
                "Rate limit exceeded. Please retry later.",
                {**rate_headers, "Retry-After": retry_after},
            )

    response = await call_next(request)
    for key, value in SECURITY_HEADERS.items():
        response.headers[key] = value
    for key, value in rate_headers.items():
        response.headers[key] = value
    return response


class RuleToggle(BaseModel):
    enabled: bool


@app.exception_handler(ExtractorConfigurationError)
async def extractor_config_error(_request, exc: ExtractorConfigurationError):
    return _error_response(503, str(exc))


@app.get("/api/health")
def health() -> dict:
    marker = service.last_nightly_reset()
    return {
        "status": "ok",
        "banner": BANNER,
        "results_label": RESULTS_LABEL,
        "public_mode": public_mode(),
        "extractor": extractor_name(),
        "anthropic_api_key_set": bool(os.getenv("ANTHROPIC_API_KEY")),
        "model_name_set": bool(os.getenv("MODEL_NAME")),
        "claude_forced_off_in_public_mode": public_mode()
        and bool(os.getenv("ANTHROPIC_API_KEY")),
        "confidence_threshold": confidence_threshold(),
        "rule_cluster_threshold": rule_cluster_threshold(),
        "rule_min_precision": rule_min_precision(),
        "rule_min_support": rule_min_support(),
        "r6_min_routing_precision": r6_min_routing_precision(),
        "r6_fp_budget": r6_fp_budget(),
        "max_request_body_bytes": max_request_body_bytes(),
        "rate_limit": {
            "max_requests": rate_limit_max_requests(),
            "mutation_max_requests": rate_limit_mutation_max_requests(),
            "window_seconds": rate_limit_window_seconds(),
        },
        "nightly_reset": {
            "schedule": nightly_reset_schedule(),
            "last_reset": marker.get("reset_at") if marker else None,
            "cron_secret_configured": bool(os.getenv("CRON_SECRET")),
        },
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
    except PublicModeError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewDecisionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/audit")
def audit(limit: int | None = Query(default=None, ge=1, le=500)) -> dict:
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
    except PublicModeError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/internal/nightly-reset")
def nightly_reset(request: Request) -> dict:
    try:
        result = service.run_nightly_reset(request.headers.get("authorization"))
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail="Unauthorized") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    reset_rate_limiters()
    return result


# ---------------------------------------------------------------------------
# Built React frontend (optional in dev; Vite proxies /api to this server)
# ---------------------------------------------------------------------------

DIST = frontend_dist()
PUBLIC_DIR = frontend_public_dir()

PUBLIC_FILES: dict[str, tuple[str, str]] = {
    "/robots.txt": ("robots.txt", "text/plain; charset=utf-8"),
    "/sitemap.xml": ("sitemap.xml", "application/xml; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/og-image.png": ("og-image.png", "image/png"),
}


def _public_file(route: str) -> FileResponse:
    filename, media_type = PUBLIC_FILES[route]
    target = PUBLIC_DIR / filename
    if not target.exists():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(target, media_type=media_type, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/robots.txt", include_in_schema=False)
def robots_txt():
    return _public_file("/robots.txt")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml():
    return _public_file("/sitemap.xml")


@app.get("/favicon.svg", include_in_schema=False)
def favicon_svg():
    return _public_file("/favicon.svg")


@app.get("/og-image.png", include_in_schema=False)
def og_image_png():
    return _public_file("/og-image.png")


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
        "<h1>grounded-review API is running</h1>"
        "<p>SYNTHETIC DEMO - NOT REAL DATA</p>"
        "<p>The frontend has not been built yet. Run <code>make setup</code> then "
        "<code>make run</code>, or run the Vite dev server from <code>frontend/</code>.</p>",
        status_code=200,
    )
