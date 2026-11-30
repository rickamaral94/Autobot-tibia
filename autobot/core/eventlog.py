"""Registro estruturado: observação -> decisão -> comando -> resultado.

Nunca registra credenciais: campos com nomes sensíveis são mascarados.
"""
from __future__ import annotations

import json
import re
import threading
from collections import deque
from pathlib import Path
from typing import Optional

_SENSITIVE = re.compile(r"(senha|password|passwd|token|secret|segredo|account|conta|email)", re.I)


def redact(obj):
    if isinstance(obj, dict):
        return {k: ("***" if _SENSITIVE.search(str(k)) else redact(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj


class EventLog:
    LEVELS = ("debug", "info", "aviso", "alerta", "critico")

    def __init__(self, path: Optional[Path] = None, memory: int = 2000):
        self._mem = deque(maxlen=memory)
        self._alerts = deque(maxlen=500)
        self._lock = threading.Lock()
        self._fh = None
        if path:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(path, "a", encoding="utf-8")

    def emit(self, t: float, category: str, message: str, level: str = "info", **data) -> dict:
        rec = {"t": round(t, 3), "cat": category, "level": level, "msg": message}
        if data:
            rec["data"] = redact(data)
        with self._lock:
            self._mem.append(rec)
            if level in ("alerta", "critico", "aviso"):
                self._alerts.append(rec)
            if self._fh:
                self._fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                self._fh.flush()
        return rec

    def alert(self, t: float, message: str, level: str = "alerta", **data) -> dict:
        return self.emit(t, "alerta", message, level=level, **data)

    def recent(self, n: int = 200, category: Optional[str] = None) -> list:
        with self._lock:
            items = list(self._mem)
        if category:
            items = [r for r in items if r["cat"] == category]
        return items[-n:]

    def alerts(self, n: int = 100) -> list:
        with self._lock:
            return list(self._alerts)[-n:]

    def find(self, substring: str) -> list:
        with self._lock:
            return [r for r in self._mem if substring in r["msg"]]

    def close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
