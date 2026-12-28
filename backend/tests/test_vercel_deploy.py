import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_vercel_config_uses_fastapi_preset_public_output_and_spa_rewrites():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["version"] == 2
    # Forces the FastAPI preset for the deployment even if Project Settings say "Other".
    assert config["framework"] == "fastapi"
    assert "outputDirectory" not in config
    assert "npm --prefix frontend ci" in config["buildCommand"]
    assert "npm --prefix frontend run build" in config["buildCommand"]
    assert "cp -r frontend/dist public" in config["buildCommand"]
    sources = {r["source"] for r in config["rewrites"]}
    assert sources == {"/review", "/rules", "/eval", "/audit", "/about"}
    assert all(r["destination"] == "/index.html" for r in config["rewrites"])
    # The old /api file-function rewrite must not compete with the FastAPI preset.
    assert not any("/api/" in r["source"] for r in config["rewrites"])
    header_keys = {h["key"] for h in config["headers"][0]["headers"]}
    assert {
        "Strict-Transport-Security",
        "Content-Security-Policy",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Referrer-Policy",
        "Permissions-Policy",
    }.issubset(header_keys)
    assert config["crons"] == [
        {"path": "/api/internal/nightly-reset", "schedule": "0 3 * * *"}
    ]


def test_vercel_entrypoint_is_configured_at_project_root():
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert "[tool.vercel]" in pyproject
    assert 'entrypoint = "index:app"' in pyproject
    assert not (ROOT / "api" / "index.py").exists()
    ignore = (ROOT / ".vercelignore").read_text().splitlines()
    for entry in [".venv", "frontend/node_modules", ".vercel", ".env"]:
        assert entry in ignore


def test_frontend_has_social_metadata_favicon_noscript_and_preview_image():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    for needle in [
        'rel="canonical"',
        'property="og:title"',
        'property="og:description"',
        'property="og:image"',
        'property="og:image:width" content="1200"',
        'property="og:image:height" content="630"',
        'name="twitter:card" content="summary_large_image"',
        'name="twitter:image"',
        'rel="icon"',
        "<noscript>",
    ]:
        assert needle in html, needle
    public = ROOT / "backend" / "app" / "static"
    assert (public / "favicon.svg").exists()
    assert "Sitemap:" in (public / "robots.txt").read_text(encoding="utf-8")
    assert "<urlset" in (public / "sitemap.xml").read_text(encoding="utf-8")
    png = (public / "og-image.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    assert (width, height) == (1200, 630)


def test_vercel_python_entrypoint_exports_the_fastapi_app():
    spec = importlib.util.spec_from_file_location("vercel_root_index", ROOT / "index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.app.title == "grounded-review"
    paths = {getattr(route, "path", "") for route in module.app.routes}
    assert "/api/health" in paths
    assert "/api/walkthrough" in paths
    assert "/api/rules/{rule_id}/toggle" in paths
