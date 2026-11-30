"""Testes unitários: observações, árbitro, validação de percepção e configuração."""
import copy

import pytest

from autobot.config.loader import ConfigError, load_bundle, validate_bundle
from autobot.config.models import MarketCfg, Vitals
from autobot.core.arbiter import Arbiter
from autobot.core.commands import Command, InputBackend, Kind, Outcome, Priority
from autobot.core.eventlog import EventLog, redact
from autobot.core.types import ManualClock, Obs, Snapshot
from autobot.modules.trade import MarketGuard
from autobot.perception.validator import PerceptionValidator
from autobot.sim.harness import DEFAULT_PROFILE


class FakeBackend(InputBackend):
    name = "fake"

    def __init__(self):
        self.sent = []
        self.focused = True

    def supports(self, kind):
        return kind != Kind.TRADE_BUY

    def is_target_focused(self):
        return self.focused

    def send(self, cmd, snap):
        self.sent.append(cmd)


def mk(prio, src="x", group=None, verify=None, key=None, kind=Kind.PRESS_KEY):
    return Command(kind, prio, src, "teste", payload={"key": src}, cooldown_group=group,
                   verify=verify, key=key, verify_timeout=1.0)


@pytest.fixture
def arb():
    clock = ManualClock(10.0)
    be = FakeBackend()
    a = Arbiter(be, clock, EventLog(), {"healing": 1.0}, min_interval=0.0, max_failures=3,
                block_seconds=30)
    return a, be, clock


def snap(t=0.0):
    return Snapshot.empty(t)


# --------------------------------------------------------------------- Obs
def test_zero_is_different_from_unknown():
    zero = Obs(0, 1.0, 1.0)
    unk = Obs.unknown(1.0)
    assert zero.known and zero.value == 0
    assert not unk.known
    assert zero.usable(1.5) and not unk.usable(1.5)
    assert not zero.usable(10.0, max_age=2.0)   # velho demais


# ----------------------------------------------------------------- Árbitro
def test_priority_heal_preempts_loot(arb):
    a, be, _ = arb
    loot = mk(Priority.LOOT, "loot")
    heal = mk(Priority.HEAL, "cura")
    a.propose(loot)
    a.propose(heal)
    res = dict((c.source, o) for c, o in a.step(snap()))
    assert res["cura"] == Outcome.SENT
    assert res["loot"] == Outcome.PREEMPTED
    assert [c.source for c in be.sent] == ["cura"]


def test_cooldown_group_respected(arb):
    a, be, clock = arb
    a.propose(mk(Priority.HEAL, "c1", group="healing"))
    a.step(snap())
    clock.advance(0.5)
    a.propose(mk(Priority.HEAL, "c2", group="healing"))
    res = a.step(snap())
    assert res[0][1] == Outcome.BLOCKED_COOLDOWN
    clock.advance(0.6)
    a.propose(mk(Priority.HEAL, "c3", group="healing"))
    assert a.step(snap())[0][1] == Outcome.SENT


def test_no_resend_while_pending_and_repeat_limit(arb):
    a, be, clock = arb
    never = lambda b, c: None   # noqa: E731
    for i in range(3):
        a.propose(mk(Priority.HEAL, "h", verify=never, key="k"))
        assert a.step(snap())[0][1] == Outcome.SENT
        clock.advance(0.5)
        a.propose(mk(Priority.HEAL, "h", verify=never, key="k"))
        assert a.step(snap())[0][1] == Outcome.BLOCKED_PENDING
        clock.advance(0.6)
        a.step(snap())   # resolve como não confirmado
    a.propose(mk(Priority.HEAL, "h", verify=never, key="k"))
    assert a.step(snap())[0][1] == Outcome.BLOCKED_REPEAT
    assert len(be.sent) == 3


def test_focus_lost_blocks(arb):
    a, be, _ = arb
    be.focused = False
    a.propose(mk(Priority.EMERGENCY, "e"))
    assert a.step(snap())[0][1] == Outcome.BLOCKED_FOCUS
    assert be.sent == []


