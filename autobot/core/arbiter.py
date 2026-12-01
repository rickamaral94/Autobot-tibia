"""Árbitro central de comandos.

É o ÚNICO componente que fala com o backend de entrada. Garante:
- prioridade (emergência > cura > combate > loot > navegação > comércio);
- respeito a grupos de cooldown configurados e intervalo mínimo entre ações;
- nenhum reenvio enquanto o comando anterior com a mesma chave aguarda confirmação;
- limite de falhas consecutivas por chave (bloqueio temporário + alerta);
- verificação de foco da janela antes de cada envio;
- modo observação (registra o que faria, não envia nada).
"""
from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Optional

from .commands import Command, InputBackend, InputCancelled, InputFocusLost, Outcome
from .eventlog import EventLog
from .types import Clock, Snapshot


@dataclass
class _Pending:
    cmd: Command
    base: Snapshot
    deadline: float


class Arbiter:
    def __init__(self, backend: InputBackend, clock: Clock, log: EventLog,
                 cooldowns: dict, min_interval: float = 0.2, max_actions_per_tick: int = 1,
                 max_failures: int = 3, block_seconds: float = 30.0, observe: bool = False,
                 default_cooldown: float = 0.0, cooldown_margin: float = 0.0):
        self.backend = backend
        self.clock = clock
        self.log = log
        self.cooldowns = dict(cooldowns)
        self.default_cooldown = default_cooldown
        # margem somada ao cooldown: o envio ocorre antes de o cliente aplicar a ação
        # (latência variável), então liberar o grupo exatamente no cooldown causa exaustão
        self.cooldown_margin = cooldown_margin
        self.min_interval = min_interval
        self.max_actions_per_tick = max_actions_per_tick
        self.max_failures = max_failures
        self.block_seconds = block_seconds
        self.observe = observe
        self._proposals: list = []
        self._pending: dict = {}           # key -> _Pending
        self._group_ready: dict = {}       # grupo -> instante liberado
        self._last_sent = -1e9
        self._failures: dict = {}          # key -> falhas consecutivas
        self._blocked_until: dict = {}     # key -> instante
        self._disabled_reason: Optional[str] = None
        self.latched_reason: Optional[str] = None
        self.mutation_barrier = None
        self.last_results: list = []
        self.sent_count = 0
        self._obs_seen: dict = {}
        self._key_last_seen: dict = {}
        self._last_prune = clock.now()
        self._send_lock = threading.RLock()
        self._cancel = threading.Event()
        self.backend.set_cancel_event(self._cancel)

    # ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return self._disabled_reason is None

    def disable(self, reason: str, latched: bool = False) -> None:
        # Signal before taking the send lock: multi-input commands can abort mid-sequence.
        self._cancel.set()
        was_enabled = self._disabled_reason is None
        self._disabled_reason = reason
        if latched:
            self.latched_reason = reason
        if was_enabled:
            self.log.alert(self.clock.now(), f"Execução desativada: {reason}", level="critico")
        with self._send_lock:
            self._proposals.clear()

    def enable(self) -> None:
        with self._send_lock:
            if self.latched_reason:
                raise ValueError("falha de execução bloqueada: reinicie o aplicativo/painel antes de retomar")
            self._disabled_reason = None
            self._cancel.clear()

    def discard_proposals(self) -> None:
        self._proposals.clear()

    @property
    def disabled_reason(self) -> Optional[str]:
        return self._disabled_reason

    def propose(self, cmd: Command) -> None:
        self._proposals.append(cmd)

    def is_pending(self, key: str) -> bool:
        return key in self._pending

    def group_ready_in(self, group: Optional[str]) -> float:
        if not group:
            return 0.0
        return max(0.0, self._group_ready.get(group, -1e9) - self.clock.now())

    def failures(self, key: str) -> int:
        return self._failures.get(key, 0)

    def is_blocked(self, key: str) -> bool:
        return self._blocked_until.get(key, -1e9) > self.clock.now()

    def clear_pending(self) -> None:
        self._pending.clear()

    def pending_mutations(self) -> list:
        return [p.cmd.reason for p in self._pending.values() if p.cmd.mutates()]

    def pending_mutation_ids(self) -> set:
        return {p.cmd.id for p in self._pending.values() if p.cmd.mutates()}

    # ------------------------------------------------------------------
    def _finish(self, cmd: Command, outcome: Outcome) -> None:
        self.last_results.append((cmd, outcome))
        if cmd.on_result:
            try:
                cmd.on_result(cmd, outcome)
            except Exception as exc:  # um módulo com defeito não derruba o árbitro
                self.log.alert(self.clock.now(), f"Falha no callback de {cmd.source}: {exc}")

    def _resolve_pending(self, snap: Snapshot) -> None:
        now = self.clock.now()
        for key, p in list(self._pending.items()):
            verdict = None
            if p.cmd.verify is not None:
                try:
                    verdict = p.cmd.verify(p.base, snap)
                except Exception as exc:
                    self.log.alert(now, f"Erro na verificação de {p.cmd.describe()}: {exc}")
                    verdict = False
            if verdict is None and now >= p.deadline:
                verdict = False
            if verdict is None:
                continue
            del self._pending[key]
            if verdict:
                self._failures[key] = 0
                self.log.emit(now, "resultado", f"Confirmado: {p.cmd.describe()}", level="debug")
                self._finish(p.cmd, Outcome.CONFIRMED)
            else:
                self._record_failure(p.cmd)
                self._finish(p.cmd, Outcome.FAILED)

    def _record_failure(self, cmd: Command) -> None:
        key, now = cmd.dedup_key(), self.clock.now()
        n = self._failures.get(key, 0) + 1
        self._failures[key] = n
        self.log.emit(now, "resultado", f"NÃO confirmado ({n}/{self.max_failures}): "
                      f"{cmd.describe()}", level="aviso")
        if n >= self.max_failures:
            self._blocked_until[key] = now + self.block_seconds
            self._failures[key] = 0
            self.log.alert(now, f"Limite de tentativas atingido; bloqueado por "
                           f"{self.block_seconds:.0f}s: {cmd.describe()}")

    def step(self, snap: Snapshot) -> list:
        """Resolve verificações pendentes e executa as propostas do tick."""
        self.last_results = []
        self._resolve_pending(snap)
        now = self.clock.now()
        props = sorted(self._proposals, key=lambda c: (int(c.priority), c.id))
        self._proposals = []
        for cmd in props:
            self._key_last_seen[cmd.dedup_key()] = now
        if now - self._last_prune >= 30:
            self._last_prune = now
            for key, seen in list(self._key_last_seen.items()):
                if now - seen > 300 and key not in self._pending and not self.is_blocked(key):
                    self._key_last_seen.pop(key, None)
                    self._failures.pop(key, None)
                    self._blocked_until.pop(key, None)
                    self._obs_seen.pop(key, None)
        executed = 0
        best_executed_prio = None
        used_groups = set()
        for cmd in props:
            key = cmd.dedup_key()
            outcome = None
            if not self.enabled or self._cancel.is_set():
                outcome = Outcome.BLOCKED_DISABLED
            elif executed >= self.max_actions_per_tick:
                outcome = Outcome.PREEMPTED
            elif not self.backend.supports(cmd.kind):
                outcome = Outcome.UNSUPPORTED
            elif key in self._pending:
                outcome = Outcome.BLOCKED_PENDING
            elif cmd.mutates() and self.mutation_barrier and self.mutation_barrier():
                outcome = Outcome.BLOCKED_PENDING
            elif self.is_blocked(key):
                outcome = Outcome.BLOCKED_REPEAT
            elif cmd.cooldown_group and (self.group_ready_in(cmd.cooldown_group) > 0
                                         or cmd.cooldown_group in used_groups):
                outcome = Outcome.BLOCKED_COOLDOWN
            elif now - self._last_sent < self.min_interval:
                outcome = Outcome.BLOCKED_COOLDOWN
            if outcome is None and self.observe:
                if self._obs_seen.get(key, -1e9) + 2.0 <= now:   # evita repetir a mesma linha
                    self._obs_seen[key] = now
                    self.log.emit(now, "observacao", f"Executaria: {cmd.describe()}")
                outcome = Outcome.OBSERVED_ONLY
                executed += 1
            elif outcome is None:
                if not self.backend.is_target_focused():
                    outcome = Outcome.BLOCKED_FOCUS
                    self.log.emit(now, "execucao", "Janela do cliente sem foco: comando não enviado",
                                  level="aviso", cmd=cmd.describe())
                else:
                    try:
                        # Focus queries may block. Recheck cancellation AFTER them, under
                        # the same lock used by disable() to drain an in-flight send.
                        with self._send_lock:
                            if self._cancel.is_set() or not self.enabled:
                                raise InputCancelled("execução interrompida")
                            self.backend.send(cmd, snap)
                    except InputCancelled:
                        outcome = Outcome.BLOCKED_DISABLED
                    except InputFocusLost:
                        outcome = Outcome.BLOCKED_FOCUS
                    except Exception as exc:
                        outcome = Outcome.ERROR
                        self._last_sent = now
                        executed += 1
                        self._record_failure(cmd)
                        self.log.alert(now, f"Erro ao enviar {cmd.describe()}: {exc}")
                    else:
                        outcome = Outcome.SENT
                        executed += 1
                        self.sent_count += 1
                        self._last_sent = now
                        if best_executed_prio is None:
                            best_executed_prio = cmd.priority
                        if cmd.cooldown_group:
                            used_groups.add(cmd.cooldown_group)
                            cd = self.cooldowns.get(cmd.cooldown_group, self.default_cooldown)
                            self._group_ready[cmd.cooldown_group] = now + cd + self.cooldown_margin
                        if cmd.verify is not None:
                            self._pending[key] = _Pending(cmd, snap, now + cmd.verify_timeout)
                        else:
                            self._failures[key] = 0
                        self.log.emit(now, "comando", cmd.describe(), cmd=cmd.to_dict())
            self._finish(cmd, outcome)
        return list(self.last_results)
