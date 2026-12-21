"""Durable control records and bounded, sequenced event streams."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from autoscript_core.agent.model import require


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, folder, *, create=False):
        self.root = Path(folder).resolve()
        self.path = self.root / "cluster.sqlite3"
        require(create or self.path.is_file(), "缺少状态库，禁止自动重建归属记录")
        if create:
            require(not self.path.exists(), "状态库已存在")
            with closing(sqlite3.connect(self.path)) as db:
                db.executescript("""
                CREATE TABLE state(id INTEGER PRIMARY KEY, doc TEXT NOT NULL);
                INSERT INTO state VALUES(1,'{}');
                CREATE TABLE events(node TEXT, seq INTEGER, body TEXT NOT NULL, PRIMARY KEY(node,seq));
                CREATE TABLE receipts(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT doc FROM state WHERE id=1").fetchone()[0]
            state = json.loads(old)
            yield state, db
            new = encode(state)
            if new != old:
                db.execute("UPDATE state SET doc=? WHERE id=1", (new,))

    def read(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            return json.loads(db.execute("SELECT doc FROM state WHERE id=1").fetchone()[0])

    @staticmethod
    def events(db, node, after, limit=100):
        rows = db.execute(
            "SELECT body FROM events WHERE node=? AND seq>? ORDER BY seq LIMIT ?", (node, after, limit)
        )
        return [json.loads(row[0]) for row in rows]

    @staticmethod
    def append(db, node, event):
        db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?)", (node, event["seq"], encode(event)))
        db.execute("DELETE FROM events WHERE node=? AND seq<=?", (node, event["seq"] - 2000))
