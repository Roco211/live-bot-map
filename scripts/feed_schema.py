#!/usr/bin/env python3
"""Validate a live bot map status.json feed.

Fail closed: any violation returns a list of errors. Callers must not publish
an invalid payload. This module never reads message content.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from typing import Any

SCHEMA_VERSION = 1

STATUS_VALUES = {"active", "recent", "idle"}

DOING_NOW_LABELS = {"空闲", "正在回复", "工作中", "运行例程"}

TICKER_LABELS = {"收到消息", "作出回复", "例程开始", "运行了例程"}

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b")
URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.I)
UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.I,
)
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)

MAX_NAME = 80
MAX_ROLE = 240
MAX_LABEL = 40
MAX_TICKER = 80
MAX_CLUSTER_NAME = 80

REQUIRED_TOP = (
    "schema",
    "generated_at",
    "tz",
    "tz_abbr",
    "counts",
    "clusters",
    "bots",
    "ticker",
    "projects",
)


def _is_iso(value: Any) -> bool:
    if not isinstance(value, str) or not ISO_RE.match(value):
        return False
    text = value.replace("Z", "+00:00")
    try:
        datetime.fromisoformat(text)
        return True
    except ValueError:
        return False


def leak_errors(text: str, where: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(text, str):
        return [f"{where}: not a string"]
    if EMAIL_RE.search(text):
        errors.append(f"{where}: email is not allowed")
    if URL_RE.search(text):
        errors.append(f"{where}: URL is not allowed")
    if UUID_RE.search(text):
        errors.append(f"{where}: full UUID is not allowed")
    return errors


def _nonempty_str(value: Any, where: str, max_len: int) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return [f"{where}: expected a non-empty string"]
    if len(value) > max_len:
        return [f"{where}: exceeds {max_len} characters"]
    return leak_errors(value, where)


def validate_feed(payload: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["feed must be a JSON object"]

    for key in REQUIRED_TOP:
        if key not in payload:
            errors.append(f"missing field: {key}")
    if errors:
        return errors

    if payload.get("schema") != SCHEMA_VERSION:
        errors.append(f"schema must be {SCHEMA_VERSION}")

    if not _is_iso(payload.get("generated_at")):
        errors.append("generated_at must be an ISO-8601 timestamp")

    errors.extend(_nonempty_str(payload.get("tz"), "tz", 64))
    errors.extend(_nonempty_str(payload.get("tz_abbr"), "tz_abbr", 16))

    counts = payload.get("counts")
    if not isinstance(counts, dict):
        errors.append("counts must be an object")
    else:
        for key in ("bots", "active", "today"):
            value = counts.get(key)
            if type(value) is not int or value < 0:
                errors.append(f"counts.{key} must be a non-negative integer")

    clusters = payload.get("clusters")
    if not isinstance(clusters, list):
        errors.append("clusters must be an array")
        return errors

    cluster_ids: set[str] = set()
    for i, cluster in enumerate(clusters):
        prefix = f"clusters[{i}]"
        if not isinstance(cluster, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        cid = cluster.get("id")
        if not isinstance(cid, str) or not ID_RE.match(cid):
            errors.append(f"{prefix}.id: invalid id")
        elif cid in cluster_ids:
            errors.append(f"{prefix}.id: duplicate cluster id {cid}")
        else:
            cluster_ids.add(cid)
        errors.extend(_nonempty_str(cluster.get("name"), f"{prefix}.name", MAX_CLUSTER_NAME))
        color = cluster.get("color")
        if not isinstance(color, str) or not COLOR_RE.match(color):
            errors.append(f"{prefix}.color: must be #RRGGBB")
        hub = cluster.get("hub")
        if hub is not None:
            if not isinstance(hub, dict) or not _is_num(hub.get("x")) or not _is_num(hub.get("y")):
                errors.append(f"{prefix}.hub: must have numeric x and y")

    bots = payload.get("bots")
    if not isinstance(bots, list):
        errors.append("bots must be an array")
        return errors

    bot_ids: set[str] = set()
    for i, bot in enumerate(bots):
        prefix = f"bots[{i}]"
        if not isinstance(bot, dict):
            errors.append(f"{prefix}: must be an object")
            continue
        bid = bot.get("id")
        if not isinstance(bid, str) or not ID_RE.match(bid):
            errors.append(f"{prefix}.id: invalid id")
        elif bid in bot_ids:
            errors.append(f"{prefix}.id: duplicate bot id {bid}")
        else:
            bot_ids.add(bid)
        errors.extend(_nonempty_str(bot.get("name"), f"{prefix}.name", MAX_NAME))
        errors.extend(_nonempty_str(bot.get("role"), f"{prefix}.role", MAX_ROLE))
        cluster = bot.get("cluster")
        if cluster not in cluster_ids:
            errors.append(f"{prefix}.cluster: unknown cluster {cluster!r}")
        if bot.get("status") not in STATUS_VALUES:
            errors.append(f"{prefix}.status: must be one of {sorted(STATUS_VALUES)}")
        if bot.get("doing_now") not in DOING_NOW_LABELS:
            errors.append(f"{prefix}.doing_now: label is not on the allowlist")
        last_active = bot.get("last_active")
        if last_active is not None and not _is_iso(last_active):
            errors.append(f"{prefix}.last_active: must be ISO-8601 or null")
        for key in ("activity_today", "events_24h"):
            value = bot.get(key)
            if type(value) is not int or value < 0:
                errors.append(f"{prefix}.{key} must be a non-negative integer")
        for key in ("x", "y"):
            if not _is_num(bot.get(key)):
                errors.append(f"{prefix}.{key}: must be a number")

    ticker = payload.get("ticker")
    if not isinstance(ticker, list):
        errors.append("ticker must be an array")
    else:
        if len(ticker) > MAX_TICKER:
            errors.append(f"ticker: too many entries (max {MAX_TICKER})")
        for i, item in enumerate(ticker):
            prefix = f"ticker[{i}]"
            if not isinstance(item, dict):
                errors.append(f"{prefix}: must be an object")
                continue
            if not _is_iso(item.get("at")):
                errors.append(f"{prefix}.at: must be ISO-8601")
            errors.extend(_nonempty_str(item.get("bot"), f"{prefix}.bot", MAX_NAME))
            if item.get("bot_id") not in bot_ids:
                errors.append(f"{prefix}.bot_id: unknown bot")
            if item.get("cluster") not in cluster_ids:
                errors.append(f"{prefix}.cluster: unknown cluster")
            if item.get("label") not in TICKER_LABELS:
                errors.append(f"{prefix}.label: label is not on the allowlist")

    projects = payload.get("projects")
    if not isinstance(projects, list):
        errors.append("projects must be an array")
    else:
        for i, project in enumerate(projects):
            prefix = f"projects[{i}]"
            if not isinstance(project, dict):
                errors.append(f"{prefix}: must be an object")
                continue
            errors.extend(_nonempty_str(project.get("slug"), f"{prefix}.slug", 64))
            errors.extend(_nonempty_str(project.get("name"), f"{prefix}.name", MAX_NAME))

    if isinstance(counts, dict) and type(counts.get("bots")) is int:
        if counts["bots"] != len(bots):
            errors.append("counts.bots must equal the number of bots")

    return errors


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def payload_fingerprint(payload: dict) -> str:
    """Hash the public payload ignoring generated_at (clock-only refreshes)."""
    import hashlib

    slim = {
        "schema": payload.get("schema"),
        "tz": payload.get("tz"),
        "tz_abbr": payload.get("tz_abbr"),
        "clusters": payload.get("clusters"),
        "bots": payload.get("bots"),
        "ticker": payload.get("ticker"),
        "projects": payload.get("projects"),
        "counts": payload.get("counts"),
    }
    raw = json.dumps(slim, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def load_and_validate(path: str) -> tuple[dict | None, list[str]]:
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        return None, [f"cannot read feed: {exc}"]
    return payload, validate_feed(payload)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: feed_schema.py <status.json>", file=sys.stderr)
        return 2
    payload, errors = load_and_validate(args[0])
    if errors:
        print(f"INVALID ({len(errors)} issues)", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    assert payload is not None
    n = len(payload.get("bots") or [])
    print(f"OK schema={payload.get('schema')} bots={n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
