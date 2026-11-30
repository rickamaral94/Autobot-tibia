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
from .core.types import Clock
from .modules.navigation import RouteRecorder
from .runtime import BotRuntime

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
        self.build()

    # ------------------------------------------------------------------
    def build(self) -> None:
        if self.runtime:
            self.runtime.shutdown()
        bundle = load_bundle(self.profile_path)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        log = EventLog(self.log_dir / f"sessao_{bundle.profile.name.replace(' ', '_')}.jsonl")
        if self.mode == "sim":
            from .sim.harness import SimHarness
            self.harness = SimHarness(bundle=bundle, seed=self.seed, log=log)
            self.ctrl: Controller = self.harness.ctrl
            dt = self.harness.dt

            def before():
                self.harness.world.step(dt)
                self.harness.clock.t = self.harness.world.t
            self.runtime = BotRuntime(self.ctrl, tick_s=dt / max(0.1, self.sim_speed),
                                      before_tick=before,
                                      watchdog_timeout=bundle.profile.safety.watchdog_timeout_s)
        else:
            self.ctrl = self._build_real(bundle, log)
            self.runtime = BotRuntime(self.ctrl, tick_s=0.1,
                                      watchdog_timeout=bundle.profile.safety.watchdog_timeout_s)
        self.bundle = bundle
        self.runtime.before_tick = self._wrap_recorder(self.runtime.before_tick)
        self.runtime.start()

    def _build_real(self, bundle, log) -> Controller:
        from .io.desktop import DesktopInput, FocusGuard, install_emergency_hotkey
        from .perception.calibration import Calibration
        from .perception.screen import CompositePerception, FileStatePerception, ScreenPerception, mss_capture
        if not bundle.server.automation_allowed:
            raise PermissionError("O perfil do servidor não declara automation_allowed: true. Use o "
                                  "simulador ou um servidor de teste que permita automação.")
        if not self.calibration_path:
            raise ValueError("modo real exige --calibracao")
        clock = Clock()
        calib = Calibration.load(self.calibration_path)
        sources = [ScreenPerception(calib, mss_capture(calib.capture_region), clock,
                                    bundle.profile.vitals.hp_max, bundle.profile.vitals.mana_max)]
        if self.state_file:
            sources.append(FileStatePerception(self.state_file, clock))
        perception = sources[0] if len(sources) == 1 else CompositePerception(sources, clock)
        focus = FocusGuard(bundle.profile.safety.client_window_title)
        backend = DesktopInput(calib, focus, bundle.server.automation_allowed)
        # modo real SEMPRE inicia em observação; o usuário desliga conscientemente no painel
        ctrl = Controller(bundle, perception, backend, clock, log, observe=True)
        self.hotkey = install_emergency_hotkey(bundle.profile.safety.emergency_hotkey,
                                               lambda: ctrl.emergency_stop("tecla global de emergência"))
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
    def control(self, action: str) -> str:
        c = self.ctrl
        rt = self.runtime
        if action == "start":
            rt.call(c.start)
        elif action == "pause":
            rt.call(c.pause)
        elif action == "resume":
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
        else:
            raise ValueError(f"ação desconhecida: {action}")
        return c.state.value

    def status(self) -> dict:
        with self.runtime.lock:
            st = self.ctrl.status()
            st["modo"] = self.mode
            st["perfil"] = str(self.profile_path)
            st["gravando_rota"] = self.recorder.to_route() if self.recorder else None
            st["alertas"] = self.ctrl.log.alerts(40)
            st["erro_laco"] = self.runtime.error
            st["watchdog"] = self.runtime.watchdog.tripped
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

    def shutdown(self) -> None:
        if self.runtime:
            self.runtime.shutdown()
        if self.hotkey is not None:
            try:
                self.hotkey.stop()
            except Exception:
                pass
