"""Resolve Claude Desktop's account-local sidebar links to hook session IDs."""
import json
import os
from pathlib import Path
import sys
import time


def _stores():
    if sys.platform == "darwin":
        yield Path.home() / "Library/Application Support/Claude/claude-code-sessions"
    elif os.name == "nt":
        if os.getenv("APPDATA"):
            yield Path(os.environ["APPDATA"]) / "Claude/claude-code-sessions"
        if os.getenv("LOCALAPPDATA"):
            local = Path(os.environ["LOCALAPPDATA"])
            yield from local.glob("Claude-Data/claude_*/claude-code-sessions")
            yield from local.glob("Packages/*Claude_*/LocalCache/Roaming/Claude/claude-code-sessions")


def _read_row(path):
    with path.open(encoding="utf-8") as stream:
        row = json.load(stream)
    if not isinstance(row, dict):
        return None, None
    spawn = row.get("spawnedFrom")
    parent = spawn.get("sessionId") if isinstance(spawn, dict) else None
    return row.get("cliSessionId"), None if row.get("lineageDetached") else parent or row.get("forkedFromSessionId")


class DesktopLinks:
    def __init__(self):
        self.rows = {}
        self.parents = {}
        self.refresh_at = 0

    def read(self):
        now = time.monotonic()
        if now < self.refresh_at:
            return self.parents
        rows = {}
        for store in _stores():
            for path in store.glob("*/*/local_*.json"):
                try:
                    stamp = path.stat().st_mtime_ns
                    cached = self.rows.get(path)
                    rows[path] = cached if cached and cached[0] == stamp else (stamp, *_read_row(path))
                except (OSError, ValueError):
                    continue
        self.rows = rows
        ids = {(path.parent, path.stem): sid for path, (_, sid, _) in rows.items()}
        links = {}
        for path, (_, sid, parent) in rows.items():
            if isinstance(sid, str) and isinstance(parent, str):
                target = ids.get((path.parent, parent))
                if isinstance(target, str) and target and target != sid:
                    links.setdefault(sid, set()).add(target)
        self.parents = {sid: next(iter(targets)) for sid, targets in links.items() if len(targets) == 1}
        self.refresh_at = now + 3
        return self.parents


desktop_links = DesktopLinks()
