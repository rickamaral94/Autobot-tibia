"""Registro estruturado: observação -> decisão -> comando -> resultado.

Nunca registra credenciais: campos com nomes sensíveis são mascarados.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Optional

_SENSITIVE = re.compile(r"(senha|password|passwd|token|secret|segredo|account|conta|email)", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_SECRET_TEXT = re.compile(r"\b(senha|password|passwd|token|secret|segredo)\s*[:=]\s*([^\s,;]+)", re.I)


def redact_text(value):
    return _EMAIL.sub("***", _SECRET_TEXT.sub(lambda m: m[1] + "=***", str(value)))


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("***" if _SENSITIVE.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class EventLog:
    LEVELS = ("debug", "info", "aviso", "alerta", "critico")

    def __init__(self, path: Optional[Path] = None, memory: int = 10000, *, db_path=None,
                 scope="default", retention=100000, rotate_bytes=10000000, backups=3, session_id=None):
        self._mem = deque(maxlen=memory)
        self._alerts = deque(maxlen=500)
        self._lock = threading.RLock()
        self._fh = None
        self._db = None
        self._db_path = Path(db_path) if db_path else (Path(path).with_suffix(".sqlite3") if path else None)
        self._path = Path(path) if path else None
        self.scope, self.session = scope, session_id or uuid.uuid4().hex
        self.retention, self.rotate_bytes, self.backups = retention, rotate_bytes, backups
        self._seq = self._writes = self._stored_count = 0
        self._last_commit = time.monotonic()
        self._closed = False
        if db_path is None and path:
            db_path = Path(path).with_suffix(".sqlite3")
        if db_path:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(db_path), check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, session TEXT,
                    category TEXT, level TEXT, message TEXT, payload TEXT);
                CREATE INDEX IF NOT EXISTS events_scope_id ON events(scope,id);
                CREATE INDEX IF NOT EXISTS events_scope_category ON events(scope,category,id);
            """)
            self._stored_count = self._db.execute("SELECT count(*) FROM events WHERE scope=?", (scope,)).fetchone()[0]
            self._prune()
            self._db.commit()
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(path, "a", encoding="utf-8")

    def emit(self, t: float, category: str, message: str, level: str = "info", **data) -> dict:
        rec = {"t": round(t, 3), "cat": category, "level": level, "msg": redact_text(message),
               "created": time.time(), "session": self.session, "scope": self.scope}
        if data:
            rec["data"] = redact(data)
        with self._lock:
            if self._closed:
                raise RuntimeError("log encerrado")
            if self._db:
                row = self._db.execute("INSERT INTO events(scope,session,category,level,message,payload) VALUES (?,?,?,?,?,?)",
                    (self.scope, self.session, category, level, rec["msg"], json.dumps(rec, ensure_ascii=False, default=str)))
                rec["id"] = row.lastrowid
                self._stored_count += 1
                self._writes += 1
                if self._stored_count > self.retention + 999:
                    self._prune()
                if self._writes >= 100 or time.monotonic() - self._last_commit >= 1 or level == "critico":
                    self._commit()
            else:
                self._seq += 1
                rec["id"] = self._seq
            self._mem.append(rec)
            if level in ("alerta", "critico", "aviso"):
                self._alerts.append(rec)
            if self._fh:
                line = json.dumps(rec, ensure_ascii=False, default=str) + "\n"
                if self._fh.tell() and self._fh.tell() + len(line.encode("utf-8")) > self.rotate_bytes:
                    self._rotate()
                self._fh.write(line)
                self._fh.flush()
        return rec

    def alert(self, t: float, message: str, level: str = "alerta", **data) -> dict:
        return self.emit(t, "alerta", message, level=level, **data)

    def recent(self, n: int = 200, category: Optional[str] = None) -> list:
        with self._lock:
            items = list(self._mem)
        if category:
            items = [r for r in items if r["cat"] == category]
        return items[-max(1, min(10000, n)):]

    def alerts(self, n: int = 100) -> list:
        with self._lock:
            return list(self._alerts)[-n:]

    def find(self, substring: str) -> list:
        with self._lock:
            return [r for r in self._mem if substring in r["msg"]]

    def close(self) -> None:
        with self._lock:
            if self._fh:
                self._fh.close()
                self._fh = None
            if self._db:
                self._prune()
                self._commit()
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                self._db.close()
                self._db = None
            self._closed = True

    def _commit(self):
        self._db.commit()
        self._writes = 0
        self._last_commit = time.monotonic()

    def _prune(self):
        if self._stored_count <= self.retention:
            return
        cutoff = self._db.execute("SELECT id FROM events WHERE scope=? ORDER BY id DESC LIMIT 1 OFFSET ?",
            (self.scope, self.retention)).fetchone()
        if cutoff:
            self._db.execute("DELETE FROM events WHERE scope=? AND id<=?", (self.scope, cutoff[0]))
            self._stored_count = self.retention

    def _rotate(self):
        self._fh.close()
        for i in range(self.backups, 0, -1):
            src = self._path if i == 1 else Path(str(self._path) + f".{i-1}")
            dst = Path(str(self._path) + f".{i}")
            if src.exists():
                src.replace(dst)
        self._fh = open(self._path, "w", encoding="utf-8")

    def query(self, limit=200, before=None, category=None, level=None, text=None, current_session=False):
        """Paginação por ID, mais recentes primeiro; conteúdo é sempre dado, nunca código."""
        limit = max(1, min(1000, int(limit)))
        if before is not None:
            before = int(before)
        with self._lock:
            persistent = self._db is not None
            stored = self._stored_count if persistent else len(self._mem)
            if persistent:
                self._prune()
                self._commit()
                stored = self._stored_count
            else:
                memory_records = list(self._mem)
        if persistent:
            # WAL e conexão própria: uma busca longa não segura o lock do emissor.
            clauses, params = ["scope=?"], [self.scope]
            for column, value in (("category", category), ("level", level)):
                if value:
                    clauses.append(column + "=?"); params.append(value)
            if current_session:
                clauses.append("session=?"); params.append(self.session)
            if before is not None:
                clauses.append("id<?"); params.append(before)
            if text:
                clauses.append("instr(lower(payload), lower(?))>0"); params.append(text[:500])
            reader = sqlite3.connect(str(self._db_path))
            try:
                reader.execute("PRAGMA query_only=ON")
                rows = reader.execute("SELECT id,payload FROM events WHERE " + " AND ".join(clauses) +
                    " ORDER BY id DESC LIMIT ?", (*params, limit+1)).fetchall()
            finally:
                reader.close()
            records = [dict(json.loads(payload), id=id_) for id_, payload in rows]
        else:
            records = [r for r in reversed(memory_records) if
                    (before is None or r["id"] < before) and (not category or r["cat"] == category)
                    and (not level or r["level"] == level) and (not current_session or r["session"] == self.session)
                    and (not text or text[:500].lower() in json.dumps(r, ensure_ascii=False).lower())][:limit+1]
        has_more = len(records) > limit
        records = records[:limit]
        return {"events": records, "next_before": records[-1]["id"] if has_more else None,
                "stored": stored, "retention": self.retention if persistent else self._mem.maxlen,
                "persistent": persistent, "session": self.session}
