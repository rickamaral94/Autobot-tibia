"""Procedimentos sequenciais baseados em geradores.

Um procedimento é um gerador que, a cada tick, produz um Command (proposto ao
árbitro) ou None (apenas espera). Ele é preemptível: se um comando de maior
prioridade for executado, o comando do procedimento é "preterido" e ele tenta
de novo no tick seguinte, sem perder o progresso.
"""
from __future__ import annotations

from typing import Callable, Generator, Optional

from .commands import Command, Kind, Outcome

Proc = Generator[Optional[Command], None, object]


class ProcFail(Exception):
    def __init__(self, reason: str, critical: bool = False, code: str = "unknown"):
        super().__init__(reason)
        self.reason = reason
        self.critical = critical
        self.code = code


def wait(ctx, seconds: float) -> Proc:
    t0 = ctx.now()
    while ctx.now() - t0 < seconds:
        yield None


def wait_until(ctx, cond: Callable[[], bool], timeout: float, reason: str,
               critical: bool = False) -> Proc:
    t0 = ctx.now()
    while not cond():
        if ctx.now() - t0 > timeout:
            raise ProcFail(reason, critical)
        yield None


def send(ctx, cmd: Command, max_wait: float = 10.0, retries: int = 0) -> Proc:
    """Propõe `cmd` até ser enviado. Se houver verificação, aguarda o veredito.
    Retorna Outcome.SENT, CONFIRMED ou FAILED."""
    original_callback = cmd.on_result
    for _attempt in range(retries + 1):
        box = {"sent": False, "final": None, "last": None}

        def cb(_c, o, box=box):
            box["last"] = o
            if o == Outcome.SENT:
                box["sent"] = True
            elif o in (Outcome.CONFIRMED, Outcome.FAILED):
                box["final"] = o
            if original_callback:
                original_callback(_c, o)

        cmd.on_result = cb
        t0 = ctx.now()
        while not box["sent"]:
            last = box["last"]
            mutates = cmd.non_idempotent or cmd.kind in (Kind.MOVE_ITEM, Kind.TRADE_BUY, Kind.TRADE_SELL, Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM)
            if (last == Outcome.ERROR or (last == Outcome.BLOCKED_FOCUS and cmd.non_idempotent)) and mutates:
                raise ProcFail("resultado de transação incerto; reconciliar antes de repetir", critical=True)
            if last == Outcome.UNSUPPORTED:
                raise ProcFail(f"comando não suportado pelo backend: {cmd.kind.value}")
            if last == Outcome.BLOCKED_REPEAT:
                raise ProcFail(f"comando bloqueado por repetição: {cmd.describe()}")
            if ctx.now() - t0 > max_wait:
                if last == Outcome.OBSERVED_ONLY:
                    raise ProcFail("modo observação: comando não executado")
                raise ProcFail(f"comando não pôde ser enviado ({last}): {cmd.describe()}")
            yield cmd
        if cmd.verify is None:
            return Outcome.SENT
        while box["final"] is None:
            yield None
        if box["final"] == Outcome.CONFIRMED:
            return Outcome.CONFIRMED
        if cmd.non_idempotent or cmd.kind in (Kind.MOVE_ITEM, Kind.TRADE_BUY, Kind.TRADE_SELL, Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM):
            raise ProcFail("transação sem confirmação; não reenviada", critical=True)
    return Outcome.FAILED


class ProcRunner:
    """Executa um procedimento tick a tick e expõe o estado final."""

    def __init__(self, gen: Proc, name: str):
        self.gen = gen
        self.name = name
        self.done = False
        self.failed: Optional[ProcFail] = None
        self.result = None

    def tick(self) -> Optional[Command]:
        if self.done:
            return None
        try:
            return next(self.gen)
        except StopIteration as stop:
            self.done = True
            self.result = stop.value
        except ProcFail as fail:
            self.done = True
            self.failed = fail
        return None

    def close(self) -> None:
        try:
            self.gen.close()
        except Exception:
            pass
        self.done = True
