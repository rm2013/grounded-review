import json

import pytest
from fastapi.testclient import TestClient

from app.config import extractor_name, public_mode
from app.main import app
from app.security import (
    SECURITY_HEADERS,
    SlidingWindowRateLimiter,
    reset_rate_limiters,
)


def _env(monkeypatch, tmp_path, **extra):
    monkeypatch.setenv("AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("REVIEWS_PATH", str(tmp_path / "reviews.json"))
    monkeypatch.setenv("NIGHTLY_RESET_MARKER_PATH", str(tmp_path / "nightly_reset.json"))
    monkeypatch.delenv("PUBLIC_MODE", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("EXTRACTOR", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    monkeypatch.delenv("CRON_SECRET", raising=False)
    monkeypatch.delenv("MAX_REQUEST_BODY_BYTES", raising=False)
    monkeypatch.delenv("RATE_LIMIT_MAX_REQUESTS", raising=False)
    monkeypatch.delenv("RATE_LIMIT_MUTATION_MAX_REQUESTS", raising=False)
    monkeypatch.delenv("RATE_LIMIT_WINDOW_SECONDS", raising=False)
    for key, value in extra.items():
        monkeypatch.setenv(key, str(value))


def test_sliding_window_limiter_is_deterministic():
    now = [100.0]
    limiter = SlidingWindowRateLimiter(2, 10, clock=lambda: now[0])
    assert limiter.allow("a")[0] is True
    assert limiter.allow("a")[0] is True
    allowed, info = limiter.allow("a")
    assert allowed is False
    assert info["retry_after"] == 10
    assert limiter.allow("b")[0] is True  # separate key
    now[0] = 110.1
    assert limiter.allow("a")[0] is True  # window expired
    assert limiter.allow("a")[0] is True
    limiter.reset()
    assert limiter.allow("a")[0] is True


def test_public_mode_enforced_on_vercel_env_and_forces_mock(monkeypatch):
    monkeypatch.delenv("PUBLIC_MODE", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("EXTRACTOR", raising=False)
    assert public_mode() is False
    assert extractor_name() == "mock"
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("EXTRACTOR", "claude")
    assert public_mode() is True
    assert extractor_name() == "mock"
    monkeypatch.setenv("PUBLIC_MODE", "0")
    assert public_mode() is False
    assert extractor_name() == "claude"
    monkeypatch.setenv("PUBLIC_MODE", "1")
    assert public_mode() is True
    assert extractor_name() == "mock"


def test_security_headers_and_no_cookies(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    with TestClient(app) as client:
        api = client.get("/api/health")
        assert api.status_code == 200
        for name, value in SECURITY_HEADERS.items():
            assert api.headers[name] == value
        assert "max-age=63072000" in api.headers["strict-transport-security"]
        assert "default-src 'self'" in api.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in api.headers["content-security-policy"]
        assert api.headers["x-content-type-options"] == "nosniff"
        assert api.headers["x-frame-options"] == "DENY"
        assert "set-cookie" not in api.headers
        page = client.get("/")
        assert page.status_code == 200
        assert page.headers["x-content-type-options"] == "nosniff"
        assert "set-cookie" not in page.headers


def test_public_mode_blocks_review_and_rule_toggle_without_writing(tmp_path, monkeypatch):
    _env(
        monkeypatch,
        tmp_path,
        PUBLIC_MODE="1",
        EXTRACTOR="claude",
        ANTHROPIC_API_KEY="synthetic-not-a-real-key",
    )
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["public_mode"] is True
        assert health["extractor"] == "mock"
        assert health["claude_forced_off_in_public_mode"] is True
        queue = client.get("/api/queue").json()
        assert queue["public_mode"] is True

        review = client.post(
            "/api/records/record_missing_source/review", json={"field_decisions": {}}
        )
        assert review.status_code == 403
        assert "Public read-only demo" in review.json()["detail"]

        toggle = client.post("/api/rules/DR-001/toggle", json={"enabled": False})
        assert toggle.status_code == 403
        assert "Public read-only demo" in toggle.json()["detail"]

        # Visitor attempts left no runtime files behind.
        assert not (tmp_path / "audit.jsonl").exists()
        assert not (tmp_path / "reviews.json").exists()


def test_rate_limits_for_general_and_mutation_requests(tmp_path, monkeypatch):
    _env(
        monkeypatch,
        tmp_path,
        RATE_LIMIT_MAX_REQUESTS="3",
        RATE_LIMIT_MUTATION_MAX_REQUESTS="2",
        RATE_LIMIT_WINDOW_SECONDS="60",
    )
    reset_rate_limiters()
    with TestClient(app) as client:
        codes = []
        for _ in range(4):
            r = client.get("/api/health")
            codes.append(r.status_code)
            if r.status_code == 200:
                assert r.headers["x-ratelimit-limit"] == "3"
        assert codes == [200, 200, 200, 429]
        blocked = client.get("/api/health")
        assert blocked.status_code == 429
        assert blocked.headers["retry-after"].isdigit()
        assert "Rate limit exceeded" in blocked.json()["detail"]

        # Mutation limiter is a separate bucket (2 requests, then 429).
        m_codes = []
        for _ in range(3):
            r = client.post(
                "/api/records/record_missing_source/review", json={"field_decisions": {}}
            )
            m_codes.append(r.status_code)
        assert m_codes == [422, 422, 429]


def test_request_body_and_parameter_input_limits(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path, MAX_REQUEST_BODY_BYTES="1024")
    with TestClient(app) as client:
        big = {"reviewer": "x", "field_decisions": {"facility_amount": {"action": "edit", "value": "A" * 2000}}}
        r = client.post("/api/records/record_conflicting_amount/review", json=big)
        assert r.status_code == 413
        assert "Request body too large; maximum is 1024 bytes." in r.json()["detail"]
        assert not (tmp_path / "audit.jsonl").exists()

        assert client.get("/api/audit?limit=0").status_code == 422
        assert client.get("/api/audit?limit=9999").status_code == 422


def test_field_value_length_and_unknown_review_keys_are_rejected(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    with TestClient(app) as client:
        too_long = client.post(
            "/api/records/record_conflicting_amount/review",
            json={
                "reviewer": "demo-reviewer",
                "field_decisions": {"facility_amount": {"action": "edit", "value": "A" * 501}},
            },
        )
        assert too_long.status_code == 422
        extra = client.post(
            "/api/records/record_conflicting_amount/review",
            json={
                "reviewer": "demo-reviewer",
                "unexpected": "not allowed",
                "field_decisions": {"facility_amount": {"action": "accept"}},
            },
        )
        assert extra.status_code == 422


def test_nightly_reset_requires_cron_secret_and_clears_runtime(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path, PUBLIC_MODE="1", CRON_SECRET="synthetic-cron-secret")
    audit = tmp_path / "audit.jsonl"
    reviews = tmp_path / "reviews.json"
    audit.write_text('{"event_type":"routing"}\n')
    reviews.write_text('{"record": {"status": "completed"}}\n')
    with TestClient(app) as client:
        assert client.get("/api/internal/nightly-reset").status_code == 401
        assert (
            client.get(
                "/api/internal/nightly-reset", headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )
        ok = client.get(
            "/api/internal/nightly-reset",
            headers={"Authorization": "Bearer synthetic-cron-secret"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["public_mode"] is True
        assert body["schedule"] == "0 3 * * *"
        assert audit.read_text() == ""
        assert reviews.read_text().strip() == "{}"
        marker = json.loads((tmp_path / "nightly_reset.json").read_text())
        assert marker["reset_at"] == body["reset_at"]
        health = client.get("/api/health").json()
        assert health["nightly_reset"]["last_reset"] == body["reset_at"]
        assert health["nightly_reset"]["cron_secret_configured"] is True
        assert health["nightly_reset"]["schedule"] == "0 3 * * *"


def test_nightly_reset_returns_503_without_cron_secret(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path, PUBLIC_MODE="1")
    with TestClient(app) as client:
        r = client.get("/api/internal/nightly-reset")
        assert r.status_code == 503
        assert "CRON_SECRET" in r.json()["detail"]


def test_metadata_files_are_served_with_expected_content_types(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path)
    with TestClient(app) as client:
        robots = client.get("/robots.txt")
        assert robots.status_code == 200
        assert robots.headers["content-type"].startswith("text/plain")
        assert "Sitemap: https://grounded-review.ssc-i.com/sitemap.xml" in robots.text
        sitemap = client.get("/sitemap.xml")
        assert sitemap.status_code == 200
        assert "xml" in sitemap.headers["content-type"]
        assert "<urlset" in sitemap.text
        favicon = client.get("/favicon.svg")
        assert favicon.status_code == 200
        assert "svg" in favicon.headers["content-type"]
        og = client.get("/og-image.png")
        assert og.status_code == 200
        assert og.headers["content-type"] == "image/png"
        assert len(og.content) > 10000


def test_audit_falls_back_to_committed_seed_in_read_only_deployment(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path, PUBLIC_MODE="1")
    with TestClient(app) as client:
        data = client.get("/api/audit").json()
        assert data["audit_source"] == "seeded_read_only"
        assert data["total_count"] == 54
        assert data["count"] == 54
        assert len(data["entries"]) == 54
        assert all(e["system_generated"] is True for e in data["entries"])
        assert all(e["timestamp"] == "2026-02-14T09:00:00Z" for e in data["entries"])
        assert not any(e["record_id"].startswith("bench_") for e in data["entries"])
        # Reading the fallback does not create a runtime audit file.
        assert not (tmp_path / "audit.jsonl").exists()
        limited = client.get("/api/audit?limit=5").json()
        assert limited["count"] == 5
        assert limited["total_count"] == 54
        # The fallback does not invent any write: public review still returns 403.
        assert client.post("/api/records/record_missing_source/review", json={"field_decisions": {}}).status_code == 403


def test_runtime_audit_entries_take_precedence_over_seed_fallback(tmp_path, monkeypatch):
    _env(monkeypatch, tmp_path, PUBLIC_MODE="1")
    (tmp_path / "audit.jsonl").write_text('{"event_type":"routing","record_id":"record_complete","system_generated":true,"timestamp":"2026-02-14T09:00:00Z","rule_ids_fired":[],"route":"auto_accept","origin":"seeded_system"}\n')
    with TestClient(app) as client:
        data = client.get("/api/audit").json()
        assert data["audit_source"] == "runtime"
        assert data["total_count"] == 1
        assert data["entries"][0]["record_id"] == "record_complete"
