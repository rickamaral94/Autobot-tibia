"""Controlador central: máquina de estados explícita.

Ciclo de cada tick:
  percepção -> validação -> salvaguardas globais -> cura (reflexo) ->
  handler do estado -> árbitro (execução única) -> registro.
"""
from __future__ import annotations

from enum import Enum
from collections import deque
from functools import wraps
import threading
from typing import Optional

from ..config.loader import Bundle
from ..modules.combat import Combat
from ..modules.healing import Healing
from ..modules.looting import Looting, loot_proc
from ..modules.navigation import RouteRunner, follow_route
from ..modules.support import Metrics, Rest, Training
from ..modules.planner import Planner
from ..modules.equipment import EquipmentManager, apply_loadout
from ..modules.trade import travel_to, buy_proc, deposit_proc, depositable, plan_purchase, sell_proc, sellable
from ..perception.validator import PerceptionValidator
from .arbiter import Arbiter
from .commands import Command, InputBackend, Kind, Priority
from .context import Ctx
from .eventlog import EventLog
from .memory import SessionMemory
from .diagnostics import Diagnostics
from .feedback import Feedback
from .proc import ProcRunner
from .progress import ProgressGuard
from .types import Clock, Connection


class State(str, Enum):
    AGUARDANDO_INICIO = "AGUARDANDO_INICIO"
    PREPARAR = "PREPARAR"
    IR_PARA_CACA = "IR_PARA_CACA"
    CACAR = "CACAR"
    COLETAR = "COLETAR"
    TREINAR = "TREINAR"
    REABASTECER = "REABASTECER"
    VENDER = "VENDER"
    DEPOSITAR = "DEPOSITAR"
    RECUPERAR = "RECUPERAR"
    DESCANSAR = "DESCANSAR"
    EMERGENCIA = "EMERGENCIA"
    PAUSADO = "PAUSADO"
    ENCERRADO = "ENCERRADO"


TOWN_TASKS = {State.VENDER: "vender", State.DEPOSITAR: "depositar", State.REABASTECER: "reabastecer"}


def serialized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._control_lock:
            return method(self, *args, **kwargs)
    return wrapped


