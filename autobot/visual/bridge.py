"""Decisão do Autobot original com observações e aterramento visual restrito.

Nenhuma resposta do modelo cria comandos: ele só localiza um comando já proposto
pelos módulos originais. Operações de inventário/comércio mantêm o executor com
âncoras, preços e leitura de quantidade do Autobot.
"""
from __future__ import annotations

import copy
import time
from collections import deque
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.commands import InputBackend, InputCancelled, InputFocusLost, Kind
from ..core.controller import Controller, State
from ..core.eventlog import EventLog
from ..core.memory import SessionMemory, profile_scope
from ..core.types import Clock
from .desktop import WaitingForGame
from .observations import SnapshotSource
from .ollama import image_payload
from .service import scene_distance


class Grounding(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    found: bool
    kind: str = Field(max_length=40)
    target_id: str = Field(max_length=200)
    surface: Literal['terrain', 'minimap', 'battle_list', 'object', 'none']
    x: int = Field(ge=0, le=1000, strict=True)
    y: int = Field(ge=0, le=1000, strict=True)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=600)


VISUAL_KINDS = {Kind.WALK_TO, Kind.ATTACK, Kind.USE_AT}


def capabilities(bundle, backend, snapshot=None):
    p = bundle.profile
    rows = []
    def row(name, configured, missing, kinds=()):
        unavailable = [k.value for k in kinds if k not in VISUAL_KINDS and not backend.supports(k)]
        reasons = ([] if configured else [missing]) + (['Entrada ainda sem calibração: '+', '.join(unavailable)] if unavailable else [])
        rows.append({'name': name, 'integrated': True, 'ready': not reasons, 'reasons': reasons})
    row('cura_mana', any(r.enabled for r in p.healing), 'Perfil sem regras/hotkeys de cura ou mana.', [Kind.PRESS_KEY])
    row('combate', bool(p.targeting.creatures or p.targeting.attack_unknown), 'Perfil sem criaturas permitidas para atacar.', [Kind.ATTACK])
    row('ataques', any(r.enabled for r in p.attacks), 'Perfil sem magias/runas de ataque.', [Kind.PRESS_KEY])
    row('rotas', all(r.waypoints and (r.name!='modelo' or any(w.pos for w in r.waypoints)) for r in bundle.routes.values()) and len(bundle.routes) == 3,
        'Preencha as rotas de ida, retorno e caça; a imagem não fornece coordenadas mundiais ocultas.', [Kind.WALK_TO])
    row('loot', p.loot.enabled, 'Coleta desativada no perfil.', [Kind.USE_AT, Kind.MOVE_ITEM])
    row('compras', bool(p.supplies) and p.trade.budget_per_operation > 0 and p.trade.budget_per_session > 0,
        'Compras exigem suprimentos e orçamento por operação/sessão.', [Kind.TRADE_BUY])
    row('vendas', p.trade.sell_enabled and bool(p.loot.sell), 'Venda desativada ou sem lista de itens.', [Kind.TRADE_SELL])
    row('deposito', p.trade.deposit_items or p.trade.deposit_gold, 'Depósito desativado.',
        [Kind.MOVE_ITEM] if p.trade.deposit_items else [Kind.SAY])
    row('equipamentos', p.equipment_optimizer.enabled, 'Otimizador de equipamentos desativado.', [Kind.EQUIP_ITEM, Kind.UNEQUIP_ITEM])
    row('treino', p.training.enabled, 'Treino desativado no perfil.', [Kind.PRESS_KEY])
    row('comida_descanso', bool(p.rest.food_hotkey), 'Sem atalho de comida.', [Kind.PRESS_KEY])
    row('planejamento_memoria', True, '')
    if snapshot is not None:
        rows.append({'name': 'leituras', 'integrated': True,
                     'ready': all(snapshot.get(n).known for n in ('ui_ok','position','supplies','capacity')) and snapshot.ui_ok.value is True,
                     'reasons': [name+' desconhecido' for name in ('position', 'supplies', 'capacity')
                                 if not snapshot.get(name).known]})
    return rows



class CancelSignals:
    """Cancela cada gesto se sessão, árbitro OU runtime do painel parar."""
    def __init__(self, *events): self.events = tuple(e for e in events if e is not None)
    def is_set(self): return any(e.is_set() for e in self.events)
    def wait(self, timeout):
        deadline = time.monotonic()+timeout
        while not self.is_set():
            left = deadline-time.monotonic()
            if left <= 0: return False
            self.events[0].wait(min(left,.01))
        return True

