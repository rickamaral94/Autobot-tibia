"""Montagem da aplicação (simulador ou cliente real) usada pelo painel e pela CLI."""
from __future__ import annotations

import platform
import shutil
import sys
import threading
from pathlib import Path
from typing import Optional

from .config.loader import load_bundle
from .core.controller import Controller
from .core.eventlog import EventLog
from .core.memory import SessionMemory, profile_scope
from .core.types import Clock
from .modules.navigation import RouteRecorder
from .runtime import BotRuntime, RuntimeBusy

ROOT = Path(__file__).resolve().parents[1]


def environment_report() -> dict:
    """Informações do ambiente local (SO, Python, dependências opcionais)."""
    def has(mod):
        try:
            __import__(mod)
            return True
        except Exception:
            return False
    return {
        "sistema": platform.system(), "versao_so": platform.release(), "maquina": platform.machine(),
        "python": sys.version.split()[0],
        "mss_captura": has("mss"), "pynput_entrada": has("pynput"),
        "windows_graphics_capture": has("windows_capture") if platform.system()=="Windows" else False,
        "xdotool": bool(shutil.which("xdotool")) if platform.system() == "Linux" else None,
        "observacao": "Cliente, versão e servidor são lidos do perfil do servidor (client.*) e "
                      "precisam ser confirmados pelo usuário.",
    }


