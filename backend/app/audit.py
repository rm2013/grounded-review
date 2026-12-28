"""Small file-backed audit log and review state store for the demo."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import audit_log_path, reviews_path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def append_audit_entry(entry: dict[str, Any], path: Path | str | None = None) -> None:
    target = Path(path) if path else audit_log_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def read_audit_log(path: Path | str | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else audit_log_path()
    if not target.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def read_reviews(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path) if path else reviews_path()
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_review(record_id: str, review: dict[str, Any], path: Path | str | None = None) -> None:
    target = Path(path) if path else reviews_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    reviews = read_reviews(target)
    reviews[record_id] = review
    target.write_text(json.dumps(reviews, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