def test_observe_mode_sends_nothing(arb):
    a, be, _ = arb
    a.observe = True
    a.propose(mk(Priority.HEAL, "h"))
    assert a.step(snap())[0][1] == Outcome.OBSERVED_ONLY
    assert be.sent == []


def test_disabled_and_unsupported(arb):
    a, be, _ = arb
    a.propose(mk(Priority.TRADE, "t", kind=Kind.TRADE_BUY))
    assert a.step(snap())[0][1] == Outcome.UNSUPPORTED
    a.disable("teste")
    a.propose(mk(Priority.EMERGENCY, "e"))
    assert a.step(snap())[0][1] == Outcome.BLOCKED_DISABLED
    assert be.sent == []


def test_redact_credentials():
    d = redact({"senha": "x", "password": "y", "nested": {"token": "z", "ok": 1}})
    assert d == {"senha": "***", "password": "***", "nested": {"token": "***", "ok": 1}}


# --------------------------------------------------------------- Percepção
def _online(t, hp=100, hp_max=200, pos=None):
    from autobot.core.types import Connection, Position
    s = Snapshot.empty(t)
    o = lambda v: Obs(v, 1.0, t)  # noqa: E731
    s.hp, s.hp_max, s.mana, s.mana_max = o(hp), o(hp_max), o(50), o(100)
    s.position = o(pos or Position(10, 10, 7))
    s.connection, s.ui_ok = o(Connection.ONLINE), o(True)
    s.creatures, s.supplies, s.capacity = o([]), o({}), o(100.0)
    return s


def test_validator_rejects_impossible_values_and_jumps():
    from autobot.core.types import Position
    v = PerceptionValidator()
    assert v.check(_online(1.0), 1.0).is_ok("vitals", "position")
    h = v.check(_online(1.2, hp=500), 1.2)
    assert not h.is_ok("vitals") and "fora" in h.reasons["vitals"]
    h = v.check(_online(1.4, pos=Position(300, 10, 7)), 1.4)
    assert not h.is_ok("position")


def test_validator_low_confidence_and_stale():
    v = PerceptionValidator(min_conf=0.7, max_age=1.0)
    s = _online(1.0)
    s.hp = Obs(100, 0.3, 1.0)
    assert not v.check(s, 1.0).is_ok("vitals")
    s2 = _online(1.0)
    assert not v.check(s2, 5.0).is_ok("vitals")   # observação de 4s atrás
    frozen = _online(6.0)
    for _ in range(4):
        h = v.check(frozen, 6.0)
    assert not h.is_ok("ui")


# ----------------------------------------------------------- Configuração
def test_example_profile_loads():
    b = load_bundle(DEFAULT_PROFILE)
    assert b.profile.name == "Cavaleiro Sim"
    assert set(b.routes) == {"to_hunt", "to_town", "hunt_loop"}


def test_config_rejects_protected_in_sell_list():
    b = copy.deepcopy(load_bundle(DEFAULT_PROFILE))
    b.profile.loot.sell.append("anel_missao_sim")
    with pytest.raises(ConfigError):
        validate_bundle(b)


def test_config_rejects_route_through_forbidden_zone():
    b = copy.deepcopy(load_bundle(DEFAULT_PROFILE))
    from autobot.config.models import Waypoint
    b.routes["hunt_loop"].waypoints.append(Waypoint(type="walk", pos=[4, 2, 8]))
    with pytest.raises(ConfigError):
        validate_bundle(b)


def test_config_vitals_order_and_market_limits():
    with pytest.raises(ValueError):
        Vitals(hp_emergency_pct=70, hp_min_pct=60)
    with pytest.raises(ValueError):
        MarketCfg(enabled=True)
    g = MarketGuard(MarketCfg())
    assert g.authorize("x", 1, 1)[0] is False
    g = MarketGuard(MarketCfg(enabled=True, max_unit_price={"x": 10}, max_quantity={"x": 5},
                              max_total=40))
    assert g.authorize("x", 10, 4)[0] is True
    assert g.authorize("x", 11, 1)[0] is False
    assert g.authorize("x", 10, 5)[0] is False   # total 50 > 40
