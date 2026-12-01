"""Validação de consistência das observações.

Decide, a cada leitura, quais grupos de informação são confiáveis. Ações que
dependem de um grupo inválido são suspensas e o motivo é registrado.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..core.types import Connection, Snapshot

GROUPS = ("vitals", "position", "creatures", "inventory", "ui", "connection")


@dataclass
class PerceptionHealth:
    ok: dict = field(default_factory=lambda: {g: False for g in GROUPS})
    reasons: dict = field(default_factory=dict)
    good_streak: int = 0
    connection: Optional[Connection] = None

    def is_ok(self, *groups: str) -> bool:
        return all(self.ok.get(g, False) for g in groups)

    def why(self, *groups: str) -> str:
        return "; ".join(f"{g}: {self.reasons.get(g, '?')}" for g in groups if not self.ok.get(g))

    def overall_confidence(self) -> float:
        return sum(1 for g in GROUPS if self.ok[g]) / len(GROUPS)

    def to_dict(self) -> dict:
        return {"ok": dict(self.ok), "reasons": dict(self.reasons), "good_streak": self.good_streak,
                "connection": self.connection.value if self.connection else None}


class PerceptionValidator:
    def __init__(self, min_conf: float = 0.7, max_age: float = 1.5, max_jump_tiles: int = 4,
                 known_teleports: Optional[set] = None):
        self.min_conf = min_conf
        self.max_age = max_age
        self.max_jump = max_jump_tiles
        self.known_teleports = known_teleports or set()
        self.prev: Optional[Snapshot] = None
        self.health = PerceptionHealth()
        self._same_ts = 0

    def _usable(self, snap: Snapshot, now: float, *fields) -> Optional[str]:
        for f in fields:
            o = snap.get(f)
            if not o.known:
                return f"{f} desconhecido"
            if o.confidence < self.min_conf:
                return f"{f} com confiança {o.confidence:.2f} < {self.min_conf}"
            if now - o.ts > self.max_age:
                return f"{f} desatualizado ({now - o.ts:.1f}s)"
        return None

    def check(self, snap: Snapshot, now: float) -> PerceptionHealth:
        h = PerceptionHealth()
        prev = self.prev
        # leitura congelada: mesmo timestamp repetido
        if prev is not None and snap.ts == prev.ts:
            self._same_ts += 1
        else:
            self._same_ts = 0
        conn_issue = self._usable(snap, now, "connection")
        conn = snap.connection.value if conn_issue is None else None
        h.connection = conn
        h.ok["connection"] = conn is not None
        if conn is None:
            h.reasons["connection"] = conn_issue or "estado de conexão desconhecido"
        ui = snap.ui_ok
        ui_issue = self._usable(snap, now, "ui_ok")
        if ui_issue is not None or not ui.value:
            h.reasons["ui"] = ui.note or ui_issue or "interface não reconhecida; confira a calibração"
        elif self._same_ts >= 3:
            h.reasons["ui"] = "imagem congelada (mesma leitura repetida)"
        else:
            h.ok["ui"] = True
        if conn == Connection.ONLINE:
            # Valores absolutos existentes prevalecem; percentuais não inventam máximos.
            r = None
            for resource in ('hp','mana'):
                absolute = snap.get(resource)
                maximum = snap.get(resource+'_max')
                if absolute.known:
                    r = self._usable(snap,now,resource)
                    if r is None and maximum.known and not 0 <= absolute.value <= maximum.value:
                        r = f"{resource} fora de [0,{maximum.value}]"
                    if r is None and resource == 'hp' and not maximum.known:
                        r = self._usable(snap,now,'hp_percent')
                        if r is None and not 0 <= snap.hp_percent.value <= 100:
                            r = "hp_percent fora de [0,100]"
                else:
                    field = resource+'_percent'
                    r = self._usable(snap,now,field)
                    if r is None and not 0 <= snap.get(field).value <= 100:
                        r = f"{field} fora de [0,100]"
                if r:
                    break
            self._set(h, "vitals", r)
            # posição
            r = self._usable(snap, now, "position")
            if r is None and prev is not None and prev.position.known:
                a, b = prev.position.value, snap.position.value
                dt = max(1e-3, snap.ts - prev.ts)
                if a.z == b.z and a.dist(b) > self.max_jump + int(dt * 6) \
                        and b not in self.known_teleports:
                    r = f"salto de posição implausível {a}->{b}"
            self._set(h, "position", r)
            self._set(h, "creatures", self._usable(snap, now, "creatures"))
            self._set(h, "inventory", self._usable(snap, now, "supplies", "capacity"))
        else:
            for g in ("vitals", "position", "creatures", "inventory"):
                h.reasons[g] = ("conexão não confirmada pela leitura; calibre e teste a interface" if conn is None
                                else "cliente carregando" if conn == Connection.LOADING
                                else "personagem offline confirmado pela leitura")
        if not h.ok["ui"]:
            for g in ("vitals", "position", "creatures", "inventory"):
                if h.ok[g]:
                    h.ok[g] = False
                    h.reasons[g] = "interface inválida"
        all_ok = all(h.ok.values())
        h.good_streak = (self.health.good_streak + 1) if all_ok else 0
        self.health = h
        self.prev = snap
        return h

    @staticmethod
    def _set(h: PerceptionHealth, group: str, reason: Optional[str]) -> None:
        if reason is None:
            h.ok[group] = True
        else:
            h.ok[group] = False
            h.reasons[group] = reason
