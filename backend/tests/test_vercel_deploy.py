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
    assert sources == {"/review", "/rules", "/eval", "/audit"}
    assert all(r["destination"] == "/index.html" for r in config["rewrites"])
    # The old /api file-function rewrite must not compete with the FastAPI preset.
    assert not any("/api/" in r["source"] for r in config["rewrites"])


def test_vercel_entrypoint_is_configured_at_project_root():
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert "[tool.vercel]" in pyproject
    assert 'entrypoint = "index:app"' in pyproject
    assert not (ROOT / "api" / "index.py").exists()
    ignore = (ROOT / ".vercelignore").read_text().splitlines()
    for entry in [".venv", "frontend/node_modules", "data/runtime", "runs"]:
        assert entry in ignore


def test_vercel_python_entrypoint_exports_the_fastapi_app():
    spec = importlib.util.spec_from_file_location("vercel_root_index", ROOT / "index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.app.title == "missing-source-demo"
    paths = {getattr(route, "path", "") for route in module.app.routes}
    assert "/api/health" in paths
    assert "/api/walkthrough" in paths
    assert "/api/rules/{rule_id}/toggle" in paths