class Controller:
    def __init__(self, bundle: Bundle, perception, backend: InputBackend, clock: Clock,
                 log: Optional[EventLog] = None, observe: bool = False, memory=None):
        self._control_lock = threading.RLock()
        self.bundle = bundle
        self.perception = perception
        self.clock = clock
        self.log = log or EventLog()
        s = bundle.server
        p = bundle.profile
        self.arbiter = Arbiter(backend, clock, self.log, s.cooldown_groups,
                               min_interval=s.min_action_interval,
                               max_actions_per_tick=s.max_actions_per_tick, observe=observe,
                               default_cooldown=s.default_cooldown,
                               cooldown_margin=s.cooldown_margin_s)
        self.ctx = Ctx(bundle, clock, self.log, self.arbiter)
        self.arbiter.mutation_barrier = lambda: self.ctx.bb.transaction_interrupted or bool(self.ctx.bb.interrupted_mutations)
        self.progress_guard = ProgressGuard(self.ctx)
        self.validator = PerceptionValidator(p.safety.min_confidence, p.safety.max_observation_age_s)
        self.healing = Healing(self.ctx)
        self.combat = Combat(self.ctx)
        self.looting = Looting(self.ctx)
        self.rest = Rest(self.ctx)
        self.training = Training(self.ctx)
        self.equipment_manager = EquipmentManager(self.ctx)
        self.ctx.equipment_manager = self.equipment_manager
        self.metrics = Metrics(self.ctx)
        self.ctx.metrics = self.metrics
        self.memory = memory if memory is not None else SessionMemory(limit=p.autonomy.incidents_limit)
        self.planner = Planner(self.ctx, self.memory)
        self.ctx.planner = self.planner
        self.diagnostics = Diagnostics(self.ctx, self.memory)
        self.feedback = Feedback(self.ctx, self.memory)
        self.ctx.feedback = self.feedback
        self.state = State.PAUSADO
        self.state_since = clock.now()
        self.reason = "aguardando início"
        self.pause_kind: Optional[str] = "usuario"    # usuario | percepcao | critico
        self.resume_state = State.PREPARAR
        self.proc: Optional[ProcRunner] = None
        self.hunt_runner: Optional[RouteRunner] = None
        self.prev_hunt_state = State.CACAR
        self.history: list = []
        self.last_tick_t = clock.now()
        self.ticks = 0
        self.startup = None
        self._recovery_frames = 0
        self.started = False
        self._stop_requested = None
        self.emergency_cause: Optional[str] = None
        self.emergency_times = deque()
        self.reentry_after = 0.0
        self.too_many = False
        self.last_decision: dict = {}
        if bundle.warnings:
            for w in bundle.warnings:
                self.log.emit(clock.now(), "config", w, level="aviso")

    # ------------------------------------------------------------------ API
    @property
    def observe(self) -> bool:
        return self.arbiter.observe

    @serialized
    def set_observe(self, on: bool) -> None:
        if on and self.startup is not None:
            self._pause("usuario", "Início automático cancelado: modo observação selecionado.")
        self.arbiter.observe = on
        self.log.emit(self.clock.now(), "controle", f"Modo observação {'ativado' if on else 'desativado'}")

    @serialized
    def arm_start(self, execute: bool = True) -> None:
        """O clique real solicita execução; os primeiros comandos aguardam troca de janela e leitura."""
        if self.arbiter.latched_reason or self._stop_requested or not self.arbiter.enabled:
            raise ValueError("execução bloqueada; use Reiniciar após conferir a falha")
        if self.state == State.ENCERRADO:
            raise ValueError("sessão encerrada: use Reiniciar para iniciar uma nova sessão")
        if self.startup is not None or self.state != State.PAUSADO:
            return
        if self.pause_kind == 'critico' or self.progress_guard.confirmed or self.ctx.bb.transaction_interrupted:
            raise ValueError("confira a falha crítica/transação antes de retomar; o início automático não a ignora")
        from .startup import StartSequence
        cfg = self.bundle.profile.safety
        self.startup = StartSequence(self.clock.now(),cfg.startup_delay_s,cfg.startup_timeout_s,execute)
        self.arbiter.discard_proposals()
        self._go(State.AGUARDANDO_INICIO,"Início solicitado: troque para a janela do Tibia.")

    def _required_perception_groups(self):
        return ("ui", "vitals") if self.bundle.profile.session.mode == "manutencao" else \
               ("ui", "vitals", "position", "creatures", "inventory")

    def _startup_profile_pending(self):
        p = self.bundle.profile
        if p.session.mode == 'manutencao':
            if not any(r.enabled for r in p.healing) and not p.rest.food_hotkey and not p.emergency.escape_hotkey:
                return 'Perfil em manutenção sem ações configuradas: faltam atalhos de cura/mana/comida. Este perfil não contém uma rotina de caça.'
        else:
            empty = [name for name,route in self.bundle.routes.items() if not route.waypoints or
                     (route.name == 'modelo' and not any(w.pos for w in route.waypoints))]
            if empty:
                return 'Rotas ainda vazias: '+', '.join(empty)+'. A calibração de barras não cria trajetos de caça.'
        return None

    def _tick_startup(self, snap, health, now):
        seq = self.startup
        if seq is None or self._stop_requested:
            return
        self.arbiter.discard_proposals()
        # Nenhum handler/árbitro executa enquanto a preparação está ativa.
        if not self.arbiter.enabled or self.arbiter.latched_reason:
            self._pause('critico',self.arbiter.disabled_reason or self.arbiter.latched_reason)
            return
        if now < seq.requested_at+seq.delay_s:
            seq.phase = 'countdown'
            seq.note = f"Início em {seq.status(now)['remaining_s']}s. Use Alt+Tab para deixar o Tibia em primeiro plano."
        elif now-seq.requested_at-seq.delay_s >= seq.timeout_s:
            self._pause('usuario','Preparação não concluída: '+(seq.note or 'nenhuma leitura válida disponível'))
            return
        elif not self.arbiter.backend.is_target_focused():
            seq.phase, seq.good_frames = 'waiting_focus', 0
            seq.note = 'Aguardando o Tibia em primeiro plano. O início continuará automaticamente.'
        elif not health.is_ok('connection',*self._required_perception_groups()):
            seq.phase, seq.good_frames = 'calibrating', 0
            reason = snap.ui_ok.note if not health.ok['ui'] else health.why(*self._required_perception_groups())
            seq.note = 'Preparando a leitura: '+(reason or snap.extra.get('auto_calibration') or 'aguardando calibração')
        elif self._startup_profile_pending():
            seq.phase, seq.good_frames = 'waiting_profile', 0
            seq.note = self._startup_profile_pending()
        elif seq.last_snapshot_ts is not None and snap.ts <= seq.last_snapshot_ts:
            seq.phase, seq.good_frames = 'calibrating', 0
            seq.note = 'Aguardando uma nova captura com horário atualizado.'
        else:
            seq.last_snapshot_ts = snap.ts
            seq.phase = 'stabilizing'
            seq.good_frames += 1
            required = max(3,self.bundle.profile.safety.perception_recover_frames)
            seq.note = f"Leitura confirmada: {seq.good_frames}/{required}. O início será automático."
            if seq.good_frames >= required:
                if self.startup is not seq or self._stop_requested or not self.arbiter.enabled:
                    return
                execute = seq.execute
                self._go(State.PAUSADO,'Preparação concluída; iniciando a sessão configurada.')
                self.set_observe(not execute)
                self.start()
                return
        self.reason = seq.note

    def _enable_execution(self):
        # Emergência sinaliza fora do lock do controlador; não permita que enable()
        # limpe esse cancelamento quando a parada acontece durante a preparação.
        if self._stop_requested:
            return False
        self.arbiter.enable()
        if self._stop_requested:
            self.arbiter.disable(self._stop_requested)
            return False
        return True

    @serialized
    def start(self) -> None:
        if self.arbiter.latched_reason:
            raise ValueError("falha de execução bloqueada: use Reiniciar antes de iniciar outra sessão")
        if self.state == State.ENCERRADO:
            raise ValueError("sessão encerrada: use Reiniciar para iniciar uma nova sessão")
        if self.started:
            if self.state == State.PAUSADO:
                self.resume()
            return
        if not self._enable_execution():
            return
        self.started = True
        self.progress_guard = ProgressGuard(self.ctx)
        self.ctx.session_start = self.clock.now()
        self._go(State.PREPARAR, "início solicitado pelo usuário")

    @serialized
    def pause(self, reason: str = "pausado pelo usuário") -> None:
        self._pause("usuario", reason)

    @serialized
    def resume(self) -> None:
        if self.state == State.PAUSADO:
            if self.arbiter.latched_reason:
                raise ValueError("falha de execução bloqueada: use Reiniciar antes de retomar")
            if not self.started:
                self.start()
                return
            ctx = self.ctx
            if ctx.bb.transaction or ctx.bb.transaction_interrupted or ctx.bb.interrupted_mutations:
                if self.arbiter.pending_mutations():
                    raise ValueError("aguarde a confirmação pendente e confira inventário/saldo antes de retomar")
                if ctx.health is None or not ctx.health.is_ok("ui", "vitals", "inventory") or \
                        (ctx.bb.transaction and not ctx.usable(ctx.snap.money)) or \
                        ((ctx.bb.transaction or {}).get("requires_bank") and not ctx.usable(ctx.snap.bank)):
                    raise ValueError("leia e confira inventário, saldo e banco antes de retomar a transação interrompida")
                self.log.emit(ctx.now(), "controle", "Retomada manual após conferência da transação interrompida",
                              transaction=ctx.bb.transaction)
                ctx.complete_transaction()
                ctx.bb.transaction_interrupted = False
                ctx.bb.interrupted_mutations.clear()
                self.arbiter.clear_pending()
            # A retomada manual reconhece o novo patamar; nunca há retomada automática da perda.
            if self.progress_guard.confirmed:
                self.progress_guard = ProgressGuard(self.ctx)
            if not self._enable_execution():
                return
            self._go(State.PREPARAR, "retomado pelo usuário")

    @serialized
    def stop(self, reason: str = "parado pelo usuário") -> None:
        self.arbiter.disable(reason)
        self._go(State.ENCERRADO, reason)

    def emergency_stop(self, reason: str = "tecla de emergência") -> None:
        """Parada imediata: nenhuma ação é enviada depois disto."""
        self.startup = None
        self._stop_requested = reason
        self.arbiter.disable(reason)
        # Não bloqueia a interface esperando uma captura nativa que deixou de responder.
        if not self._control_lock.acquire(blocking=False):
            return
        try:
            self._stop_requested = None
            self._go(State.ENCERRADO, reason)
        finally:
            self._control_lock.release()

    @serialized
    def start_training(self):
        if self.state != State.PAUSADO or self.training.advanced.finished:
            raise ValueError("pause ou reinicie a sessão antes de iniciar uma nova fila de treino")
        if not self.bundle.profile.training.tasks:
            raise ValueError("configure ao menos um treino na seção de skills")
        if self.bundle.profile.session.mode != "ciclo":
            raise ValueError("treino de skills exige session.mode: ciclo")
        if self.ctx.snap is None or not self.ctx.usable(self.ctx.snap.in_protection_zone) or \
                not self.ctx.snap.in_protection_zone.value:
            raise ValueError("inicie a fila com o personagem em uma zona segura confirmada")
        self.bundle.profile.training.enabled=True
        self.start()

    # -------------------------------------------------------------- helpers
    def _go(self, new: State, reason: str) -> None:
        now = self.clock.now()
        if new != State.AGUARDANDO_INICIO:
            self.startup = None
        if new != self.state:
            self.log.emit(now, "estado", f"{self.state.value} -> {new.value}: {reason}",
                          de=self.state.value, para=new.value)
            self.history.append((round(now, 2), self.state.value, new.value, reason))
            self.history = self.history[-300:]
            self._close_proc()
            self.state = new
            self.state_since = now
            if new == State.RECUPERAR:
                self.rest.reset()
            if new == State.EMERGENCIA:
                self.metrics.emergencies += 1
                self.ctx.bb.flags.pop("escape_used", None)
                cfg = self.ctx.profile.autonomy
                self.emergency_times.append(now)
                while self.emergency_times and now - self.emergency_times[0] > cfg.emergency_window_s:
                    self.emergency_times.popleft()
                self.reentry_after = now + cfg.emergency_cooldown_s
                if len(self.emergency_times) >= cfg.max_emergencies_per_window:
                    self.ctx.bb.end_reason = "limite de emergências repetidas: revisar caça/rota antes de nova sessão"
                    self.log.alert(now, self.ctx.bb.end_reason, level="critico")
            if new == State.ENCERRADO:
                self.planner.flush()
                self.feedback.flush()
                self.memory.finish({"reason": reason, "metrics": self.metrics.per_hour()})
        self.reason = reason

    def _pause(self, kind: str, reason: str) -> None:
        self.arbiter.discard_proposals()
        self._recovery_frames = 0
        if self.ctx.bb.transaction or self.ctx.bb.transaction_interrupted or self.arbiter.pending_mutations():
            self.ctx.bb.transaction_interrupted = True
            kind = "critico"
            reason = "transação interrompida; confira inventário e saldo antes de Retomar: " + reason
        if self.state != State.PAUSADO:
            self.resume_state = State.PREPARAR
        self.pause_kind = kind
        level = "critico" if kind == "critico" else "alerta" if kind == "percepcao" else "info"
        if level != "info":
            self.log.alert(self.clock.now(), f"PAUSADO: {reason}", level=level)
        self._go(State.PAUSADO, reason)

    def _close_proc(self) -> None:
        if self.proc is not None:
            if not self.proc.done:
                if self.ctx.bb.transaction:
                    self.ctx.bb.transaction_interrupted = True
                self.ctx.bb.interrupted_mutations.update(self.arbiter.pending_mutation_ids())
            self.proc.close()
            self.proc = None

    def _run_proc(self, factory, name: str, priority_override=None):
        """Garante um procedimento ativo e avança um passo. Retorna o runner."""
        if self.proc is None or self.proc.name != name:
            self._close_proc()
            self.proc = ProcRunner(factory(), name)
        cmd = self.proc.tick()
        if cmd is not None:
            self.arbiter.propose(cmd)
        return self.proc

    def _propose_all(self, cmds) -> None:
        for c in cmds:
            self.arbiter.propose(c)

    # ------------------------------------------------------------ decisões
    def _return_reason(self) -> Optional[str]:
        ctx, p = self.ctx, self.bundle.profile
        snap = ctx.snap
        if ctx.bb.end_reason:
            return ctx.bb.end_reason
        if snap.supplies.known:
            for item, rule in p.supplies.items():
                n = snap.supply(item)
                if n is not None and n < rule.return_below:
                    return f"suprimento {item} = {n} < {rule.return_below}"
        if snap.capacity.known and snap.capacity.value < p.capacity.return_below:
            return f"capacidade {snap.capacity.value} < {p.capacity.return_below}"
        if ctx.bb.flags.get("cap_full"):
            return "capacidade insuficiente para loot"
        predicted = self.planner.decision.get("return_reason")
        if predicted:
            return predicted
        if p.session.stop_on_player_seen and snap.players():
            return "jogador avistado (configuração stop_on_player_seen)"
        if ctx.bb.hunt_started_t is not None:
            last = max(ctx.bb.last_kill_t, ctx.bb.hunt_started_t)
            if ctx.now() - last > p.session.max_hunt_minutes_without_kill * 60:
                return "sem progresso de caça (nenhuma morte no período configurado)"
        return None

    def _session_end_reason(self) -> Optional[str]:
        ctx, p = self.ctx, self.bundle.profile
        if (ctx.now() - ctx.session_start) / 60 >= p.session.max_duration_min:
            return "duração máxima da sessão atingida"
        st = p.rest.stamina_stop_below_min
        if st is not None and ctx.snap.stamina_min.known and ctx.snap.stamina_min.value < st:
            return f"stamina {ctx.snap.stamina_min.value} min < {st}"
        return None

    def _needs_town(self) -> Optional[State]:
        ctx, p = self.ctx, self.bundle.profile
        done = ctx.bb.town_done
        if "vender" not in done and sellable(ctx) and p.trade.sell_enabled:
            return State.VENDER
        if "depositar" not in done and p.trade.deposit_items and depositable(ctx):
            return State.DEPOSITAR
        if "reabastecer" not in done:
            for item, rule in p.supplies.items():
                n = ctx.snap.supply(item)
                if rule.buy and n is not None and n < rule.desired:
                    return State.REABASTECER
        return None

    def _supplies_ok_to_leave(self) -> Optional[str]:
        ctx, p = self.ctx, self.bundle.profile
        for item, rule in p.supplies.items():
            n = ctx.snap.supply(item)
            if n is None:
                return f"quantidade de {item} desconhecida"
            if n < rule.min_to_leave:
                return f"{item} = {n} < mínimo para sair ({rule.min_to_leave})"
        return None

    # ------------------------------------------------------------- tick
    @serialized
    def tick(self) -> None:
        if self._stop_requested:
            reason, self._stop_requested = self._stop_requested, None
            self.arbiter.discard_proposals()
            self._go(State.ENCERRADO, reason)
            return
        now = self.clock.now()
        self.ticks += 1
        self.last_tick_t = now
        snap = self.perception.read()
        if self._stop_requested:
            reason, self._stop_requested = self._stop_requested, None
            self.arbiter.discard_proposals()
            self._go(State.ENCERRADO, reason)
            return
        health = self.validator.check(snap, now)
        self.ctx.update(snap, health)
        self.ctx.bb.flags["state"] = self.state.value
        if self.startup is not None:
            self._tick_startup(snap, health, now)
            return
        if self.started and self.state not in (State.PAUSADO, State.ENCERRADO):
            self.planner.update(self.state.value, observe=self.observe)
            self.planner.evaluate()
        if self.ctx.usable(snap.messages):
            self.ctx.record_messages(snap.messages.value)
            for m in snap.messages.value:
                self.log.emit(now, "mensagem", m, level="debug")
        if self.state == State.ENCERRADO:
            self._execute(snap)
            return
        self.metrics.update(self.state.value)
        if not self._global_guards():
            self._execute(snap)
            return
        # reflexo de cura (todos os estados ativos)
        self._propose_all(self.healing.propose())
        if self.state not in (State.VENDER, State.REABASTECER, State.DEPOSITAR, State.DESCANSAR):
            food = self.rest.food_cmd()
            if food:
                self.arbiter.propose(food)
        handler = getattr(self, f"_h_{self.state.value.lower()}")
        handler()
        self._check_state_timeout()
        if self.state in (State.PAUSADO, State.ENCERRADO):
            self.arbiter.discard_proposals()
        results = self._execute(snap)
        sent = [c.describe() for c, o in results if o.value in ("enviado", "observacao")]
        if sent:
            self.last_decision = {"t": round(now, 2), "estado": self.state.value,
                                  "motivo": self.reason, "comandos": sent}

    def _execute(self, snap):
        self.ctx.bb.flags["state"] = self.state.value
        results = self.arbiter.step(snap)
        from .commands import Outcome
        for cmd, outcome in results:
            if outcome in (Outcome.CONFIRMED, Outcome.FAILED, Outcome.ERROR):
                self.ctx.bb.interrupted_mutations.discard(cmd.id)
        if any(cmd.mutates() and outcome in (Outcome.FAILED, Outcome.ERROR) for cmd, outcome in results):
            self.ctx.bb.transaction_interrupted = True
        self.diagnostics.observe(results, observe=self.observe)
        self.feedback.observe(results, observe=self.observe)
        return results

    def _global_guards(self) -> bool:
        """Retorna False se o tick deve parar aqui (sem propostas)."""
        ctx = self.ctx
        snap, health = ctx.snap, ctx.health
        p = self.bundle.profile
        if not self.started:
            return False
        if not self.arbiter.enabled and self.state != State.PAUSADO:
            self._pause("critico", self.arbiter.disabled_reason or "execução desativada")
            return False
        # morte
        if snap.dead.known and snap.dead.value:
            self.arbiter.disable("personagem morto")
            self._go(State.ENCERRADO, "morte detectada — encerrado; requer intervenção humana")
            self.log.alert(ctx.now(), "Morte detectada", level="critico")
            return False
        # desconexão
        if health.connection == Connection.OFFLINE:
            if ctx.bb.flags.get("expected_offline"):
                self._go(State.ENCERRADO, "sessão encerrada (logout/treino offline)")
            elif not (self.state == State.PAUSADO and self.pause_kind == "critico"):
                self._pause("critico", "desconexão detectada; reconexão automática não é feita "
                            "(credenciais nunca são manipuladas pelo robô)")
            return False
        if p.session.stop_on_progress_loss and self.progress_guard.check():
            kind = "critico" if self.progress_guard.confirmed else "percepcao"
            if self.state == State.PAUSADO and self.pause_kind in ("usuario", "critico"):
                if not self.progress_guard.confirmed:
                    return False
            if self.state != State.PAUSADO or self.pause_kind != kind:
                self._pause(kind, self.progress_guard.reason)
            return False
        if self.state == State.PAUSADO:
            # condição de recuperação definida: somente pausa por percepção, após N leituras boas
            self._recovery_frames = self._recovery_frames+1 if health.is_ok(*self._required_perception_groups()) else 0
            if self.pause_kind == "percepcao" and p.safety.auto_resume_after_perception \
                    and self._recovery_frames >= p.safety.perception_recover_frames:
                self.arbiter.clear_pending()
                self._go(State.PREPARAR, f"percepção estável por {health.good_streak} leituras; "
                         f"retomando pela reavaliação")
                return True
            return False
        # percepção inconsistente
        groups = self._required_perception_groups()
        if not health.is_ok(*groups):
            self._pause("percepcao", f"leitura inconsistente: {health.why(*groups)}")
            return False
        end = ctx.bb.end_reason or self._session_end_reason()
        if end:
            ctx.bb.end_reason = ctx.bb.end_reason or end
            # Finaliza transações em curso e restaura treinos pelos respectivos handlers.
            if self.state in (State.IR_PARA_CACA, State.RECUPERAR):
                self._go(State.DESCANSAR, ctx.bb.end_reason)
        # emergência (com histerese)
        hp = ctx.hp_pct()
        v = p.vitals
        risk = self.combat.assess()
        t = p.targeting
        if risk.near > t.max_enemies or risk.danger_sum > t.max_danger_sum:
            self.too_many = True
        elif risk.near <= t.max_enemies_exit and risk.danger_sum <= t.max_danger_sum:
            self.too_many = False
        cause = None
        if hp is not None and hp <= v.hp_emergency_pct:
            cause = f"vida {hp:.0f}% <= {v.hp_emergency_pct}%"
        elif self.too_many:
            cause = f"inimigos demais ({risk.near} perto, perigo {risk.danger_sum})"
        elif risk.avoid:
            cause = f"criatura a evitar: {', '.join(risk.avoid)}"
        elif self.planner.decision.get("retreat"):
            cause = "planejador: perda recente de vida acima da margem de sobrevivência"
        if cause and self.state != State.EMERGENCIA and self.state != State.ENCERRADO:
            self.prev_hunt_state = self.state
            self.emergency_cause = cause
            self._go(State.EMERGENCIA, cause)
        if ctx.bb.transaction_interrupted and self.state not in (State.EMERGENCIA, State.RECUPERAR, State.DESCANSAR):
            self._pause("critico", "transação sem resultado confiável; confira inventário e saldo antes de Retomar")
            return False
        return True

    def _check_state_timeout(self) -> None:
        lim = self.bundle.profile.safety.max_state_seconds.get(self.state.value)
        if lim and self.clock.now() - self.state_since > lim and not self.observe:
            self._pause("critico", f"estado {self.state.value} excedeu {lim:.0f}s sem concluir")

    # ------------------------------------------------------------ handlers
    def _h_preparar(self) -> None:
        ctx, p = self.ctx, self.bundle.profile
        if ctx.bb.transaction or ctx.bb.transaction_interrupted:
            self._pause("critico", "resultado anterior exige conferência manual; nova transação não será iniciada")
            return
        if ctx.bb.interrupted_mutations:
            self.reason = "aguardando a confirmação da movimentação anterior"
            return
        end = ctx.bb.end_reason or self._session_end_reason()
        if end:
            ctx.bb.end_reason = end
            self._go(State.ENCERRADO if p.session.mode == "manutencao" else State.DESCANSAR, end)
            return
        if p.session.mode == "manutencao":
            end = self._session_end_reason()
            if end:
                self._go(State.ENCERRADO, f"modo manutenção: {end}")
                return
            self.reason = "modo manutenção: apenas cura, mana, comida e emergência"
            return
        if not ctx.health.is_ok("inventory"):
            self.reason = f"aguardando leitura do inventário ({ctx.health.why('inventory')})"
            return
        if self.proc is not None and self.proc.name=="equipar_set":
            runner=self.proc
            cmd=runner.tick()
            if cmd: self.arbiter.propose(cmd)
            if runner.done:
                if runner.failed:
                    self._pause("critico", runner.failed.reason)
                else:
                    self._close_proc()
            return
        task = self.training.advanced.task if p.training.enabled and p.training.tasks else None
        if task:
            self.training.advanced.remember()
        if p.equipment_optimizer.enabled:
            report = self.equipment_manager.evaluate(task)
            if p.equipment_optimizer.auto_equip:
                if not report.get("complete"):
                    self._pause("critico", "otimizador: "+"; ".join(report.get("reasons", [])))
                    return
                if report["changes"] and (task or report.get("ineligible_current") or
                        report["score"]-report["current_score"] >= p.equipment_optimizer.min_improvement):
                    runner = self._run_proc(lambda:apply_loadout(ctx, report["recommended"]), "equipar_set")
                    if runner.done and runner.failed:
                        self._pause("critico", runner.failed.reason)
                    return
        end = self._session_end_reason()
        if end:
            ctx.bb.end_reason = end
            self._go(State.DESCANSAR, end)
            return
        in_hunt = ctx.in_hunt_area()
        if in_hunt:
            rr = self._return_reason()
            if rr is None:
                self._go(State.CACAR, "na área de caça com recursos suficientes")
                return
            ctx.bb.return_reason = rr
        if self.rest.needs_recovery() and ctx.snap.in_protection_zone.value:
            self._go(State.RECUPERAR, "vida/mana abaixo do mínimo em local seguro")
            return
        task = self._needs_town()
        if task:
            self._go(task, f"tarefa na cidade: {TOWN_TASKS[task]}"
                     + (f" (retorno: {ctx.bb.return_reason})" if ctx.bb.return_reason else ""))
            return
        if in_hunt:
            self._leave_hunt(ctx.bb.return_reason or "recursos insuficientes")
            return
        if self.rest.needs_recovery():
            self._go(State.RECUPERAR, "vida/mana abaixo do mínimo")
            return
        if p.training.enabled and not (p.training.tasks and self.training.advanced.finished):
            self._go(State.TREINAR, f"perfil de treino '{p.training.mode}' ativo")
            return
        why = self._supplies_ok_to_leave()
        if why:
            self._pause("critico", f"suprimentos insuficientes para sair: {why}")
            return
        ctx.bb.town_done.clear()
        ctx.bb.town_failures.clear()
        ctx.bb.return_reason = None
        ctx.bb.flags.pop("cap_full", None)
        self._go(State.IR_PARA_CACA, "preparação concluída")

    def _h_ir_para_caca(self) -> None:
        ctx = self.ctx
        # defesa durante o trajeto: só responde a quem ataca
        self._propose_all(self.combat.propose(defensive=True))
        runner = self._run_proc(lambda: follow_route(ctx, self.bundle.routes["to_hunt"], "navegacao"),
                                "to_hunt")
        if runner.done:
            if runner.failed:
                self._pause("critico", f"falha na rota até a caça: {runner.failed.reason}")
            else:
                ctx.bb.hunt_started_t = ctx.now()
                ctx.bb.last_kill_t = ctx.now()
                self._go(State.CACAR, "chegou à área de caça")

    def _hunt_runner(self) -> RouteRunner:
        if self.hunt_runner is None:
            r = RouteRunner(self.ctx, self.bundle.routes["hunt_loop"], source="navegacao")
            pos = self.ctx.pos()
            idx = r.nearest_index(pos) if pos else None
            r.index = idx or 0
            self.hunt_runner = r
        return self.hunt_runner

    def _leave_hunt(self, reason: str) -> None:
        ctx = self.ctx
        key = ("capacidade" if "capacidade" in reason else "suprimento" if "suprimento" in reason
               else "sessao" if "sess" in reason else "outro")
        self.metrics.returns[key] = self.metrics.returns.get(key, 0) + 1
        ctx.bb.return_reason = reason
        ctx.bb.hunt_started_t = None
        self.hunt_runner = None
        if ctx.bb.end_reason:
            self._go(State.DESCANSAR, reason)
            return
        task = self._needs_town()
        if task is None:
            ctx.bb.end_reason = f"retorno sem tarefa de cidade viável: {reason}"
            task = State.DESCANSAR
        self._go(task, f"retorno: {reason}")

    def _h_cacar(self) -> None:
        ctx = self.ctx
        if ctx.bb.hunt_started_t is None:
            ctx.bb.hunt_started_t = ctx.now()
            ctx.bb.last_kill_t = ctx.now()
        self.looting.observe()
        end = self._session_end_reason()
        if end:
            ctx.bb.end_reason = end
        rr = self._return_reason()
        if rr:
            self._leave_hunt(rr)
            return
        cmds = self.combat.propose(defensive=bool(rr))
        if cmds or self.combat.target_ref:
            self._propose_all(cmds)
            self.reason = f"combate: alvo {self.combat.target_ref}"
            if self.hunt_runner:
                self.hunt_runner.reset_progress()
            return
        if self.looting.pending():
            self._go(State.COLETAR, f"{len(ctx.bb.loot_queue)} corpo(s) para coletar")
            return
        runner = self._hunt_runner()
        cmd = runner.tick()
        if runner.status == "failed":
            self.hunt_runner = None
            self._leave_hunt(f"rota de caça falhou: {runner.reason}")
            return
        if cmd:
            self.arbiter.propose(cmd)
        self.reason = f"procurando alvos (rota de caça wp {runner.index})"

    def _h_coletar(self) -> None:
        ctx = self.ctx
        if ctx.bb.interrupted_mutations:
            self._propose_all(self.combat.propose(defensive=True))
            self.reason = "aguardando a confirmação da coleta anterior"
            return
        self.looting.observe()
        end = self._session_end_reason()
        if end:
            ctx.bb.end_reason = end
        rr = self._return_reason()
        if rr:
            self._leave_hunt(rr)
            return
        if self.combat.has_targets(defensive=True):
            self._go(State.CACAR, "atacado durante a coleta; loot fica na fila")
            return
        runner = self._run_proc(lambda: loot_proc(ctx, self.looting), "loot")
        if runner.done:
            if runner.failed and runner.failed.critical:
                self._pause("critico", runner.failed.reason)
                return
            if self.hunt_runner:
                self.hunt_runner.reset_progress()
            self._go(State.CACAR, "coleta concluída")

    def _town_task(self, factory, name: str) -> None:
        ctx = self.ctx
        if ctx.bb.interrupted_mutations:
            self.reason = "aguardando confirmação antes de planejar nova transação"
            return
        # A retirada não pode ser preterida indefinidamente por novos atacantes.
        if not ctx.in_hunt_area() and not ctx.bb.return_reason and not ctx.bb.end_reason:
            self._propose_all(self.combat.propose(defensive=True))
        runner = self._run_proc(factory, name)
        if not runner.done:
            self.reason = f"executando {name}"
            return
        if runner.failed:
            f = runner.failed
            n = ctx.bb.town_failures.get(name, 0) + 1
            ctx.bb.town_failures[name] = n
            if f.code == "npc_timeout" and not f.critical and \
                    n <= ctx.profile.autonomy.npc_recovery_attempts:
                self.log.emit(ctx.now(), "recuperacao", f"NPC sem resposta; reaproximando e reabrindo "
                              f"diálogo ({n}/{ctx.profile.autonomy.npc_recovery_attempts})")
                self._go(State.PREPARAR, "recuperação limitada de diálogo do NPC")
                return
            ctx.bb.town_done.add(name)
            if f.critical or n >= 2:
                self._pause("critico", f"{name} falhou: {f.reason}")
                return
            self.log.alert(ctx.now(), f"{name} falhou: {f.reason}")
            self._go(State.PREPARAR, f"{name} falhou ({f.reason}); reavaliando")
            return
        ctx.bb.town_done.add(name)
        ctx.bb.town_failures.pop(name, None)
        self._go(State.PREPARAR, f"{name} concluído")

    def _h_reabastecer(self) -> None:
        ctx = self.ctx

        def factory():
            minutes = self.bundle.profile.session.max_duration_min
            remaining = minutes - (ctx.now() - ctx.session_start) / 60
            proj = self.metrics.projected_need(max(0.0, min(remaining, 60)))
            plan, notes = plan_purchase(ctx, proj)
            for n in notes:
                self.log.emit(ctx.now(), "comercio", n, level="aviso")
            self.log.emit(ctx.now(), "comercio", f"Plano de compra: {plan}")
            return buy_proc(ctx, plan)
        self._town_task(factory, "reabastecer")

    def _h_vender(self) -> None:
        self._town_task(lambda: sell_proc(self.ctx), "vender")

    def _h_depositar(self) -> None:
        self._town_task(lambda: deposit_proc(self.ctx), "depositar")

    def _h_recuperar(self) -> None:
        status, _food = self.rest.recover_tick()   # comida já proposta no tick
        if status == "done":
            if self.ctx.usable(self.ctx.snap.in_protection_zone) and self.ctx.snap.in_protection_zone.value \
                    and self.ctx.now() < self.reentry_after:
                self.reason = f"recuperado; aguardando {self.reentry_after-self.ctx.now():.0f}s antes de tentar a caça novamente"
                return
            self._go(State.PREPARAR, "vida e mana nos valores desejados")
        elif status == "no_regen":
            self._pause("critico", "nenhuma recuperação observada (regeneração não pode ser "
                        "presumida: verifique comida/condições)")
        elif status == "timeout":
            self._pause("critico", "recuperação excedeu o tempo configurado")
        else:
            self.reason = f"recuperando (vida {self.ctx.hp_pct():.0f}%, mana {self.ctx.mana_pct():.0f}%)"

    def _h_treinar(self) -> None:
        ctx, p = self.ctx, self.bundle.profile
        advanced = self.training.advanced if p.training.tasks else None
        end = self._session_end_reason()
        if end:
            ctx.bb.end_reason = end
            if advanced:
                advanced.finishing=True
            else:
                self._go(State.DESCANSAR, end)
                return
        if advanced and advanced.finishing:
            runner = self._run_proc(advanced.finish_proc, "concluir_treino")
            if runner.done:
                if runner.failed:
                    self._pause("critico", f"restauração após treino: {runner.failed.reason}")
                else:
                    advanced.advance()
                    if advanced.finished or ctx.bb.end_reason:
                        ctx.bb.end_reason = ctx.bb.end_reason or "fila de treino concluída"
                        self._go(State.DESCANSAR, ctx.bb.end_reason)
                    else:
                        self._go(State.PREPARAR, "próximo skill da fila de treino")
            return
        task = advanced.task if advanced else None
        if (task and task.method == "offline") or (not advanced and p.training.mode == "offline"):
            runner = self._run_proc(lambda: self.training.offline_proc(), "treino_offline")
            if runner.done and runner.failed:
                ctx.bb.flags.pop("expected_offline", None)
                self._pause("critico", f"treino offline: {runner.failed.reason}")
            return
        from .types import Position
        tpos = Position.of(task.location) if task and task.location else p.locations.pos("training")
        me = ctx.pos()
        if tpos is not None and me is not None and me.dist(tpos) > 1:
            runner = self._run_proc(lambda: travel_to(ctx, tpos, tolerance=1, source="treino"),
                                    "ir_treino")
            if runner.done and runner.failed:
                self._pause("critico", f"não foi possível chegar ao local de treino: "
                            f"{runner.failed.reason}")
            else:
                self.reason = f"indo para o local de treino {tpos}"
            return
        status, cmd = self.training.tick()
        if cmd:
            self.arbiter.propose(cmd)
        if status == "done":
            ctx.bb.end_reason = "tempo máximo de treino atingido"
            self._go(State.DESCANSAR, ctx.bb.end_reason)
        elif status == "task_done":
            self.reason = "concluindo treino e restaurando configuração"
        elif status.startswith("stop:"):
            self._pause("critico", f"treino interrompido: {status[5:]}")
        else:
            self.reason = f"treinando: {self.training.progress()}"

    def _h_descansar(self) -> None:
        ctx = self.ctx
        if ctx.bb.end_reason is None:
            ctx.bb.end_reason = "descanso solicitado"
        runner = self._run_proc(lambda: self.rest.end_session_proc(), "descansar")
        if runner.done:
            if runner.failed:
                ctx.bb.flags.pop("expected_offline", None)
                self._pause("critico", f"não foi possível encerrar: {runner.failed.reason}")
            else:
                self._go(State.ENCERRADO, f"sessão encerrada: {ctx.bb.end_reason} ({runner.result})")

    def _h_emergencia(self) -> None:
        ctx, p = self.ctx, self.bundle.profile
        v = p.vitals
        hp = ctx.hp_pct()
        risk = self.combat.assess()
        hp_ok = hp is not None and hp >= v.hp_emergency_pct + v.emergency_exit_margin_pct
        fleeing = self.proc is not None and self.proc.name == "fuga"
        if not fleeing and hp_ok and not self.too_many and not risk.avoid and not self.planner.decision.get("retreat"):
            nxt = self.prev_hunt_state
            if nxt in (State.EMERGENCIA, State.PAUSADO, State.ENCERRADO):
                nxt = State.PREPARAR
            self._go(nxt, f"emergência resolvida (vida {hp:.0f}%, {risk.near} inimigos perto)")
            return
        flee = ((hp is not None and hp <= v.hp_emergency_pct) or self.too_many or risk.avoid
                or self.planner.decision.get("retreat")) \
            and p.emergency.flee_to_town and ctx.in_hunt_area()
        if p.emergency.escape_hotkey and not ctx.bb.flags.get("escape_used"):
            ctx.bb.flags["escape_used"] = True
            self.arbiter.propose(Command(Kind.PRESS_KEY, Priority.EMERGENCY, "emergencia",
                                         "ação de fuga configurada",
                                         payload={"key": p.emergency.escape_hotkey}))
        if flee or fleeing:
            runner = self._run_proc(lambda: follow_route(ctx, self.bundle.routes["to_town"], "fuga",
                                                         Priority.EMERGENCY), "fuga")
            self.reason = f"fugindo pela rota conhecida ({self.emergency_cause})"
            if runner.done:
                if runner.failed:
                    self._pause("critico", f"fuga falhou: {runner.failed.reason}")
                    return
                if not ctx.usable(ctx.snap.in_protection_zone) or not ctx.snap.in_protection_zone.value:
                    self._pause("critico", "rota de fuga terminou sem zona segura confirmada")
                    return
                self.hunt_runner = None
                ctx.bb.return_reason = f"fuga: {self.emergency_cause}"
                self._go(State.RECUPERAR, "fuga concluída; recuperando em local seguro")
            return
        # sem fuga: luta defensivamente enquanto a cura atua
        self._propose_all(self.combat.propose(defensive=True, priority=Priority.COMBAT))
        self.reason = f"emergência: {self.emergency_cause}"

    def _h_pausado(self) -> None:
        pass

    def _h_encerrado(self) -> None:
        pass

    # ------------------------------------------------------------ status
    def status(self) -> dict:
        ctx = self.ctx
        snap = ctx.snap
        return {
            "inicio": self.startup.status(self.clock.now()) if self.startup else {"active":False},
            "estado": self.state.value,
            "motivo": self.reason,
            "pausa": self.pause_kind if self.state == State.PAUSADO else None,
            "observacao": self.observe,
            "execucao_desativada": self.arbiter.disabled_reason,
            "tempo_no_estado": round(self.clock.now() - self.state_since, 1),
            "vida_pct": ctx.hp_pct() if snap else None,
            "mana_pct": ctx.mana_pct() if snap else None,
            "snapshot": snap.to_dict() if snap else None,
            "percepcao": ctx.health.to_dict() if ctx.health else None,
            "ultima_decisao": self.last_decision,
            "metricas": self.metrics.per_hour(),
            "sugestoes": self.metrics.suggestions(),
            "historico": self.history[-30:],
            "loot": dict(self.looting.picked),
            "abates": self.looting.kills,
            "gasto_sessao": ctx.bb.spent_session,
            "protecao_progresso": self.progress_guard.status(),
            "planejamento": dict(self.planner.decision),
            "resiliencia": {"emergencias_na_janela": sum(ctx.now()-t <= ctx.profile.autonomy.emergency_window_s for t in self.emergency_times),
                "espera_para_reentrada_s": max(0, round(self.reentry_after-ctx.now(), 1)),
                "transacao_pendente": ctx.bb.transaction,
                "transacao_interrompida": ctx.bb.transaction_interrupted,
                "falha_bloqueada": self.arbiter.latched_reason},
            "diagnosticos": list(self.diagnostics.recent),
            "aprendizado": self.planner.suggestions(),
            "equipamentos": dict(self.equipment_manager.report),
            "treinamento": self.training.progress() if snap else {},
        }
