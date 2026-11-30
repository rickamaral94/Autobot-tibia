"""Regressions from the runtime/client review; never operate a real account."""
import json
import threading
import time

import numpy as np
import pytest

from autobot.app import BotApp
from autobot.config.loader import load_bundle
from autobot.core.arbiter import Arbiter
from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.controller import State
from autobot.core.eventlog import EventLog
from autobot.core.types import Connection, ManualClock, Obs, Snapshot
from autobot.io.desktop import DesktopInput, FocusGuard
from autobot.perception.calibration import Calibration, Region
from autobot.perception.screen import CompositePerception, FileStatePerception, ScreenPerception, mss_capture
from autobot.perception.validator import PerceptionValidator
from autobot.sim.harness import DEFAULT_PROFILE

from .conftest import make_harness
from .test_core import FakeBackend, mk
from .test_perception_io import FakeKb, FakeMouse, RED, BLUE, base_img, calib, draw_bar


def test_emergency_between_focus_and_send_cancels_command():
    entered, release = threading.Event(), threading.Event()

    class WaitingFocus(FakeBackend):
        def is_target_focused(self):
            entered.set()
            assert release.wait(2)
            return True

    backend = WaitingFocus()
    arb = Arbiter(backend, ManualClock(1), EventLog(), {})
    arb.propose(mk(Priority.HEAL))
    worker = threading.Thread(target=lambda: arb.step(Snapshot.empty(1)))
    worker.start()
    try:
        assert entered.wait(2)
        arb.disable("emergency")
    finally:
        release.set()
        worker.join(2)
    assert not worker.is_alive()
    assert backend.sent == []
    assert arb.last_results[-1][1] == Outcome.BLOCKED_DISABLED


def test_timeout_clears_commands_already_proposed():
    h = make_harness()
    h.ctrl._go(State.PREPARAR, "regression")
    h.bundle.profile.session.mode = "manutencao"
    h.bundle.profile.safety.max_state_seconds["PREPARAR"] = .01
    h.world.hp = h.world.hp_max * .5
    h.world.mana = h.world.mana_max
    h.step()
    assert h.ctrl.state == State.PAUSADO
    assert h.ctrl.pause_kind == "critico"
    assert h.input.sent == []


def test_backend_errors_obey_repeat_limit_and_action_interval():
    class Broken(FakeBackend):
        def send(self, cmd, snapshot):
            self.sent.append(cmd)
            raise ValueError("broken adapter")

    clock, backend = ManualClock(1), Broken()
    arb = Arbiter(backend, clock, EventLog(), {}, min_interval=.2)
    for _ in range(30):
        arb.propose(mk(Priority.COMBAT, key="same"))
        arb.step(Snapshot.empty(clock.now()))
        clock.advance(.3)
    assert len(backend.sent) == 3
    assert arb.is_blocked("same")


def desktop(tmp_path, keyboard=None, title=None):
    c = calib(tmp_path, base_img())
    title = title if title is not None else {"value": "Client"}
    kb, mouse = keyboard or FakeKb(), FakeMouse()
    focus = FocusGuard("^Client$", title_fn=lambda: title["value"], cache_s=60)
    backend = DesktopInput(c, focus, automation_allowed=False,
                           controller_factory=lambda: (kb, mouse))
    return backend, kb, mouse, title


def test_cached_focus_is_not_reused_for_physical_input(tmp_path):
    backend, kb, _, title = desktop(tmp_path)
    assert backend.focus.focused()
    title["value"] = "Another application"
    with pytest.raises(RuntimeError, match="foco"):
        backend.send(mk(Priority.HEAL), Snapshot.empty(1))
    assert kb.events == []


