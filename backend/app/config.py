"""Paths and environment-backed settings.

No model name is hardcoded. MODEL_NAME is read only by the optional Claude
extractor and is required there.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=False)

SEED_CLOCK = "2026-02-14T09:00:00Z"


def data_dir() -> Path:
    return ROOT / "data"


def agreements_dir() -> Path:
    return data_dir() / "agreements"


def golden_path() -> Path:
    return data_dir() / "golden_set.json"


def corrections_path() -> Path:
    return data_dir() / "reviewer_corrections.json"


def proposals_path() -> Path:
    return data_dir() / "proposals.json"


def runtime_dir() -> Path:
    return data_dir() / "runtime"


def audit_log_path() -> Path:
    return Path(os.getenv("AUDIT_LOG_PATH", str(runtime_dir() / "audit_log.jsonl")))


def reviews_path() -> Path:
    return Path(os.getenv("REVIEWS_PATH", str(runtime_dir() / "reviews.json")))


def corrections_runtime_path() -> Path:
    return Path(
        os.getenv("CORRECTIONS_RUNTIME_PATH", str(runtime_dir() / "corrections_runtime.json"))
    )


def mock_baseline_path() -> Path:
    return ROOT / "extractor_config" / "mock_baseline.json"


def mock_active_path() -> Path:
    return ROOT / "extractor_config" / "mock_active.json"


def rules_registry_path() -> Path:
    return Path(os.getenv("RULES_REGISTRY_PATH", str(ROOT / "rules" / "registry.json")))


def prompts_dir() -> Path:
    return ROOT / "prompts"


def reports_dir() -> Path:
    return ROOT / "reports"


def runs_dir() -> Path:
    return ROOT / "runs"


def frontend_dist() -> Path:
    return ROOT / "frontend" / "dist"


def extractor_name() -> str:
    return os.getenv("EXTRACTOR", "mock").strip().lower() or "mock"


def confidence_threshold() -> float:
    return float(os.getenv("CONFIDENCE_THRESHOLD", "0.80"))


def rule_cluster_threshold() -> int:
    return int(os.getenv("RULE_CLUSTER_THRESHOLD", "3"))


def rule_min_precision() -> float:
    return float(os.getenv("RULE_MIN_PRECISION", "0.98"))


def rule_min_support() -> int:
    return int(os.getenv("RULE_MIN_SUPPORT", "5"))
