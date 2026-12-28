"""Paths and environment-backed settings.

No model name is hardcoded. MODEL_NAME is read only by the optional Claude
extractor and is required there.
"""
from __future__ import annotations

import json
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
    """The 40-record walkthrough golden set (28 learning + 12 held-out)."""
    return data_dir() / "golden_set.json"


def benchmark_dir() -> Path:
    return data_dir() / "benchmark"


def benchmark_golden_path() -> Path:
    """The 300-record benchmark golden set (190 learning + 110 held-out)."""
    return benchmark_dir() / "golden_set.json"


def benchmark_checksums_path() -> Path:
    return benchmark_dir() / "SHA256SUMS"


def corrections_path() -> Path:
    """Scripted synthetic-reviewer corrections from the benchmark learning split."""
    return benchmark_dir() / "reviewer_corrections.json"


def proposals_path() -> Path:
    return benchmark_dir() / "proposals.json"


def runtime_dir() -> Path:
    return data_dir() / "runtime"


def audit_log_path() -> Path:
    return Path(os.getenv("AUDIT_LOG_PATH", str(runtime_dir() / "audit_log.jsonl")))


def audit_seed_path() -> Path:
    """Committed, read-only system-generated audit baseline for read-only deployments.

    Runtime audit entries (if any) take precedence. When the runtime log is
    empty or absent - as on Vercel, where data/runtime is not bundled and /tmp
    is ephemeral - the UI displays this seed instead.
    """
    return Path(os.getenv("AUDIT_SEED_PATH", str(data_dir() / "audit_seed.jsonl")))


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


def frontend_public_dir() -> Path:
    """Committed static metadata files (robots, sitemap, favicon, OG image).

    Kept under backend/app/static so they are always present in the Python
    function bundle; Vite also uses this directory as its publicDir.
    """
    return ROOT / "backend" / "app" / "static"


def public_mode() -> bool:
    """Whether visitor actions are read-only.

    Explicit PUBLIC_MODE=1/0 wins. Otherwise Vercel deployments (VERCEL is set
    by the platform) default to public read-only mode, while local/Docker runs
    stay interactive.
    """
    raw = os.getenv("PUBLIC_MODE")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return bool(os.getenv("VERCEL"))


def extractor_name() -> str:
    # Public deployments never expose the optional paid extractor to visitors.
    if public_mode():
        return "mock"
    return os.getenv("EXTRACTOR", "mock").strip().lower() or "mock"


def max_request_body_bytes() -> int:
    return int(os.getenv("MAX_REQUEST_BODY_BYTES", "65536"))


def rate_limit_max_requests() -> int:
    return int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "120"))


def rate_limit_mutation_max_requests() -> int:
    return int(os.getenv("RATE_LIMIT_MUTATION_MAX_REQUESTS", "20"))


def rate_limit_window_seconds() -> int:
    return int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))


def cron_secret() -> str:
    return os.getenv("CRON_SECRET", "")


def nightly_reset_marker_path() -> Path:
    return Path(
        os.getenv("NIGHTLY_RESET_MARKER_PATH", str(runtime_dir() / "nightly_reset.json"))
    )


def nightly_reset_schedule() -> str:
    return "0 3 * * *"


DEFAULT_CONFIDENCE_THRESHOLD = 0.80

R4_THRESHOLD_CRITERIA = ("max_f2", "min_review_rate_recall_090")
DEFAULT_R4_THRESHOLD_CRITERION = "max_f2"


def configured_confidence_threshold() -> float:
    """The baseline/default R4 threshold (0.80 unless explicitly configured)."""
    return float(os.getenv("CONFIDENCE_THRESHOLD", str(DEFAULT_CONFIDENCE_THRESHOLD)))


def r4_threshold_criterion() -> str:
    """Criterion used to select the R4 threshold on the learning split.

    ``max_f2`` (default) maximises routing F2. ``min_review_rate_recall_090``
    minimises the review rate subject to learning-split routing recall >= 0.90.
    """
    value = (os.getenv("R4_THRESHOLD_CRITERION") or DEFAULT_R4_THRESHOLD_CRITERION).strip()
    if value not in R4_THRESHOLD_CRITERIA:
        raise ValueError(
            f"Unknown R4_THRESHOLD_CRITERION={value!r}; expected one of {R4_THRESHOLD_CRITERIA}"
        )
    return value


def selected_r4_threshold() -> float:
    """Active R4 threshold: explicit env override, else registry selection, else 0.80."""
    raw = os.getenv("CONFIDENCE_THRESHOLD")
    if raw is not None and str(raw).strip() != "":
        return float(raw)
    path = rules_registry_path()
    if path.exists():
        try:
            registry = json.loads(path.read_text(encoding="utf-8"))
            value = registry.get("selected_r4_threshold")
            if value is not None:
                return float(value)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
    return DEFAULT_CONFIDENCE_THRESHOLD


def confidence_threshold() -> float:
    """Threshold used by the live pipeline; selected on the learning split."""
    return selected_r4_threshold()


def rule_cluster_threshold() -> int:
    return int(os.getenv("RULE_CLUSTER_THRESHOLD", "3"))


def rule_min_precision() -> float:
    return float(os.getenv("RULE_MIN_PRECISION", "0.98"))


def rule_min_support() -> int:
    return int(os.getenv("RULE_MIN_SUPPORT", "10"))


def r6_min_heldout_flags() -> int:
    return int(os.getenv("R6_MIN_HELDOUT_FLAGS", "10"))


def r6_min_routing_precision() -> float:
    return float(os.getenv("R6_MIN_ROUTING_PRECISION", "0.50"))


def r6_fp_budget() -> int:
    return int(os.getenv("R6_FP_BUDGET", "8"))


def bootstrap_samples() -> int:
    return int(os.getenv("BOOTSTRAP_SAMPLES", "1000"))


def bootstrap_seed() -> int:
    return int(os.getenv("BOOTSTRAP_SEED", "20260214"))
