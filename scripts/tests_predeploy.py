#!/usr/bin/env python3
"""Fixture tests invoked by predeploy_check.sh."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from feed_schema import validate_feed  # noqa: E402
from generate import build_feed, sanitise_public_text, first_sentence  # noqa: E402


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise SystemExit(f"TEST FAIL: {msg}")


def make_index(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute(
        """
        CREATE TABLE messages (
          id INTEGER PRIMARY KEY,
          agent_id TEXT NOT NULL,
          entry_id TEXT NOT NULL,
          role TEXT NOT NULL,
          timestamp_ms INTEGER NOT NULL,
          body TEXT NOT NULL,
          seq INTEGER,
          in_main_chat INTEGER NOT NULL
        )
        """
    )
    # Body is present in the fixture DB but must never appear in the feed.
    secret = "SECRET_SHOULD_NOT_LEAK contact me@leak.test https://evil.example/p"
    now_ms = int(__import__("time").time() * 1000)
    rows = [
        ("aaa11111-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "e1", "user", now_ms - 30_000, secret, 1, 1),
        ("aaa11111-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "e2", "assistant", now_ms - 10_000, secret, 2, 1),
        ("bbb22222-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "e3", "user", now_ms - 3_600_000, secret, 1, 1),
    ]
    con.executemany(
        "INSERT INTO messages(agent_id, entry_id, role, timestamp_ms, body, seq, in_main_chat) VALUES (?,?,?,?,?,?,?)",
        rows,
    )
    con.commit()
    con.close()


def main() -> int:
    fixtures = ROOT / "tests" / "fixtures"
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    index = work / "search-index.db"
    make_index(index)

    # Sanitizer strips emails and URLs.
    cleaned = sanitise_public_text("你好 leaky@example.com 见 https://secret.example/path 结束")
    assert_true("@" not in cleaned and "http" not in cleaned, "sanitizer leaves URLs/emails")
    assert_true("你好" in cleaned and "结束" in cleaned, "sanitizer dropped surrounding words")
    role = first_sentence(
        "负责拆解开发任务。联系方式 leaky@example.com 和 https://secret.example/path。"
    )
    assert_true("@" not in role and "http" not in role, "first_sentence leaked contact info")
    assert_true("负责拆解开发任务" in role, "first_sentence missed the role")

    os.environ.pop("BOT_MAP_INDEX_DB", None)
    payload, stats = build_feed(
        agents_dir=fixtures / "agents",
        index_db=index,
        clusters_path=fixtures / "clusters.json",
        allowlist_path=fixtures / "published_projects.json",
        tz_name="Asia/Shanghai",
        tz_abbr="CST",
    )
    errors = validate_feed(payload)
    assert_true(not errors, f"generated fixture feed failed schema: {errors}")
    assert_true(stats["bots"] == 2, f"expected 2 bots, got {stats['bots']}")
    assert_true(payload["projects"] == [], "projects allowlist should be empty")

    dump = json.dumps(payload, ensure_ascii=False)
    for forbidden in (
        "SECRET_SHOULD_NOT_LEAK",
        "me@leak.test",
        "evil.example",
        "leaky@example.com",
        "secret.example",
        "aaa11111-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    ):
        assert_true(forbidden not in dump, f"feed leaked {forbidden!r}")

    ids = {b["id"] for b in payload["bots"]}
    assert_true(ids == {"aaa11111", "bbb22222"}, f"unexpected ids {ids}")
    by_id = {b["id"]: b for b in payload["bots"]}
    assert_true(by_id["aaa11111"]["cluster"] == "engineering", "mapped bot cluster")
    assert_true(by_id["bbb22222"]["cluster"] == "other", "unmapped bot should go to 其他")
    assert_true(by_id["aaa11111"]["status"] in {"active", "recent", "idle"}, "status allowlist")
    assert_true(by_id["aaa11111"]["events_24h"] >= 1, "events_24h should count index rows")
    for item in payload["ticker"]:
        assert_true("SECRET" not in item["label"], "ticker leaked content")
        assert_true(item["label"] in {"收到消息", "作出回复", "例程开始", "运行了例程"}, "ticker allowlist")

    print("fixture tests passed", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