class VisualBackend(InputBackend):
    name = 'autobot_com_visao_local'

    def __init__(self, desktop, client, legacy, cancel, event, max_age=1.5, parent_cancel=None):
        self.desktop, self.client, self.legacy = desktop, client, legacy
        self.cancel, self.event, self.max_age = cancel, event, max_age
        self.frame = None
        self.parent_cancel = parent_cancel
        self.input_cancel = CancelSignals(cancel, parent_cancel)

    def set_cancel_event(self, event):
        super().set_cancel_event(event)
        # O executor original usa o MESMO cancelamento do árbitro da sessão visual.
        # Não é usado simultaneamente pelo controlador pausado do painel.
        self.input_cancel = CancelSignals(self.cancel, event, self.parent_cancel)
        self.legacy.set_cancel_event(self.input_cancel)

    def supports(self, kind): return kind in VISUAL_KINDS or self.legacy.supports(kind)

    def _check(self):
        if self.input_cancel.is_set():
            raise InputCancelled('sessão visual cancelada')

    def is_target_focused(self):
        self._check()
        try:
            return self.frame is not None and self.desktop._window() == self.frame.window
        except WaitingForGame:
            return False

    def _fresh(self, base):
        self._check()
        fresh = self.desktop.capture()
        if fresh.window != base.window:
            raise InputFocusLost('janela/escala mudou; comando visual descartado')
        if time.monotonic()-base.captured_at > self.max_age:
            raise InputFocusLost('leitura visual desatualizada; nenhum comando enviado')
        # Mais estrito que o teste de deslocamento: combate/inventário podem mudar
        # em uma área pequena da imagem. Sem renovar timestamps por semelhança.
        if scene_distance(base.image, fresh.image) > .025:
            raise InputFocusLost('cena mudou antes da ação; aguardando nova leitura')
        return fresh

    def send(self, cmd, snapshot):
        self._check()
        if cmd.kind == Kind.ATTACK:
            entity = next((c for c in (snapshot.creatures.value or []) if c.ref == str(cmd.payload.get('ref'))), None)
            if entity is None or entity.is_player: raise ValueError('alvo não é um monstro confirmado')
        base = self.frame
        if base is None: raise InputFocusLost('sem captura da sessão')
        if cmd.kind not in VISUAL_KINDS or self.legacy.supports(cmd.kind):
            if self.desktop._window() != base.window:
                raise InputFocusLost('janela/escala mudou; comando descartado')
            # Sem substituir o preço, a quantidade, a hotkey ou o texto pelo modelo.
            self.legacy.send(cmd, snapshot)
            self.event('legacy_input_sent', command=cmd.to_dict())
            return
        fresh = self._fresh(base)
        identity = str(cmd.payload['ref']) if cmd.kind == Kind.ATTACK else str(cmd.payload['pos'])
        self.event('grounding', command=cmd.to_dict())
        location = self.client.ground(image_payload(fresh.image), cmd.to_dict(), identity, snapshot.to_dict())
        self._check()
        allowed = {Kind.WALK_TO: {'terrain', 'minimap'}, Kind.ATTACK: {'battle_list'}, Kind.USE_AT: {'object'}}
        if (not location.found or location.confidence < .90 or location.kind != cmd.kind.value
                or location.target_id != identity or location.surface not in allowed[cmd.kind]):
            raise InputFocusLost('destino visual do comando não foi confirmado')
        target = self._fresh(base)
        x, y = int(location.x*target.window['w']/1000), int(location.y*target.window['h']/1000)
        if cmd.kind == Kind.USE_AT:
            cfg = self.legacy.calib.input
            self.desktop.use(target, x, y, self.input_cancel, cfg)
        else:
            self.desktop.click(target, x, y, self.input_cancel)
        self.event('visual_input_sent', command=cmd.to_dict(), x=x, y=y, grounding=location.model_dump())