class BotApp:
    """Mantém o controlador, a thread de execução e o gravador de rotas."""

    def __init__(self, profile_path, mode: str = "sim", calibration_path: Optional[str] = None,
                 state_file: Optional[str] = None, log_dir: Optional[str] = None, sim_speed: float = 1.0,
                 seed: int = 1):
        self.profile_path = Path(profile_path).resolve()
        self.mode = mode
        self.visual_agent = None
        self.calibration_path = calibration_path
        self.state_file = state_file
        self.sim_speed = sim_speed
        self.seed = seed
        self.log_dir = Path(log_dir) if log_dir else ROOT / "logs"
        self.recorder: Optional[RouteRecorder] = None
        self.hotkey = None
        self.lock = threading.RLock()
        self.harness = None
        self.runtime: Optional[BotRuntime] = None
        self._last_status = None
        self.economy = None
        self.build()

    # ------------------------------------------------------------------
    def build(self) -> None:
        with self.lock:
            self._build()

    def _build(self) -> None:
        self._stop_visual()
        if self.visual_agent and self.visual_agent.status()['active']:
            raise RuntimeBusy('aguarde a finalização da sessão visual cancelada antes de reiniciar')
        if self.runtime:
            self.runtime.shutdown()
            self.ctrl.planner.flush()
            self.ctrl.feedback.flush()
            self.ctrl.memory.finish({"reason": "reinicialização", "metrics": self.ctrl.metrics.per_hour()})
            self.ctrl.memory.close()
            self.ctrl.log.close()
            if self.economy:
                self.economy.close()
        if self.hotkey is not None:
            self.hotkey.stop()
            self.hotkey = None
        bundle = load_bundle(self.profile_path)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        scope = profile_scope(bundle, self.mode)
        memory_path = self.log_dir / "memory" / f"{scope}.sqlite3" if bundle.profile.autonomy.memory_enabled else None
        memory = SessionMemory(memory_path, scope, bundle.profile.autonomy.incidents_limit)
        cfg = bundle.profile.autonomy
        log = EventLog(self.log_dir / "events" / scope / "session.jsonl",
            db_path=self.log_dir / "events" / f"{scope}.sqlite3", scope=scope,
            retention=cfg.log_retention_events, rotate_bytes=cfg.log_rotate_bytes, backups=cfg.log_backups,
            session_id=memory.session)
        if self.mode == "sim":
            from .sim.harness import SimHarness
            self.harness = SimHarness(bundle=bundle, seed=self.seed, log=log, memory=memory)
            self.ctrl: Controller = self.harness.ctrl
            dt = self.harness.dt

            def before():
                self.harness.world.step(dt)
                self.harness.clock.t = self.harness.world.t
            self.runtime = BotRuntime(self.ctrl, tick_s=dt / max(0.1, self.sim_speed),
                                      before_tick=before,
                                      watchdog_timeout=bundle.profile.safety.watchdog_timeout_s)
        else:
            self.ctrl = self._build_real(bundle, log, memory=memory)
            self.runtime = BotRuntime(self.ctrl, tick_s=0.1,
                                      watchdog_timeout=bundle.profile.safety.watchdog_timeout_s)
        self.bundle = bundle
        self.runtime.before_tick = self._wrap_recorder(self.runtime.before_tick)
        self.frame_recorder = None
        if bundle.profile.autonomy.recording:
            from .core.recording import FrameRecorder
            self.frame_recorder = FrameRecorder(self.log_dir / "recordings" / memory.session,
                                                bundle.profile.autonomy.max_recorded_frames)
            self.runtime.after_tick = lambda: self.frame_recorder.record(self.ctrl)
        from .knowledge.economy import QuoteBook
        self.economy = QuoteBook(self.log_dir / "economy.sqlite3",
            (self.mode, bundle.server.name, bundle.server.client.server_name or "(não informado)"))
        record_frame = self.runtime.after_tick
        def after():
            if record_frame:
                record_frame()
            self.economy.observe(self.ctrl.ctx)
        self.runtime.after_tick = after
        self.runtime.start()
        self._last_status = None

    def _build_real(self, bundle, log, memory=None) -> Controller:
        from .io.desktop import DesktopInput, FocusGuard, install_emergency_hotkey
        from .perception.calibration import Calibration
        from .perception.screen import CompositePerception, FileStatePerception, mss_capture
        if not self.calibration_path:
            raise ValueError("modo real exige --calibracao")
        clock = Clock()
        calib = Calibration.load(self.calibration_path)
        from .perception.autocalibration import AutoScreenPerception
        from .config.client_presets import OFFICIAL_WINDOW_TITLE
        if calib.client_preset == 'tibia_official' and bundle.profile.safety.client_window_title == r'(?i)^Tibia$':
            bundle.profile.safety.client_window_title = OFFICIAL_WINDOW_TITLE
        focus = FocusGuard(bundle.profile.safety.client_window_title)
        # Perfis oficiais antigos também recebem a calibração inicial automática.
        import yaml
        if "auto_detect" not in yaml.safe_load(Path(self.calibration_path).read_text(encoding="utf-8")):
            calib.auto_detect = calib.client_preset == "tibia_official"
        capture_region = None if calib.auto_detect and calib.client_preset == 'tibia_official' else calib.capture_region
        sources = [AutoScreenPerception(calib, mss_capture(capture_region), clock,
                                    bundle.profile.vitals.hp_max, bundle.profile.vitals.mana_max,
                                    focus_check=lambda: focus.focused(fresh=True))]
        if self.state_file:
            sources.append(FileStatePerception(self.state_file, clock))
        perception = sources[0] if len(sources) == 1 else CompositePerception(sources, clock)
        backend = DesktopInput(calib, focus, capture=sources[0].capture,
                               protected_items=bundle.profile.protected_items())
        # modo real SEMPRE inicia em observação; o usuário desliga conscientemente no painel
        ctrl = Controller(bundle, perception, backend, clock, log, observe=True, memory=memory)
        self.hotkey = install_emergency_hotkey(bundle.profile.safety.emergency_hotkey,
                                               lambda: (self._stop_visual(), ctrl.emergency_stop("tecla global de emergência")))
        if self.hotkey is None:
            log.alert(clock.now(), "Tecla global de emergência indisponível (pynput/sessão gráfica); "
                      "use o botão do painel", level="aviso")
        return ctrl

    def _wrap_recorder(self, fn):
        def wrapped():
            if fn:
                fn()
            if self.recorder is not None and self.ctrl.ctx.snap is not None:
                self.recorder.observe(self.ctrl.ctx.pos())
        return wrapped

    # ------------------------------------------------------------------
    def _stop_visual(self):
        if self.visual_agent is not None:
            self.visual_agent.stop()

    def control(self, action: str) -> str:
        # Emergência cancela também inferências pendentes, sem esperar o lock do laço.
        if action == 'emergency':
            self._stop_visual()
            self.ctrl.emergency_stop('botão de emergência do painel')
            return self.ctrl.state.value
        if not self.lock.acquire(timeout=.25):
            raise RuntimeBusy('painel em reinicialização; tente novamente')
        try:
            if action in ('start','resume','pause','stop','observe_on','reset','training_start'):
                self._stop_visual()
                if action in ('start','resume','reset','training_start') and self.visual_agent and self.visual_agent.status()['active']:
                    raise RuntimeBusy('sessão visual cancelando; aguarde a finalização antes de iniciar outro controlador')
            return self._control(action)
        finally:
            self.lock.release()

    def _control(self, action: str) -> str:
        c = self.ctrl
        rt = self.runtime
        if action == "start":
            rt.call(c.arm_start, True) if self.mode == "real" else rt.call(c.start)
        elif action == "pause":
            rt.call(c.pause)
        elif action == "resume":
            if self.mode == "real" and c.pause_kind != "critico":
                rt.call(c.arm_start, not c.observe)
            else:
                rt.call(c.resume)
        elif action == "stop":
            rt.call(c.stop)
        elif action == "emergency":
            c.emergency_stop("botão de emergência do painel")   # sem lock: imediato
        elif action == "observe_on":
            rt.call(c.set_observe, True)
        elif action == "observe_off":
            rt.call(c.set_observe, False)
        elif action == "reset":
            self.build()
        elif action == "training_start":
            rt.call(c.start_training)
        elif action == "equipment_analyze":
            rt.call(c.equipment_manager.evaluate)
        else:
            raise ValueError(f"ação desconhecida: {action}")
        return c.state.value

    def status(self) -> dict:
        if not self.lock.acquire(timeout=.1):
            return self._unavailable_status()
        try:
            if not self.runtime.lock.acquire(timeout=.1):
                return self._unavailable_status()
            try:
                st = self._status_locked()
                self._last_status = st
                return st
            finally:
                self.runtime.lock.release()
        finally:
            self.lock.release()

    def _unavailable_status(self):
        st = dict(self._last_status or {})
        st.update(estado="SEM_RESPOSTA", sem_resposta=True, modo=self.mode, perfil=str(self.profile_path),
            motivo="Atualização indisponível. Use EMERGÊNCIA para cancelar novas entradas; após falha, use Reiniciar.",
            snapshot=None, percepcao=None, vida_pct=None, mana_pct=None, sim=None, inicio={"active":False},
            execucao_desativada=self.ctrl.arbiter.disabled_reason, erro_laco=self.runtime.error,
            watchdog=self.runtime.watchdog.tripped, observacao=self.ctrl.observe, tempo_no_estado=None)
        return st

    def _status_locked(self):
        st = self.ctrl.status()
        st["visual"] = self.visual_agent.status() if self.visual_agent else {"active":False,"state":"idle"}
        st["modo"] = self.mode
        st["inicio_delay_s"] = self.bundle.profile.safety.startup_delay_s
        st["perfil"] = str(self.profile_path)
        st["gravando_rota"] = self.recorder.to_route() if self.recorder else None
        st["alertas"] = self.ctrl.log.alerts(40)
        st["erro_laco"] = self.runtime.error
        st["watchdog"] = self.runtime.watchdog.tripped
        st["tempos_laco"] = self.runtime.timings()
        from .core.commands import Kind
        st["capacidades"] = {kind.value: self.ctrl.arbiter.backend.supports(kind) for kind in Kind}
        if self.harness is not None:
            st["sim"] = self.sim_view()
        return st

    def sim_view(self) -> dict:
        w = self.harness.world
        z = w.pos.z
        return {
            "mapa": w.maps[z], "z": z, "pos": w.pos.to_dict(),
            "criaturas": [{"x": c.pos.x, "y": c.pos.y, "nome": c.name, "jogador": c.is_player}
                          for c in w.creatures.values() if c.pos.z == z],
            "corpos": [[c.pos.x, c.pos.y] for c in w.corpses.values() if c.pos.z == z],
            "zonas": [z_.rect for z_ in self.bundle.profile.danger_zones if z_.rect[4] == z],
            "tempo": round(w.t, 1), "dinheiro": w.money, "deposito": w.depot,
        }

    def log_query(self, **filters):
        if not self.lock.acquire(timeout=.1):
            raise RuntimeBusy("painel em reinicialização; tente novamente")
        try:
            return self.ctrl.log.query(**filters)
        finally:
            self.lock.release()

    def learning_report(self):
        if not self.lock.acquire(timeout=.1):
            raise RuntimeBusy("painel em reinicialização; tente novamente")
        try:
            if not self.runtime.lock.acquire(timeout=.1):
                raise RuntimeBusy("execução ocupada; aprendizado temporariamente indisponível")
            try:
                return self._learning_report_locked()
            finally:
                self.runtime.lock.release()
        finally:
            self.lock.release()

    def _learning_report_locked(self):
        report = self.ctrl.feedback.report()
        report.update(mode=self.mode, profile=self.bundle.profile.name,
                      planner=dict(self.ctrl.planner.decision), suggestions=self.ctrl.planner.suggestions())
        return report

    def knowledge_query(self, kind="items", text="", limit=30, offset=0):
        return self.ctrl.ctx.knowledge.search(kind, text, limit, offset)

    def economy_query(self, item, max_age=3600):
        if not self.lock.acquire(timeout=.1):
            raise RuntimeBusy("painel em reinicialização")
        try:
            return self.economy.query(item, max_age=max_age)
        finally:
            self.lock.release()

    def record_quotes(self, rows):
        if not isinstance(rows,list) or not all(isinstance(row,dict) for row in rows):
            raise ValueError("cotações devem ser uma lista")
        if not self.lock.acquire(timeout=.1):
            raise RuntimeBusy("painel em reinicialização")
        try:
            return self.economy.record_many([dict(row,source="manual") for row in rows])
        finally:
            self.lock.release()

    def shutdown(self) -> None:
        self._stop_visual()
        if self.runtime:
            self.runtime.shutdown()
            if not self.ctrl.memory.closed:
                self.ctrl.planner.flush()
                self.ctrl.feedback.flush()
                self.ctrl.memory.finish({"reason": "aplicação encerrada", "metrics": self.ctrl.metrics.per_hour()})
                self.ctrl.memory.close()
                self.ctrl.log.close()
                if self.economy:
                    self.economy.close()
                    self.economy = None
        if self.hotkey is not None:
            try:
                self.hotkey.stop()
            except Exception:
                pass
