#!/usr/bin/env python3
"""Generate a sanitized live bot map feed from local agent profiles and the chat index.

Privacy: show only names, roles, times, and generic activity labels.
Never read message bodies, prompts, full URLs, command arguments, emails, or
secrets into the published feed. The chat-index query selects only agent_id,
role, timestamp_ms, and in_main_chat.

The scan of /home/box/agent-data is read-only. Writes go only to the output
path, atomically, and only after the schema gate passes (fail closed).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from feed_schema import (  # noqa: E402
    DOING_NOW_LABELS,
    EMAIL_RE,
    URL_RE,
    UUID_RE,
    SCHEMA_VERSION,
    payload_fingerprint,
    validate_feed,
)

DEFAULT_AGENTS_DIR = Path("/home/box/agent-data/agents")
DEFAULT_INDEX_DB = Path("/home/box/agent-data/search-index.db")
DEFAULT_TZ = "Asia/Shanghai"
DEFAULT_TZ_ABBR = "CST"

PULSE_SEC = 10 * 60
GLOW_SEC = 24 * 60 * 60
TICKER_LIMIT = 40
FALLBACK_ROLE = "机器人"
OTHER_CLUSTER_ID = "other"

EMAIL_STRIP = EMAIL_RE
URL_STRIP = URL_RE
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
WS_RE = re.compile(r"\s+")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
DOMAIN_RE = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", re.I)


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def env_path(name: str) -> Path | None:
    raw = (os.environ.get(name) or "").strip()
    if raw:
        return Path(raw).expanduser()
    return None


def env_flag_set(name: str) -> bool:
    return name in os.environ and bool((os.environ.get(name) or "").strip())


def load_json(path: Path) -> object:
    with path.open(encoding="utf-8") as handle:
        return json.loads(handle.read())


def sanitise_public_text(text: str) -> str:
    text = text or ""
    text = MD_LINK_RE.sub(r"\1", text)
    text = URL_STRIP.sub("", text)
    text = EMAIL_STRIP.sub("", text)
    text = UUID_RE.sub("", text)
    text = IP_RE.sub("", text)
    text = DOMAIN_RE.sub("", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = WS_RE.sub(" ", text)
    text = re.sub(r"\s+([,.;:!?。！？])", r"\1", text)
    return text.strip(" ,;:-·")


def first_sentence(text: str) -> str:
    text = sanitise_public_text(WS_RE.sub(" ", text or "").strip())
    if not text:
        return ""
    match = re.search(r"(.+?[。！？.!?])(\s|$)", text)
    sentence = match.group(1).strip() if match else text
    return WS_RE.sub(" ", sentence).strip()


def public_bot_id(agent_uuid: str) -> str:
    prefix = (agent_uuid or "").split("-", 1)[0].lower()
    return prefix or "bot"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def iso_in_tz(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).isoformat(timespec="seconds")


def load_allowlist(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("projects") or data.get("slugs") or []
    else:
        items = []
    allowed: list[dict] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            slug = sanitise_public_text(item.strip())
            if slug:
                allowed.append({"slug": slug, "name": slug})
        elif isinstance(item, dict):
            slug = sanitise_public_text(str(item.get("slug") or "").strip())
            name = sanitise_public_text(str(item.get("name") or slug).strip())
            if slug and name:
                allowed.append({"slug": slug, "name": name})
    return allowed


def load_clusters(path: Path) -> list[dict]:
    data = load_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("clusters"), list):
        raise SystemExit("clusters.json must contain a 'clusters' array")
    clusters = []
    for raw in data["clusters"]:
        if not isinstance(raw, dict):
            continue
        cid = str(raw.get("id") or "").strip()
        name = sanitise_public_text(str(raw.get("name") or cid))
        color = str(raw.get("color") or "#8b93a7").strip()
        hub = raw.get("hub") if isinstance(raw.get("hub"), dict) else {}
        try:
            hx = float(hub.get("x", 640))
            hy = float(hub.get("y", 720))
        except (TypeError, ValueError):
            hx, hy = 640.0, 720.0
        slots = []
        for slot in raw.get("bots") or []:
            if not isinstance(slot, dict):
                continue
            match = str(slot.get("match") or slot.get("id") or "").strip().lower()
            if not match:
                continue
            item = {"match": match}
            if slot.get("x") is not None and slot.get("y") is not None:
                try:
                    item["x"] = float(slot["x"])
                    item["y"] = float(slot["y"])
                except (TypeError, ValueError):
                    pass
            if slot.get("role"):
                item["role"] = sanitise_public_text(str(slot["role"]))
            slots.append(item)
        clusters.append(
            {
                "id": cid,
                "name": name or cid,
                "color": color,
                "hub": {"x": hx, "y": hy},
                "bots": slots,
            }
        )
    if not any(c["id"] == OTHER_CLUSTER_ID for c in clusters):
        clusters.append(
            {
                "id": OTHER_CLUSTER_ID,
                "name": "其他",
                "color": "#8b93a7",
                "hub": {"x": 640.0, "y": 720.0},
                "bots": [],
            }
        )
    return clusters


def match_cluster(agent_id: str, clusters: list[dict]) -> tuple[dict, dict | None]:
    prefix = public_bot_id(agent_id)
    for cluster in clusters:
        for slot in cluster["bots"]:
            if prefix == slot["match"] or agent_id.lower().startswith(slot["match"]):
                return cluster, slot
    other = next(c for c in clusters if c["id"] == OTHER_CLUSTER_ID)
    return other, None


def load_profiles(agents_dir: Path) -> list[dict]:
    profiles: list[dict] = []
    skipped = 0
    if not agents_dir.is_dir():
        raise SystemExit(f"agents directory not found: {agents_dir}")
    for entry in sorted(agents_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        profile_path = entry / "profile.json"
        if not profile_path.is_file():
            skipped += 1
            continue
        try:
            data = load_json(profile_path)
        except (OSError, json.JSONDecodeError) as exc:
            eprint(f"skip unreadable profile {entry.name}: {exc}")
            skipped += 1
            continue
        if not isinstance(data, dict):
            skipped += 1
            continue
        name = sanitise_public_text(str(data.get("name") or "").strip())
        if not name:
            eprint(f"skip nameless profile {entry.name}")
            skipped += 1
            continue
        role = first_sentence(str(data.get("description") or data.get("title") or ""))
        profiles.append(
            {
                "agent_id": entry.name,
                "id": public_bot_id(entry.name),
                "name": name,
                "role": role,
            }
        )
    return profiles, skipped


def snapshot_index(src: Path, dest: Path) -> None:
    src_uri = f"file:{src}?mode=ro"
    source = sqlite3.connect(src_uri, uri=True)
    try:
        dest_con = sqlite3.connect(dest)
        try:
            source.backup(dest_con)
            dest_con.commit()
        finally:
            dest_con.close()
    finally:
        source.close()


def load_activity(index_db: Path | None, agent_ids: list[str]) -> dict[str, dict]:
    empty = {
        aid: {"last_ms": None, "last_role": None, "events_24h": 0, "activity_today": 0, "recent": []}
        for aid in agent_ids
    }
    if index_db is None:
        return empty
    if not agent_ids:
        return empty

    with tempfile.TemporaryDirectory(prefix="bot-map-index-") as tmp:
        snap = Path(tmp) / "search-index.snapshot.db"
        try:
            snapshot_index(index_db, snap)
        except sqlite3.Error as exc:
            raise SystemExit(f"failed to snapshot chat index (fail closed): {exc}") from exc

        con = sqlite3.connect(f"file:{snap}?mode=ro", uri=True)
        try:
            # Only timestamps and sender type — never body or entry text.
            placeholders = ",".join("?" * len(agent_ids))
            rows = con.execute(
                f"""
                SELECT agent_id, role, timestamp_ms, in_main_chat
                FROM messages
                WHERE agent_id IN ({placeholders})
                ORDER BY timestamp_ms DESC
                """,
                agent_ids,
            ).fetchall()
        except sqlite3.Error as exc:
            raise SystemExit(f"chat index query failed (fail closed): {exc}") from exc
        finally:
            con.close()

    activity = empty
    for agent_id, role, ts, main in rows:
        if agent_id not in activity:
            continue
        if role not in ("user", "assistant"):
            continue
        if not isinstance(ts, int):
            continue
        main_flag = 1 if main == 1 else 0
        bucket = activity[agent_id]
        if bucket["last_ms"] is None:
            bucket["last_ms"] = ts
            bucket["last_role"] = role
        bucket["recent"].append({"ts": ts, "role": role, "main": main_flag})
    return activity


def doing_now(act: dict, now_ms: int) -> str:
    last = act.get("last_ms")
    if last is None or (now_ms - last) > PULSE_SEC * 1000:
        return "空闲"
    recent = [e for e in act["recent"] if (now_ms - e["ts"]) <= PULSE_SEC * 1000]
    recent_non_main = [e for e in recent if e["main"] == 0]
    if recent_non_main and len(recent_non_main) >= max(1, len(recent) // 2):
        label = "运行例程"
    elif act.get("last_role") == "user":
        label = "正在回复"
    else:
        label = "工作中"
    return label if label in DOING_NOW_LABELS else "空闲"


def ticker_label(role: str, main: int) -> str:
    if main == 0:
        return "运行了例程" if role == "assistant" else "例程开始"
    return "作出回复" if role == "assistant" else "收到消息"


def bot_status(last_ms: int | None, now_ms: int) -> str:
    if last_ms is None:
        return "idle"
    age = now_ms - last_ms
    if age <= PULSE_SEC * 1000:
        return "active"
    if age <= GLOW_SEC * 1000:
        return "recent"
    return "idle"


def stable_other_position(index: int, hub: dict, prefix: str) -> tuple[float, float]:
    hx, hy = float(hub.get("x", 640)), float(hub.get("y", 720))
    seed = sum(ord(ch) for ch in prefix) + index * 17
    angle = (seed % 360) * 3.141592653589793 / 180.0
    radius = 80 + (index % 3) * 28
    import math

    return hx + math.cos(angle) * radius, hy + math.sin(angle) * radius


def build_feed(
    *,
    agents_dir: Path,
    index_db: Path | None,
    clusters_path: Path,
    allowlist_path: Path,
    tz_name: str,
    tz_abbr: str,
) -> tuple[dict, dict]:
    tz = ZoneInfo(tz_name)
    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    midnight = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    midnight_ms = int(midnight.timestamp() * 1000)
    cutoff_24h = now_ms - GLOW_SEC * 1000

    clusters_cfg = load_clusters(clusters_path)
    profiles, skipped_profiles = load_profiles(agents_dir)
    activity = load_activity(index_db, [p["agent_id"] for p in profiles])

    # Deduplicate public ids if two agents somehow share a prefix.
    used_ids: dict[str, int] = {}
    bots_out: list[dict] = []
    used_cluster_ids: set[str] = set()
    unplaced: dict[str, list[dict]] = defaultdict(list)
    ticker_src: list[dict] = []

    for profile in profiles:
        cluster, slot = match_cluster(profile["agent_id"], clusters_cfg)
        act = activity[profile["agent_id"]]
        role = ""
        if slot and slot.get("role"):
            role = slot["role"]
        if not role:
            role = profile["role"] or FALLBACK_ROLE
        role = sanitise_public_text(role) or FALLBACK_ROLE

        public_id = profile["id"]
        if public_id in used_ids:
            used_ids[public_id] += 1
            public_id = f"{public_id}-{used_ids[public_id]}"
        else:
            used_ids[public_id] = 1

        events_24h = sum(1 for e in act["recent"] if e["ts"] >= cutoff_24h)
        activity_today = sum(1 for e in act["recent"] if e["ts"] >= midnight_ms)
        last_ms = act["last_ms"]

        bot = {
            "id": public_id,
            "name": profile["name"],
            "role": role,
            "cluster": cluster["id"],
            "status": bot_status(last_ms, now_ms),
            "doing_now": doing_now(act, now_ms),
            "last_active": iso_in_tz(datetime.fromtimestamp(last_ms / 1000, tz=timezone.utc), tz)
            if last_ms
            else None,
            "activity_today": activity_today,
            "events_24h": events_24h,
        }
        if slot and "x" in slot and "y" in slot:
            bot["x"] = slot["x"]
            bot["y"] = slot["y"]
        else:
            unplaced[cluster["id"]].append(bot)

        bots_out.append(bot)
        used_cluster_ids.add(cluster["id"])

        for ev in act["recent"]:
            ticker_src.append(
                {
                    "at": iso_in_tz(datetime.fromtimestamp(ev["ts"] / 1000, tz=timezone.utc), tz),
                    "bot": profile["name"],
                    "bot_id": public_id,
                    "cluster": cluster["id"],
                    "label": ticker_label(ev["role"], ev["main"]),
                    "_ts": ev["ts"],
                }
            )

    for cid, group in unplaced.items():
        cluster = next(c for c in clusters_cfg if c["id"] == cid)
        for i, bot in enumerate(group):
            x, y = stable_other_position(i, cluster["hub"], bot["id"])
            bot["x"] = round(x, 1)
            bot["y"] = round(y, 1)

    clusters_out = []
    for cluster in clusters_cfg:
        if cluster["id"] == OTHER_CLUSTER_ID and cluster["id"] not in used_cluster_ids:
            continue
        if cluster["id"] not in used_cluster_ids and cluster["id"] != OTHER_CLUSTER_ID:
            # Keep declared clusters so the map legend stays stable even if a
            # mapped bot is temporarily missing, but only include those in use
            # plus catch-all when it has members. Unused empty named clusters
            # stay out of the feed.
            continue
        clusters_out.append(
            {
                "id": cluster["id"],
                "name": cluster["name"],
                "color": cluster["color"],
                "hub": {
                    "x": cluster["hub"]["x"],
                    "y": cluster["hub"]["y"],
                },
            }
        )

    ticker_src.sort(key=lambda e: e["_ts"], reverse=True)
    ticker = []
    for item in ticker_src[:TICKER_LIMIT]:
        ticker.append({k: item[k] for k in ("at", "bot", "bot_id", "cluster", "label")})

    projects = load_allowlist(allowlist_path)

    active = sum(1 for b in bots_out if b["status"] == "active")
    today_events = sum(b["activity_today"] for b in bots_out)

    payload = {
        "schema": SCHEMA_VERSION,
        "generated_at": iso_in_tz(now, tz),
        "tz": tz_name,
        "tz_abbr": tz_abbr,
        "counts": {
            "bots": len(bots_out),
            "active": active,
            "today": today_events,
        },
        "clusters": clusters_out,
        "bots": bots_out,
        "ticker": ticker,
        "projects": projects,
    }
    stats = {
        "bots": len(bots_out),
        "skipped_profiles": skipped_profiles,
        "active": active,
        "today": today_events,
        "ticker": len(ticker),
        "clusters": len(clusters_out),
        "index": "yes" if index_db is not None else "no",
        "fingerprint": payload_fingerprint(payload),
    }
    return payload, stats


def resolve_index_db() -> Path | None:
    if env_flag_set("BOT_MAP_INDEX_DB"):
        path = env_path("BOT_MAP_INDEX_DB")
        assert path is not None
        if not path.is_file():
            raise SystemExit(f"BOT_MAP_INDEX_DB is set but missing (fail closed): {path}")
        if not os.access(path, os.R_OK):
            raise SystemExit(f"BOT_MAP_INDEX_DB is not readable (fail closed): {path}")
        return path
    default = DEFAULT_INDEX_DB
    if default.is_file() and os.access(default, os.R_OK):
        return default
    eprint(f"chat index not present at {default}; generating with empty activity")
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a sanitized live bot map feed.")
    parser.add_argument(
        "--out",
        default=str(ROOT / "state" / "status.json"),
        help="Output path for status.json",
    )
    parser.add_argument("--agents-dir", default=None)
    parser.add_argument("--index-db", default=None)
    parser.add_argument("--clusters", default=str(ROOT / "clusters.json"))
    parser.add_argument(
        "--published-projects",
        default=str(ROOT / "published_projects.json"),
    )
    parser.add_argument("--tz", default=None)
    parser.add_argument("--tz-abbr", default=None)
    args = parser.parse_args(argv)

    agents_dir = Path(args.agents_dir) if args.agents_dir else (
        env_path("BOT_MAP_AGENTS_DIR") or DEFAULT_AGENTS_DIR
    )
    if args.index_db:
        os.environ["BOT_MAP_INDEX_DB"] = args.index_db
    index_db = resolve_index_db()

    tz_name = args.tz or os.environ.get("BOT_MAP_TZ") or DEFAULT_TZ
    tz_abbr = args.tz_abbr or os.environ.get("BOT_MAP_TZ_ABBR") or DEFAULT_TZ_ABBR

    payload, stats = build_feed(
        agents_dir=agents_dir,
        index_db=index_db,
        clusters_path=Path(args.clusters),
        allowlist_path=Path(args.published_projects),
        tz_name=tz_name,
        tz_abbr=tz_abbr,
    )

    errors = validate_feed(payload)
    if errors:
        eprint(f"schema gate failed ({len(errors)} issues); not writing output")
        for err in errors:
            eprint(f"  - {err}")
        return 1

    out = Path(args.out)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write(out, text)
    eprint(
        "generated {out} bots={bots} skipped_profiles={skipped_profiles} "
        "active={active} today={today} ticker={ticker} clusters={clusters} "
        "index={index}".format(out=out, **stats)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