class FullSession:
    """Uma sessão contínua do Controller original, sem o limite de três cliques.

    Inferência fica fora do runtime do painel; F12 sinaliza cancelamento sem
    aguardar o servidor de IA. O relógio de observação continua sendo o da captura.
    """
    def __init__(self, service, bundle, legacy, parent=None, legacy_read=None):
        self.service, self.bundle, self.legacy = service, copy.deepcopy(bundle), legacy
        self.controller = None
        self.events = deque(maxlen=2000)
        self.images = deque(maxlen=3)
        self.latest_status = {}
        self.rows = capabilities(bundle, legacy)
        self.parent = parent
        self.legacy_read = legacy_read

    def stop(self):
        # Não aguardar o send lock: a inferência pode estar bloqueada na rede local.
        if self.controller:
            self.controller.arbiter._cancel.set()
            self.controller._stop_requested = 'sessão visual interrompida'

    def run(self, session, cancel, client, desktop, goal, metadata):
        from .. import __version__
        started = time.monotonic()
        state, note = 'completed', 'Sessão concluída.'
        log = memory = None
        old_cancel = getattr(self.legacy, '_cancel_event', None)
        def event(kind, **data):
            self.events.append({'elapsed_s': round(time.monotonic()-started, 3), 'kind': kind, **data})
            if kind.endswith('_input_sent'):
                with self.service.lock: self.service._clicks += 1
        try:
            if cancel.wait(max(0, self.service._deadline-time.monotonic())):
                raise InputCancelled('Início cancelado antes da captura.')
            self.service._update('checking_model', 'Verificando a IA local para a sessão do Autobot…')
            if not client.check().get('model_ready'): raise ValueError('Modelo local ausente; use Baixar modelo local.')
            source = SnapshotSource()
            backend = VisualBackend(desktop, client, self.legacy, cancel, event,
                                    self.bundle.profile.safety.max_observation_age_s,
                                    self.parent.arbiter._cancel if self.parent else None)
            scope = profile_scope(self.bundle, 'real_visual')
            memory_path = self.service.directory / 'memory.sqlite3'
            if self.parent and self.parent.memory.path is not None:
                memory_path, scope = self.parent.memory.path, self.parent.memory.scope
            memory = SessionMemory(memory_path, scope,
                                   self.bundle.profile.autonomy.incidents_limit)
            log = EventLog(self.service.directory / 'sessions' / (session+'.jsonl'))
            ctrl = self.controller = Controller(self.bundle, source, backend, Clock(), log=log, memory=memory)
            if self.parent:
                ctrl.ctx.bb.spent_session = self.parent.ctx.bb.spent_session
            ctrl.arm_start(execute=True)
            ctrl.startup.delay_s = 0  # A contagem já foi cumprida antes de abrir o modelo.
            deadline = started + self.bundle.profile.safety.startup_delay_s + self.bundle.profile.session.max_duration_min*60
            turns = 0
            while time.monotonic() < deadline:
                if cancel.is_set(): raise InputCancelled('Sessão visual cancelada.')
                try:
                    before = desktop.capture()
                except WaitingForGame as exc:
                    self.service._update('waiting_focus', str(exc))
                    if cancel.wait(.25): raise InputCancelled('Sessão visual cancelada.')
                    continue
                self.service._update('reading', 'Lendo a tela para os módulos do Autobot…')
                observation = client.observe(image_payload(before.image), self.bundle.profile.model_dump(mode='json'))
                if cancel.is_set(): raise InputCancelled('Leitura descartada após cancelamento.')
                turns += 1
                snap = observation.snapshot(before.captured_at)
                if self.legacy_read:
                    # Barras/OCR/arquivo de estado já configurados continuam disponíveis.
                    # A fonte local ganha apenas nos campos efetivamente conhecidos e frescos.
                    local = self.legacy_read()
                    now = time.monotonic()
                    for name in snap.FIELDS:
                        old, new = snap.get(name), local.get(name)
                        if new.usable(now, self.bundle.profile.safety.min_confidence,
                                      self.bundle.profile.safety.max_observation_age_s) and (
                                not old.usable(now, .85, self.bundle.profile.safety.max_observation_age_s)
                                or new.confidence >= old.confidence):
                            setattr(snap, name, new)
                            if name == 'creatures': snap.extra['players_detectable'] = local.extra.get('players_detectable', False)
                            if name == 'supplies': snap.extra['inventory_complete'] = local.extra.get('inventory_complete')
                            if name == 'equipment': snap.extra['equipment_complete'] = local.extra.get('equipment_complete')
                snap.ts = max([snap.ts] + [snap.get(n).ts for n in snap.FIELDS if snap.get(n).known])
                source.publish(snap); backend.frame = before
                latency = time.monotonic()-before.captured_at
                self.images.append(image_payload(before.image))
                event('observation', latency_s=round(latency, 3), state=snap.to_dict())
                # O modelo nunca transforma falta de dados em posição 0 ou mochila vazia.
                pending = ctrl._startup_profile_pending()
                if pending:
                    state, note = 'blocked_profile', pending
                    break
                if time.monotonic() >= deadline:
                    state, note = 'completed', 'Tempo máximo atingido; leitura tardia descartada.'
                    break
                ctrl.tick()
                self.latest_status = ctrl.status()
                self.rows = capabilities(self.bundle, self.legacy, snap)
                with self.service.lock:
                    self.service._decision = {'controller_state': ctrl.state.value, 'reason': ctrl.reason,
                                              'latency_s': round(latency, 3)}
                self.service._update('preparing' if ctrl.startup else 'running', ctrl.reason)
                event('controller', state=ctrl.state.value, reason=ctrl.reason,
                      sent_count=ctrl.arbiter.sent_count,
                      results=[{'command': c.to_dict(), 'outcome': o.value} for c,o in ctrl.arbiter.last_results])
                if ctrl.state == State.ENCERRADO:
                    state, note = 'completed', ctrl.reason
                    break
                if ctrl.state == State.PAUSADO:
                    # Uma pausa explícita não vira um loop infinito de inferências.
                    state = 'blocked_observations' if ctrl.pause_kind == 'percepcao' else 'blocked'
                    note = ctrl.reason
                    if latency > ctrl.bundle.profile.safety.max_observation_age_s:
                        note += f' Inferência: {latency:.1f}s; limite do perfil: {ctrl.bundle.profile.safety.max_observation_age_s:g}s.'
                    break
                if cancel.wait(.1): raise InputCancelled('Sessão visual cancelada.')
            else:
                state, note = 'completed', 'Tempo máximo da sessão atingido.'
        except (InputCancelled, InputFocusLost) as exc:
            state, note = 'cancelled', str(exc)
        except Exception as exc:
            from ..core.eventlog import redact_text
            state, note = 'failed', redact_text(exc)
        finally:
            self.stop()
            if self.controller:
                ctrl.arbiter.disable(note)
                # Transações interrompidas ficam registradas, sem nova tentativa automática.
                if ctrl.ctx.bb.transaction or ctrl.arbiter.pending_mutations():
                    ctrl.ctx.bb.transaction_interrupted = True
                    note += ' Transação pendente: confira inventário e saldo antes de outra sessão.'
                ctrl.planner.flush(); ctrl.feedback.flush()
                self.latest_status = ctrl.status()
            if self.controller and self.parent and not self.parent.memory.closed:
                with self.parent._control_lock:
                    self.parent.ctx.bb.spent_session = ctrl.ctx.bb.spent_session
                    with self.parent.memory.lock:
                        for category, revision in memory._revisions.items():
                            self.parent.memory._revisions[category] = self.parent.memory.revision(category)+revision
                    critical = (ctrl.ctx.bb.transaction_interrupted or bool(ctrl.ctx.bb.transaction)
                                or bool(ctrl.arbiter.pending_mutations()) or ctrl.pause_kind == 'critico'
                                or ctrl.progress_guard.confirmed or ctrl.arbiter.latched_reason
                                or (ctrl.ctx.snap is not None and ctrl.ctx.snap.dead.known and ctrl.ctx.snap.dead.value))
                    if critical:
                        self.parent.ctx.bb.transaction = copy.deepcopy(ctrl.ctx.bb.transaction)
                        self.parent.ctx.bb.transaction_interrupted = True
                        self.parent._pause('critico', note)
            if memory: memory.finish({'reason': note}); memory.close()
            if log: log.close()
            if old_cancel is not None: self.legacy.set_cancel_event(old_cancel)
            event('finished', state=state, note=note)
            report = {'format': 'autobot.visual.v2', 'app_version': __version__, 'session': session,
                      'mode': 'autobot_full_controller', 'model': client.model, 'goal': goal,
                      'capture_diagnostics': getattr(desktop, 'last_capture', {}),
                      'metadata': metadata, 'result': state, 'note': note,
                      'events': list(self.events), 'capabilities': self.rows,
                      'controller': self.latest_status, 'actions_sent': self.service._clicks,
                      'verification_note': 'Módulos originais; observações da IA sem validação em Tibia real.'}
            self.service._save_report(session, report, list(self.images), state, note)
