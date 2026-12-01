"""Contexto compartilhado entre controlador e módulos."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..config.loader import Bundle
from ..perception.validator import PerceptionHealth
from .arbiter import Arbiter
from .eventlog import EventLog
from .types import Clock, Position, Snapshot


@dataclass
class Blackboard:
    kills: list = field(default_factory=list)          # [(t, pos, name)]
    loot_queue: dict = field(default_factory=dict)     # corpse ref -> info
    looted: set = field(default_factory=set)
    ignored_targets: dict = field(default_factory=dict)  # ref -> até quando
    return_reason: Optional[str] = None
    end_reason: Optional[str] = None
    town_done: set = field(default_factory=set)
    town_failures: dict = field(default_factory=dict)
    missing_supplies: set = field(default_factory=set)
    spent_session: int = 0
    last_kill_t: float = 0.0
    hunt_started_t: Optional[float] = None
    flags: dict = field(default_factory=dict)
    transaction: Optional[dict] = None
    transaction_interrupted: bool = False
    interrupted_mutations: set = field(default_factory=set)


class Ctx:
    def __init__(self, bundle: Bundle, clock: Clock, log: EventLog, arbiter: Arbiter):
        from ..knowledge import catalogue
        self.knowledge = catalogue()
        self.bundle = bundle
        self.profile = bundle.profile
        self.server = bundle.server
        self.clock = clock
        self.log = log
        self.arbiter = arbiter
        self.snap: Optional[Snapshot] = None
        self.prev: Optional[Snapshot] = None
        self.health: Optional[PerceptionHealth] = None
        self.bb = Blackboard()
        self.session_start = clock.now()
        self._once: dict = {}
        self.metrics = None   # preenchido pelo controlador
        self.messages: list = []   # [(t, texto)] mensagens recentes do jogo
        self.message_cursor = 0    # sequência absoluta; não muda quando o buffer é aparado

    def record_messages(self, messages) -> None:
        batch = [(self.now(), m) for m in messages]
        self.message_cursor += len(batch)
        self.messages = (self.messages + batch)[-self.profile.autonomy.message_history_limit:]

    def messages_since(self, cursor: int) -> list:
        oldest = self.message_cursor - len(self.messages)
        if cursor < oldest:
            raise ValueError("respostas do NPC excederam o histórico disponível")
        return [m for _t, m in self.messages[max(0, cursor - oldest):]]

    def now(self) -> float:
        return self.clock.now()

    def track_transaction(self, cmd, outcome, reserve=0, bank=False):
        from .commands import Outcome
        if outcome not in (Outcome.SENT, Outcome.ERROR):
            return
        if self.bb.transaction is None:
            self.bb.transaction = {"description": cmd.reason, "kind": cmd.kind.value,
                "started": self.now(), "reserved_cost": reserve, "requires_bank": bank,
                "accounted": False}
            # Reserva conservadora até observar o débito: interrupção não zera o orçamento.
            self.bb.spent_session += reserve
        if outcome == Outcome.ERROR:
            self.bb.transaction_interrupted = True

    def complete_transaction(self):
        self.bb.transaction = None

    def usable(self, observation) -> bool:
        return observation.usable(self.now(), self.profile.safety.min_confidence,
                                  self.profile.safety.max_observation_age_s)

    def update(self, snap: Snapshot, health: PerceptionHealth) -> None:
        self.prev = self.snap
        self.snap = snap
        self.health = health

    # ---- atalhos -------------------------------------------------------
    def pos(self) -> Optional[Position]:
        s = self.snap
        if s is None or not s.position.known:
            return None
        return s.position.value

    def hp_pct(self) -> Optional[float]:
        s = self.snap
        if s is None:
            return None
        if s.hp.known and s.hp_max.known and s.hp_max.value:
            return 100.0 * s.hp.value / s.hp_max.value
        if s.hp.known and self.profile.vitals.hp_max:
            return 100.0 * s.hp.value / self.profile.vitals.hp_max
        return s.extra.get("hp_pct")

    def mana_pct(self) -> Optional[float]:
        s = self.snap
        if s is None:
            return None
        if s.mana.known and s.mana_max.known and s.mana_max.value:
            return 100.0 * s.mana.value / s.mana_max.value
        if s.mana.known and self.profile.vitals.mana_max:
            return 100.0 * s.mana.value / self.profile.vitals.mana_max
        return s.extra.get("mana_pct")

    def item_value(self, item: str) -> int:
        info = self.server.items.get(item)
        if info is None:
            return 0
        for v in (info.value, info.sell_price, info.buy_price):
            if v is not None:
                return v
        return 0

    def item_weight(self, item: str) -> Optional[float]:
        info = self.server.items.get(item)
        return info.weight if info else None

    def in_hunt_area(self, pos: Optional[Position] = None) -> bool:
        pos = pos or self.pos()
        r = self.profile.locations.rect("hunt_area")
        return bool(pos and r and r.contains(pos))

    def in_danger_zone(self, pos: Position, forbidden_only: bool = False) -> bool:
        for z in self.profile.danger_zones:
            if forbidden_only and not z.forbidden:
                continue
            if z.r().contains(pos):
                return True
        return False

    def once(self, key: str, message: str, level: str = "aviso", every: float = 30.0) -> None:
        """Registra uma mensagem no máximo uma vez a cada `every` segundos."""
        now = self.now()
        if now - self._once.get(key, -1e9) >= every:
            self._once[key] = now
            if level in ("alerta", "critico"):
                self.log.alert(now, message, level=level)
            else:
                self.log.emit(now, "decisao", message, level=level)
