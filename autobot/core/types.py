"""Tipos básicos compartilhados por percepção, decisão e execução."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Generic, Optional, TypeVar

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Relógio injetável: o simulador e os testes usam tempo simulado.
# ---------------------------------------------------------------------------
class Clock:
    def now(self) -> float:  # pragma: no cover - trivial
        return time.monotonic()


class ManualClock(Clock):
    def __init__(self, start: float = 0.0):
        self.t = start

    def now(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


# ---------------------------------------------------------------------------
# Observação com confiança e horário. value=None significa DESCONHECIDO,
# o que é diferente de 0 (valor conhecido igual a zero).
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Obs(Generic[T]):
    value: Optional[T]
    confidence: float
    ts: float
    source: str = ""
    note: str = ""

    @property
    def known(self) -> bool:
        return self.value is not None and self.confidence > 0.0

    def usable(self, now: float, min_conf: float = 0.6, max_age: float = 2.0) -> bool:
        return self.known and self.confidence >= min_conf and (now - self.ts) <= max_age

    @staticmethod
    def unknown(ts: float, source: str = "", note: str = "desconhecido") -> "Obs":
        return Obs(None, 0.0, ts, source, note)

    def to_dict(self) -> dict:
        v = self.value
        if hasattr(v, "to_dict"):
            v = v.to_dict()
        elif isinstance(v, (list, tuple)):
            v = [x.to_dict() if hasattr(x, "to_dict") else x for x in v]
        elif isinstance(v, (set, frozenset)):
            v = sorted(v)
        return {"value": v, "confidence": round(self.confidence, 3), "ts": round(self.ts, 3),
                "source": self.source, "note": self.note}


@dataclass(frozen=True)
class Position:
    x: int
    y: int
    z: int

    def dist(self, other: "Position") -> int:
        """Distância de Chebyshev no mesmo andar; grande se andares diferentes."""
        if other.z != self.z:
            return 10_000
        return max(abs(self.x - other.x), abs(self.y - other.y))

    def manhattan(self, other: "Position") -> int:
        if other.z != self.z:
            return 10_000
        return abs(self.x - other.x) + abs(self.y - other.y)

    def offset(self, dx: int, dy: int, dz: int = 0) -> "Position":
        return Position(self.x + dx, self.y + dy, self.z + dz)

    def to_dict(self) -> list:
        return [self.x, self.y, self.z]

    @staticmethod
    def of(v) -> "Position":
        if isinstance(v, Position):
            return v
        return Position(int(v[0]), int(v[1]), int(v[2]))

    def __str__(self) -> str:
        return f"({self.x},{self.y},{self.z})"


@dataclass(frozen=True)
class Rect:
    """Retângulo de tiles inclusivo em um andar."""
    x1: int
    y1: int
    x2: int
    y2: int
    z: int

    def contains(self, p: Position) -> bool:
        return p.z == self.z and self.x1 <= p.x <= self.x2 and self.y1 <= p.y <= self.y2


@dataclass(frozen=True)
class Creature:
    ref: str              # identificador estável quando disponível (sim) ou linha da battle list
    name: Optional[str]   # None quando o nome não foi reconhecido
    is_player: bool
    hp_pct: Optional[float]
    pos: Optional[Position]
    attacking_me: Optional[bool] = None
    battle_row: Optional[int] = None   # explicit mapping for desktop input (zero based)

    def to_dict(self) -> dict:
        return {"ref": self.ref, "name": self.name, "is_player": self.is_player,
                "hp_pct": self.hp_pct, "pos": self.pos.to_dict() if self.pos else None,
                "attacking_me": self.attacking_me, "battle_row": self.battle_row}


@dataclass(frozen=True)
class Corpse:
    ref: str
    pos: Position
    created: float

    def to_dict(self) -> dict:
        return {"ref": self.ref, "pos": self.pos.to_dict(), "created": self.created}


@dataclass(frozen=True)
class ItemSlot:
    index: int
    item: str
    count: int

    def to_dict(self):
        return {"index": self.index, "item": self.item, "count": self.count}


@dataclass(frozen=True)
class ContainerView:
    """Conteúdo de um recipiente aberto (mochila, corpo, depósito)."""
    ref: str
    kind: str             # "backpack" | "corpse" | "depot"
    items: tuple          # tuple[(item, count)]
    capacity_slots: Optional[int] = None
    slots: tuple = ()       # ItemSlot, required by calibrated desktop drag/drop

    def to_dict(self) -> dict:
        return {"ref": self.ref, "kind": self.kind, "items": [list(i) for i in self.items],
                "capacity_slots": self.capacity_slots, "slots": [s.to_dict() for s in self.slots]}


@dataclass(frozen=True)
class NpcWindow:
    kind: str             # "dialogue" | "trade" | "depot" | "none"
    npc: Optional[str] = None
    offers: tuple = ()    # tuple[(item, buy_price|None, sell_price|None)]

    def to_dict(self) -> dict:
        return {"kind": self.kind, "npc": self.npc, "offers": [list(o) for o in self.offers]}


class Connection(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    LOADING = "loading"


@dataclass
class Snapshot:
    """Fotografia do estado do jogo num instante. Todos os campos são Obs."""
    ts: float
    hp: Obs
    hp_max: Obs
    mana: Obs
    mana_max: Obs
    position: Obs
    creatures: Obs           # list[Creature] (inclui jogadores)
    target: Obs              # ref do alvo atual ou "" (sem alvo)
    capacity: Obs            # capacidade livre (oz)
    supplies: Obs            # dict item->quantidade no inventário
    money: Obs               # dinheiro carregado
    bank: Obs                # saldo bancário, se legível
    conditions: Obs          # frozenset[str]
    in_protection_zone: Obs  # bool
    combat_lock: Obs         # bool (impede logout/entrada em PZ, conforme servidor)
    cooldowns: Obs           # dict grupo->segundos restantes (se legível)
    npc_window: Obs          # NpcWindow
    open_containers: Obs     # list[ContainerView]
    corpses: Obs             # list[Corpse] visíveis
    messages: Obs            # list[str] mensagens novas desde a última leitura
    connection: Obs          # Connection
    dead: Obs                # bool
    ui_ok: Obs               # bool - interface reconhecida
    level: Obs
    experience: Obs
    skills: Obs              # dict skill->nível
    stamina_min: Obs         # minutos de stamina
    equipment: Obs = field(default_factory=lambda: Obs.unknown(0))
    fight_mode: Obs = field(default_factory=lambda: Obs.unknown(0))
    skill_progress: Obs = field(default_factory=lambda: Obs.unknown(0))
    item_charges: Obs = field(default_factory=lambda: Obs.unknown(0))
    movement_mode: Obs = field(default_factory=lambda: Obs.unknown(0))
    hp_percent: Obs = field(default_factory=lambda: Obs.unknown(0))
    mana_percent: Obs = field(default_factory=lambda: Obs.unknown(0))
    extra: dict = field(default_factory=dict)

    FIELDS = ("hp", "hp_max", "mana", "mana_max", "position", "creatures", "target", "capacity",
              "supplies", "money", "bank", "conditions", "in_protection_zone", "combat_lock",
              "cooldowns", "npc_window", "open_containers", "corpses", "messages", "connection",
              "dead", "ui_ok", "level", "experience", "skills", "stamina_min", "equipment",
              "fight_mode", "skill_progress", "item_charges", "movement_mode", "hp_percent", "mana_percent")

    @classmethod
    def empty(cls, ts: float, source: str = "") -> "Snapshot":
        return cls(ts=ts, **{f: Obs.unknown(ts, source) for f in cls.FIELDS})

    def get(self, name: str) -> Obs:
        return getattr(self, name)

    # ---- conveniências -------------------------------------------------
    def hp_pct(self) -> Optional[float]:
        if self.hp.known and self.hp_max.known and self.hp_max.value:
            return 100.0 * self.hp.value / self.hp_max.value
        return self.hp_percent.value if self.hp_percent.known else self.extra.get("hp_pct")

    def mana_pct(self) -> Optional[float]:
        if self.mana.known and self.mana_max.known and self.mana_max.value:
            return 100.0 * self.mana.value / self.mana_max.value
        return self.mana_percent.value if self.mana_percent.known else self.extra.get("mana_pct")

    def monsters(self) -> list:
        if not self.creatures.known:
            return []
        return [c for c in self.creatures.value if not c.is_player]

    def players(self) -> list:
        if not self.creatures.known:
            return []
        return [c for c in self.creatures.value if c.is_player]

    def supply(self, item: str) -> Optional[int]:
        if not self.supplies.known:
            return None
        return int(self.supplies.value.get(item, 0))

    def to_dict(self) -> dict:
        d = {f: self.get(f).to_dict() for f in self.FIELDS}
        d["ts"] = self.ts
        d["hp_pct"] = self.hp_pct()
        d["mana_pct"] = self.mana_pct()
        d["extra"] = self.extra
        return d
