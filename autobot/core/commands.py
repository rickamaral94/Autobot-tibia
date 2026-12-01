"""Comandos abstratos. Os módulos só PROPÕEM comandos; quem executa é o Arbiter."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from threading import Event
from typing import Callable, Optional

from .types import Snapshot


class Priority(IntEnum):
    """Menor valor = maior prioridade (ordem exigida pela especificação)."""
    EMERGENCY = 0
    HEAL = 1
    COMBAT = 2
    LOOT = 3
    NAVIGATION = 4
    TRADE = 5


class Kind(str, Enum):
    PRESS_KEY = "press_key"        # payload: key
    SAY = "say"                    # payload: text
    WALK_TO = "walk_to"            # payload: pos (Position)
    STEP = "step"                  # payload: dx, dy
    ATTACK = "attack"              # payload: ref
    STOP_ATTACK = "stop_attack"
    USE_AT = "use_at"              # payload: pos (abre corpo/depósito, usa escada etc.)
    MOVE_ITEM = "move_item"        # payload: item, count, src, dst
    TRADE_BUY = "trade_buy"        # payload: item, count
    TRADE_SELL = "trade_sell"      # payload: item, count
    CLOSE_WINDOW = "close_window"
    LOGOUT = "logout"
    EQUIP_ITEM = "equip_item"
    UNEQUIP_ITEM = "unequip_item"
    SET_FIGHT_MODE = "set_fight_mode"
    SET_MOVEMENT_MODE = "set_movement_mode"
    USE_TOOL = "use_tool"  # explicit use-with hotkey followed by a calibrated tile click


class Outcome(str, Enum):
    SENT = "enviado"
    OBSERVED_ONLY = "observacao"      # modo observação: nada foi enviado
    BLOCKED_FOCUS = "bloqueado_foco"
    BLOCKED_COOLDOWN = "bloqueado_cooldown"
    BLOCKED_PENDING = "bloqueado_aguardando_confirmacao"
    BLOCKED_REPEAT = "bloqueado_repeticao"
    BLOCKED_DISABLED = "bloqueado_desativado"
    UNSUPPORTED = "nao_suportado"
    PREEMPTED = "preterido"
    ERROR = "erro"
    CONFIRMED = "confirmado"
    FAILED = "nao_confirmado"


_ids = itertools.count(1)

VerifyFn = Callable[[Snapshot, Snapshot], Optional[bool]]


@dataclass
class Command:
    kind: Kind
    priority: Priority
    source: str
    reason: str
    payload: dict = field(default_factory=dict)
    cooldown_group: Optional[str] = None
    # verify(base, atual) -> True confirmado, False falhou definitivamente, None ainda não sabe
    verify: Optional[VerifyFn] = None
    verify_timeout: float = 1.5
    # Chave de deduplicação: comandos com a mesma chave não são reenviados
    # enquanto o anterior aguarda confirmação, e acumulam falhas para o limitador.
    key: Optional[str] = None
    on_result: Optional[Callable[["Command", Outcome], None]] = None
    non_idempotent: bool = False
    id: int = field(default_factory=lambda: next(_ids))

    def dedup_key(self) -> str:
        if self.key:
            return self.key
        items = ",".join(f"{k}={v}" for k, v in sorted(self.payload.items()))
        return f"{self.source}:{self.kind.value}:{items}"

    def mutates(self) -> bool:
        return self.non_idempotent or self.kind in (Kind.MOVE_ITEM, Kind.TRADE_BUY, Kind.TRADE_SELL,
                                                   Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM)

    def describe(self) -> str:
        p = ", ".join(f"{k}={v}" for k, v in self.payload.items())
        return f"[{self.priority.name}] {self.source}: {self.kind.value}({p}) — {self.reason}"

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind.value, "priority": self.priority.name,
                "source": self.source, "reason": self.reason,
                "payload": {k: (v.to_dict() if hasattr(v, "to_dict") else v)
                            for k, v in self.payload.items()},
                "cooldown_group": self.cooldown_group, "non_idempotent": self.non_idempotent}


class InputBackend:
    """Interface do executor físico (simulador, teclado/mouse etc.)."""

    name = "abstract"

    def set_cancel_event(self, event: Event) -> None:
        """Cancellation shared with the arbiter; physical backends check between inputs."""
        self._cancel_event = event

    def supports(self, kind: Kind) -> bool:
        raise NotImplementedError

    def is_target_focused(self) -> bool:
        raise NotImplementedError

    def send(self, cmd: Command, snapshot: Snapshot) -> None:
        raise NotImplementedError


class InputCancelled(RuntimeError):
    """A stop request cancelled an input sequence."""


class InputFocusLost(RuntimeError):
    """The configured client no longer owns keyboard/mouse focus."""


