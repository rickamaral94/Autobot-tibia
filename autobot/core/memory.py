"""Local SQLite history, isolated by client/profile/mode. No executable learning."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path


def profile_scope(bundle, mode: str) -> str:
    data = {"mode": mode, "profile": bundle.profile.model_dump(), "server": bundle.server.model_dump(),
            "routes": {name: route.model_dump(mode="json") for name, route in sorted(bundle.routes.items())}}
    # Controles de execução/retenção não alteram os fatos; conteúdo das rotas altera o contexto.
    for field in ("adaptive_attacks", "message_history_limit", "log_retention_events", "log_rotate_bytes",
                  "log_backups", "feedback_interval_s", "feedback_history_limit", "recent_consumption_window_s",
                  "emergency_cooldown_s", "emergency_window_s", "max_emergencies_per_window"):
        data["profile"]["autonomy"].pop(field, None)
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:24]


class SessionMemory:
    def __init__(self, path=None, scope="ephemeral", limit=100):
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = Path(path) if path is not None else None
        self.db = sqlite3.connect(str(path) if path is not None else ":memory:", check_same_thread=False)
        self.lock = threading.RLock()
        self.scope, self.limit, self.session = scope, limit, uuid.uuid4().hex
        self._revisions = {}
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, scope TEXT, started REAL, ended REAL, summary TEXT);
                CREATE TABLE IF NOT EXISTS learning (
                    scope TEXT, category TEXT, name TEXT, amount REAL, seconds REAL, samples INTEGER,
                    PRIMARY KEY(scope, category, name));
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY, session TEXT, scope TEXT, created REAL, payload TEXT);
                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY, session TEXT, scope TEXT, created REAL, payload TEXT);
                CREATE INDEX IF NOT EXISTS reviews_scope_id ON reviews(scope, id);
            """)
            self.db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                            (self.session, scope, time.time(), None, None))
        self.closed = False

    def add(self, category, name, amount, seconds, samples=1):
        with self.lock, self.db:
            self.db.execute("""INSERT INTO learning VALUES (?,?,?,?,?,?)
                ON CONFLICT(scope,category,name) DO UPDATE SET
                amount=amount+excluded.amount, seconds=seconds+excluded.seconds,
                samples=samples+excluded.samples""", (self.scope, category, name, amount, seconds, samples))
            self._revisions[category] = self._revisions.get(category, 0) + 1

    def revision(self, category):
        with self.lock:
            return self._revisions.get(category, 0)

    def stats(self, category):
        with self.lock:
            rows = self.db.execute("SELECT name,amount,seconds,samples FROM learning WHERE scope=? AND category=?",
                                   (self.scope, category)).fetchall()
        return {name: {"amount": a, "seconds": s, "samples": n} for name, a, s, n in rows}

    def incident(self, payload):
        from .eventlog import redact
        with self.lock, self.db:
            self.db.execute("INSERT INTO incidents(session,scope,created,payload) VALUES (?,?,?,?)",
                            (self.session, self.scope, time.time(), json.dumps(redact(payload), default=str)))
            self.db.execute("DELETE FROM incidents WHERE scope=? AND id NOT IN "
                            "(SELECT id FROM incidents WHERE scope=? ORDER BY id DESC LIMIT ?)",
                            (self.scope, self.scope, self.limit))

    def recent_incidents(self, limit=10):
        with self.lock:
            rows = self.db.execute("SELECT payload FROM incidents WHERE scope=? ORDER BY id DESC LIMIT ?",
                                   (self.scope, limit)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def finish(self, summary):
        with self.lock, self.db:
            self.db.execute("UPDATE sessions SET ended=?,summary=? WHERE id=? AND ended IS NULL",
                            (time.time(), json.dumps(summary, default=str), self.session))

    def review(self, payload, limit=2000):
        from .eventlog import redact
        created = time.time()
        payload = dict(payload, session=self.session, created=created)
        with self.lock, self.db:
            self.db.execute("INSERT INTO reviews(session,scope,created,payload) VALUES (?,?,?,?)",
                (self.session, self.scope, created, json.dumps(redact(payload), default=str)))
            self.db.execute("DELETE FROM reviews WHERE scope=? AND id NOT IN "
                "(SELECT id FROM reviews WHERE scope=? ORDER BY id DESC LIMIT ?)",
                (self.scope, self.scope, limit))

    def recent_reviews(self, limit=30):
        with self.lock:
            rows = self.db.execute("SELECT payload FROM reviews WHERE scope=? ORDER BY id DESC LIMIT ?",
                (self.scope, max(1, min(1000, limit)))).fetchall()
        return [json.loads(row[0]) for row in rows]

    def close(self):
        with self.lock:
            if not self.closed:
                self.db.close()
                self.closed = True
