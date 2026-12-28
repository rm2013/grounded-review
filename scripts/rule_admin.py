#!/usr/bin/env python3
"""Rollback / enable / disable promoted deterministic rules."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.banner import BANNER  # noqa: E402
from app.config import rules_registry_path  # noqa: E402
from app.rules_engine import load_registry, set_rule_enabled  # noqa: E402


def main() -> int:
    print(BANNER)
    parser = argparse.ArgumentParser(description="Manage promoted rules in rules/registry.json")
    parser.add_argument("action", choices=["rollback", "disable", "enable"])
    parser.add_argument("--rule", required=True, help="Rule ID, for example DR-001")
    args = parser.parse_args()

    registry = load_registry()
    rule = next((r for r in registry.get("rules", []) if r.get("id") == args.rule), None)
    if rule is None:
        print(f"Rule {args.rule} is not in the live registry ({rules_registry_path()}).")
        print("Apply the latest learn report first with: make learn RESET=1")
        return 1
    if rule.get("status") != "promoted":
        print(f"Rule {args.rule} was rejected and cannot be enabled or rolled back.")
        return 1

    desired = args.action == "enable"
    updated = set_rule_enabled(
        args.rule,
        desired,
        actor=f"make rule-rollback" if args.action == "rollback" else "rule_admin",
        reason="rollback via CLI" if args.action == "rollback" else f"{args.action} via CLI",
    )
    state = "enabled" if desired else "disabled"
    changed = bool(rule.get("enabled")) != desired
    print(
        f"Rule {args.rule} is now {state} "
        f"({'updated' if changed else 'already in that state'}); registry_version={updated.get('registry_version')}."
    )
    print(f"Registry: {rules_registry_path()}")
    print(f"Rollback command: make rule-rollback RULE={args.rule}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