def test_emergency_during_combo_releases_modifier_and_stops_next_key(tmp_path):
    class StopOnModifier(FakeKb):
        def press(self, key):
            super().press(key)
            arb.disable("emergency")

    backend, kb, _, _ = desktop(tmp_path, keyboard=StopOnModifier())
    arb = Arbiter(backend, ManualClock(1), EventLog(), {})
    cmd = mk(Priority.HEAL)
    cmd.payload = {"key": "ctrl+f1"}
    arb.propose(cmd)
    arb.step(Snapshot.empty(1))
    assert kb.events == [("down", "Key.ctrl"), ("up", "Key.ctrl")]
    assert arb.last_results[-1][1] == Outcome.BLOCKED_DISABLED


@pytest.mark.parametrize("stop", [True, False])
def test_dialogue_stops_between_characters_on_cancel_or_focus_loss(tmp_path, stop):
    title = {"value": "Client"}

    class InterruptTyping(FakeKb):
        def type(self, char):
            super().type(char)
            if stop:
                arb.disable("emergency")
            else:
                title["value"] = "Another application"

    backend, kb, _, _ = desktop(tmp_path, keyboard=InterruptTyping(), title=title)
    arb = Arbiter(backend, ManualClock(1), EventLog(), {})
    arb.propose(Command(Kind.SAY, Priority.TRADE, "npc", "test", payload={"text": "trade"}))
    arb.step(Snapshot.empty(1))
    assert kb.events == [("type", "t")]
    assert arb.last_results[-1][1] == (Outcome.BLOCKED_DISABLED if stop else Outcome.BLOCKED_FOCUS)


def state_file(tmp_path, **updates):
    path = tmp_path / "state.json"
    data = {"wall_ts": time.time(), **updates}
    path.write_text(json.dumps(data))
    return FileStatePerception(path, ManualClock(10)), path, data


def test_json_decodes_inventory_corpses_bank_npc_and_explicit_target_mapping(tmp_path):
    source, _, _ = state_file(tmp_path, bank=500, cooldowns={"healing": .5},
        corpses=[{"ref": "c1", "pos": [1, 2, 7]}],
        open_containers=[{"ref": "backpack", "kind": "backpack", "items": [["gold", 10]]}],
        npc_window={"kind": "trade", "npc": "Shop", "offers": [["potion", 10, 5]]},
        creatures=[{"id": 123, "name": "rat", "pos": [1, 2, 7],
                    "battle_row": 2, "attacking_me": True}], players_detectable=True)
    s = source.read()
    assert s.bank.value == 500 and s.cooldowns.value == {"healing": .5}
    assert s.corpses.value[0].ref == "c1"
    assert s.open_containers.value[0].items == (("gold", 10),)
    assert s.npc_window.value.kind == "trade"
    assert s.npc_window.value.npc == "Shop"
    assert s.npc_window.value.offers == (("potion", 10, 5),)
    assert s.creatures.value[0].attacking_me is True
    backend, _, mouse, _ = desktop(tmp_path)
    backend.send(Command(Kind.ATTACK, Priority.COMBAT, "test", "test", payload={"ref": "123"}), s)
    assert mouse.clicks[-1][0] == (70, 110)


def test_json_target_without_row_is_rejected_instead_of_guessing(tmp_path):
    source, _, _ = state_file(tmp_path, creatures=[{"id": "123", "name": "rat"}])
    backend, _, mouse, _ = desktop(tmp_path)
    with pytest.raises(ValueError, match="battle_row"):
        backend.send(Command(Kind.ATTACK, Priority.COMBAT, "test", "test",
                             payload={"ref": "123"}), source.read())
    assert mouse.clicks == []


@pytest.mark.parametrize("patch", [
    {"hp": "oops"}, {"online": "false"}, {"supplies": {"potion": -1}},
    {"wall_ts": float("nan")}, {"wall_ts": time.time() + 600},
    {"wall_ts": time.time() - 600}, {"schema_version": 2},
    {"pos": [1]}, {"npc_window": {"kind": "invalid"}},
])
def test_malformed_stale_or_future_json_is_unknown(tmp_path, patch):
    source, _, _ = state_file(tmp_path, **{"hp": 100, **patch})
    s = source.read()
    assert not s.hp.known and not s.ui_ok.known


