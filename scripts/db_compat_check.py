# -*- coding: utf-8 -*-
"""Preflight database URLs for SQLite / GaussDB / Dameng targets.

Usage:
    .venv/bin/python scripts/db_compat_check.py
    .venv/bin/python scripts/db_compat_check.py --url "gauss://u:p@host:8000/app"
    WORKBENCH_TEST_DM_DATABASE_URL="dm://..." \
      .venv/bin/python scripts/db_compat_check.py --strict

Exit code is 0 unless ``--strict`` is set and a target is not ready.
"""
import argparse
import json
import os
import sys

from agentscope_workbench.db.dialects import database_profile, preflight_error_hint

_ENV_KEYS = (
    "WORKBENCH_DATABASE_URL",
    "AGENTSCOPE_DATABASE_URL",
    "WORKBENCH_TEST_GAUSS_DATABASE_URL",
    "WORKBENCH_TEST_DM_DATABASE_URL",
    "WORKBENCH_TEST_EXTERNAL_DATABASE_URL",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", action="append", default=[])
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    targets: list[tuple[str, str]] = [(f"url[{i}]", u) for i, u in enumerate(args.url)]
    for key in _ENV_KEYS:
        value = os.getenv(key, "").strip()
        if value:
            targets.append((key, value))
    if not targets:
        print("no database URL configured (set WORKBENCH_DATABASE_URL or --url)")
        return 0

    results = []
    for name, url in targets:
        profile = database_profile(url)
        profile["source"] = name
        profile["hint"] = preflight_error_hint(profile)
        results.append(profile)
        print(json.dumps(profile, ensure_ascii=False))

    if args.strict and any(item["status"] != "ok" for item in results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
