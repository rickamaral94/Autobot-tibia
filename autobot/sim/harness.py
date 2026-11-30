"""Montagem do robô ligado ao simulador (usado por testes, CLI e painel)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from ..config.loader import load_bundle
from ..core.controller import Controller, State
from ..core.eventlog import EventLog
from ..core.types import ManualClock
from .adapters import SimInput, SimPerception
from .scenario import default_scenario
from .world import SimWorld

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = ROOT / "profiles" / "characters" / "sim_cavaleiro.yaml"


class SimHarness:
    def __init__(self, profile_path=DEFAULT_PROFILE, scenario: Optional[dict] = None, seed: int = 1,
                 observe: bool = False, log_path=None, bundle=None, log=None, memory=None):
        self.bundle = bundle or load_bundle(profile_path)
        self.scenario = scenario or default_scenario()
        self.world = SimWorld(self.scenario, seed=seed)
        self.clock = ManualClock(0.0)
        self.log = log or EventLog(log_path)
        self.perception = SimPerception(self.world)
        self.input = SimInput(self.world)
        self.ctrl = Controller(self.bundle, self.perception, self.input, self.clock, self.log,
                               observe=observe, memory=memory)
        self.dt = self.scenario["tick"]
        self.states_seen: list = []
        self.sent_log: list = []      # (t, estado, origem, tipo, payload) de comandos enviados

    def step(self) -> None:
        self.world.step(self.dt)
        self.clock.t = self.world.t
        self.ctrl.tick()
        st = self.ctrl.state.value
        for cmd, outcome in self.ctrl.arbiter.last_results:
            if outcome.value == "enviado":
                self.sent_log.append((self.world.t, st, cmd.source, cmd.kind.value, dict(cmd.payload)))
        if not self.states_seen or self.states_seen[-1] != st:
            self.states_seen.append(st)

    def run(self, seconds: float, until: Optional[Callable[["SimHarness"], bool]] = None) -> None:
        n = int(seconds / self.dt)
        for _ in range(n):
            self.step()
            if until and until(self):
                return
            if self.ctrl.state == State.ENCERRADO:
                return

    def start(self) -> "SimHarness":
        self.ctrl.start()
        return self