def test_json_preserves_age_and_delivers_messages_once_per_frame(tmp_path):
    source, _, _ = state_file(tmp_path, wall_ts=time.time() - .5, messages=["Shop: hi"])
    a, b = source.read(), source.read()
    assert a.messages.value == ["Shop: hi"] and b.messages.value == []
    assert a.messages.ts < source.clock.now() - .4


def test_composite_ignores_stale_fields_and_preserves_offline_and_death():
    clock = ManualClock(10)
    stale = Snapshot.empty(1)
    stale.hp = Obs(200, 1, 1)
    fresh = Snapshot.empty(10)
    fresh.hp = Obs(100, .8, 10)
    fresh.connection = Obs(Connection.ONLINE, 1, 10)
    fresh.dead = Obs(False, 1, 10)
    alarm = Snapshot.empty(10)
    alarm.connection = Obs(Connection.OFFLINE, .9, 10)
    alarm.dead = Obs(True, .9, 10)

    class Source:
        def __init__(self, s): self.s = s
        def read(self): return self.s

    s = CompositePerception([Source(stale), Source(fresh), Source(alarm)], clock).read()
    assert s.hp.value == 100
    assert s.connection.value == Connection.OFFLINE and s.dead.value is True


def test_liveness_detects_stalled_animated_region_but_static_scene_is_valid(tmp_path):
    img = base_img()
    draw_bar(img, 10, 10, 100, 6, 75, RED)
    draw_bar(img, 10, 20, 100, 6, 80, BLUE)
    c = calib(tmp_path, img)
    clock = ManualClock(1)
    screen = ScreenPerception(c, lambda: img, clock, 400, 200)
    screen.read()
    clock.advance(60)
    assert screen.read().ui_ok.value is True   # static screen alone is not a failure
    c.liveness_region = Region(x=250, y=10, w=16, h=16)
    c.liveness_timeout_s = 1
    screen.read()
    clock.advance(1.1)
    stalled = screen.read()
    assert stalled.ui_ok.value is False
    assert not PerceptionValidator().check(stalled, clock.now()).is_ok("ui")
    img[10, 250] = np.array([100, 100, 100])
    assert screen.read().ui_ok.value is True


def test_real_builder_no_longer_requires_automation_flag(tmp_path, monkeypatch):
    import autobot.io.desktop as io
    import autobot.perception.screen as screen
    monkeypatch.setattr(screen, "mss_capture", lambda region: lambda: base_img())
    monkeypatch.setattr(io, "install_emergency_hotkey", lambda *args: None)
    path = tmp_path / "calibration.yaml"
    Calibration(name="test", resolution=[320, 200]).save(path)
    app = BotApp.__new__(BotApp)
    app.calibration_path, app.state_file = str(path), None
    bundle = load_bundle(DEFAULT_PROFILE)
    bundle.server.automation_allowed = False
    ctrl = app._build_real(bundle, EventLog())
    assert ctrl.observe is True and ctrl.arbiter.enabled


def test_capture_native_handles_are_created_in_the_capturing_thread(monkeypatch):
    import sys
    from types import SimpleNamespace
    created, used = [], []

    class Capture:
        monitors = [None, {"left": 0, "top": 0, "width": 2, "height": 2}]

        def __init__(self):
            self.owner = threading.get_ident()
            created.append(self.owner)

        def grab(self, monitor):
            used.append(threading.get_ident())
            assert self.owner == threading.get_ident()
            return np.zeros((2, 2, 4), dtype=np.uint8)

    monkeypatch.setitem(sys.modules, "mss", SimpleNamespace(mss=Capture))
    capture = mss_capture()
    assert created == []
    images = []
    worker = threading.Thread(target=lambda: images.append(capture()))
    worker.start()
    worker.join(2)
    assert not worker.is_alive() and images[0].shape == (2, 2, 3)
    assert created == used and created[0] != threading.get_ident()
