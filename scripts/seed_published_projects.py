#!/usr/bin/env python3
"""List or (only with --apply) seed the published-projects allowlist.

By default this script never enables a project. The published map starts with
an empty allowlist. --apply writes published_projects.json only from slugs
passed on the command line; it will not invent or enable projects on its own.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWLIST = ROOT / "published_projects.json"
CATALOG = ROOT / "projects.json"


def load_catalog() -> list[dict]:
    if not CATALOG.is_file():
        return []
    try:
        data = json.loads(CATALOG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("projects", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if isinstance(item, dict) and item.get("slug"):
            out.append({"slug": str(item["slug"]), "name": str(item.get("name") or item["slug"])})
        elif isinstance(item, str) and item.strip():
            out.append({"slug": item.strip(), "name": item.strip()})
    return out


def load_allowlist() -> list[dict]:
    if not ALLOWLIST.is_file():
        return []
    try:
        data = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("projects", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    return [i for i in items if isinstance(i, dict) and i.get("slug")]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        nargs="*",
        metavar="SLUG",
        default=None,
        help="Replace the allowlist with these slugs (must already exist in projects.json).",
    )
    args = parser.parse_args()
    catalog = load_catalog()
    allow = load_allowlist()
    print(f"catalog={len(catalog)} allowlist={len(allow)}", file=sys.stderr)
    for item in catalog:
        enabled = any(a.get("slug") == item["slug"] for a in allow)
        flag = "on" if enabled else "off"
        print(f"  {flag}  {item['slug']}: {item.get('name') or item['slug']}")
    if args.apply is None:
        return 0
    wanted = list(args.apply)
    catalog_by_slug = {c["slug"]: c for c in catalog}
    missing = [s for s in wanted if s not in catalog_by_slug]
    if missing:
        print(f"unknown slugs (not in projects.json): {missing}", file=sys.stderr)
        return 1
    payload = {"projects": [catalog_by_slug[s] for s in wanted]}
    ALLOWLIST.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {ALLOWLIST} with {len(wanted)} project(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
