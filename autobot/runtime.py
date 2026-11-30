"""Execução em tempo real: laço do controlador em thread + watchdog."""
from __future__ import annotations

import threading
import time
from typing import Callable, Optional

from .core.types import Clock


class Watchdog:
    """Desativa a execução se o laço de controle parar de dar sinal de vida."""

    def __init__(self, controller, clock: Optional[Clock] = None, timeout: float = 5.0):
        self.ctrl = controller
        self.clock = clock or Clock()
        self.timeout = timeout
        self.last = self.clock.now()
        self.tripped = False

    def heartbeat(self) -> None:
        self.last = self.clock.now()

    def check(self) -> bool:
        """Retorna True se disparou."""
        if self.tripped:
            return True
        age = self.clock.now() - self.last
        if age > self.timeout:
            self.tripped = True
            self.ctrl.arbiter.disable(f"watchdog: laço de controle sem resposta há {age:.1f}s")
            self.ctrl.pause_kind = "critico"
            return True
        return False


class BotRuntime:
    """Roda `controller.tick()` periodicamente numa thread. Todas as chamadas
    externas (painel) passam pelo lock para evitar condições de corrida."""

    def __init__(self, controller, tick_s: float = 0.1, before_tick: Optional[Callable] = None,
                 watchdog_timeout: float = 5.0, after_tick: Optional[Callable] = None):
        self.ctrl = controller
        self.tick_s = tick_s
        self.before_tick = before_tick
        self.after_tick = after_tick
        self.lock = threading.RLock()
        self.watchdog = Watchdog(controller, timeout=watchdog_timeout)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._wd_thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.watchdog.heartbeat()
        self._thread = threading.Thread(target=self._loop, name="autobot-loop", daemon=True)
        self._thread.start()
        self._wd_thread = threading.Thread(target=self._wd_loop, name="autobot-watchdog", daemon=True)
        self._wd_thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self.ctrl.arbiter.disable("runtime encerrado")
        if self._thread:
            self._thread.join(timeout=2)
            if self._thread.is_alive():
                raise RuntimeError("laço anterior ainda ativo; reinicialização cancelada")
        if self._wd_thread:
            self._wd_thread.join(timeout=1)

    def _loop(self) -> None:
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                with self.lock:
                    if self.before_tick:
                        self.before_tick()
                    self.ctrl.tick()
                    if self.after_tick:
                        self.after_tick()
                self.watchdog.heartbeat()
            except Exception as exc:   # falha no laço = parada segura
                self.error = repr(exc)
                self.ctrl.arbiter.disable(f"erro no laço de controle: {exc!r}")
                self.ctrl.log.alert(self.ctrl.clock.now(), f"Erro no laço: {exc!r}", level="critico")
                self._stop.set()
                return
            time.sleep(max(0.0, self.tick_s - (time.monotonic() - t0)))

    def _wd_loop(self) -> None:
        while not self._stop.is_set():
            self.watchdog.check()
            time.sleep(0.5)

    def call(self, fn, *args, **kwargs):
        with self.lock:
            return fn(*args, **kwargs)
