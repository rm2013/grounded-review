import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_vercel_config_builds_frontend_bundles_backend_and_rewrites_api():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["version"] == 2
    assert config["outputDirectory"] == "frontend/dist"
    assert "npm --prefix frontend ci" in config["buildCommand"]
    assert "npm --prefix frontend run build" in config["buildCommand"]
    include = config["functions"]["api/index.py"]["includeFiles"]
    for directory in [
        "backend",
        "data",
        "extractor_config",
        "rules",
        "prompts",
        "scripts",
        "reports",
    ]:
        assert directory in include
    rewrites = config["rewrites"]
    assert {"source": "/api/(.*)", "destination": "/api/index.py"} in rewrites
    assert {"source": "/(.*)", "destination": "/"} in rewrites


def test_vercel_python_entrypoint_exports_the_fastapi_app():
    spec = importlib.util.spec_from_file_location("vercel_api_index", ROOT / "api" / "index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.app.title == "missing-source-demo"
    paths = {getattr(route, "path", "") for route in module.app.routes}
    assert "/api/health" in paths
    assert "/api/walkthrough" in paths
    assert "/api/rules/{rule_id}/toggle" in paths
