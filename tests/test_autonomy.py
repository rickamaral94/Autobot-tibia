import copy
import json

import pytest

from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.diagnostics import diagnose
from autobot.core.memory import SessionMemory, profile_scope
from autobot.core.proc import ProcFail, send
from autobot.core.recording import FrameRecorder, replay, snapshot_from_dict
from autobot.core.types import Obs, Position
from autobot.modules.inventory import movement_confirmed
from autobot.modules.pathfinding import find_path
from autobot.modules.navigation import RouteRunner
from autobot.config.models import Route, Waypoint
from autobot.perception.state import StateFrame

from .conftest import make_harness, run_until_state


def update(h, t, counts=None, hp=None):
    h.clock.t = h.world.t = t
    if counts is not None:
        h.world.inventory.update(counts)
    if hp is not None:
        h.world.hp = hp
    snap = h.perception.read()
    h.ctrl.ctx.update(snap, h.ctrl.validator.check(snap, t))
    return snap


def test_planner_returns_before_supplies_cross_fixed_threshold():
    h = make_harness(start=False)
    p, planner = h.bundle.profile, h.ctrl.planner
    p.autonomy.learning_min_seconds = 2
    p.autonomy.return_seconds = 10
    p.autonomy.return_margin_seconds = 5
    item = "pocao_mana_sim"
    update(h, 1, {item: 25}); planner.update("CACAR")
    update(h, 2, {item: 23}); planner.update("CACAR")
    update(h, 3, {item: 21}); planner.update("CACAR")
    decision = planner.evaluate()
    assert h.world.inventory[item] > p.supplies[item].return_below
    assert decision["return_reason"] and item in decision["return_reason"]
    assert h.ctrl._return_reason() == decision["return_reason"]


def test_planner_needs_data_and_does_not_learn_from_observation_or_town():
    h = make_harness(start=False)
    planner = h.ctrl.planner
    update(h, 1); planner.update("CACAR", observe=True)
    update(h, 2, {"pocao_mana_sim": 0}); planner.update("CACAR", observe=True)
    assert planner.consumed == {} and planner.hunt_seconds == 0
    assert planner.evaluate()["supply_seconds"] == {}
    update(h, 3); planner.update("DEPOSITAR")
    update(h, 4); planner.update("DEPOSITAR")
    assert planner.hunt_seconds == 0


def test_recent_damage_estimate_triggers_retreat():
    h = make_harness(start=False)
    for t, hp in ((1, 300), (2, 200), (3, 100)):
        update(h, t, hp=hp); h.ctrl.planner.update("CACAR")
    decision = h.ctrl.planner.evaluate()
    assert decision["retreat"] and decision["survival_estimate_seconds"] == 1


def test_learning_persists_and_is_isolated_by_profile_and_mode(tmp_path):
    path = tmp_path / "memory.sqlite3"
    a = SessionMemory(path, "real-profile-A")
    a.add("supply", "potion", 5, 100)
    a.finish({"alive": True}); a.close()
    b = SessionMemory(path, "real-profile-A")
    assert b.stats("supply")["potion"]["amount"] == 5
    c = SessionMemory(path, "sim-profile-A")
    assert c.stats("supply") == {}
    h = make_harness(start=False)
    assert profile_scope(h.bundle, "sim") != profile_scope(h.bundle, "real")
    original = profile_scope(h.bundle, "real")
    h.bundle.server.client.version = "different"
    assert profile_scope(h.bundle, "real") != original
    b.close(); c.close()


def test_incidents_have_bounded_retention(tmp_path):
    m = SessionMemory(tmp_path / "history.sqlite3", limit=2)
    for i in range(5): m.incident({"i": i})
    assert [r["i"] for r in m.recent_incidents()] == [4, 3]
    m.close()


def test_learned_target_bonus_never_overrides_configured_priority():
    h = make_harness(start=False)
    h.bundle.profile.autonomy.adaptive_targeting = True
    h.ctrl.memory.add("encounter", "rat", 10, 10, samples=10)
    h.ctrl.planner.encounters = h.ctrl.memory.stats("encounter")
    assert 0 < h.ctrl.planner.target_bonus("rat") <= 20
    assert h.ctrl.planner.target_bonus("unknown") == 0


def test_mana_reserve_blocks_attacks_but_not_emergency_healing():
    h = make_harness()
    assert run_until_state(h, "CACAR", 120)
    h.bundle.profile.autonomy.emergency_mana_reserve = 10000
    h.world.mana = 100
    h.step()
    assert not any(c.source == "combate" and c.kind == Kind.PRESS_KEY
                   for c, o in h.ctrl.arbiter.last_results if o == Outcome.SENT)
    h.world.hp = h.world.hp_max * .25
    h.run(3)
    assert h.ctrl.healing.uses


def test_astar_avoids_obstacle_and_unknown_tiles_and_respects_budget():
    known = [(x, y, 7) for x in range(4) for y in range(3)]
    start, goal = Position(0, 1, 7), Position(3, 1, 7)
    obstacle = Position(1, 1, 7)
    path = find_path(start, goal, known, [obstacle])
    assert path[0] == start and path[-1] == goal and obstacle not in path
    assert all(tuple(p.to_dict()) in known for p in path)
    assert find_path(start, Position(20, 20, 7), known) is None
    assert find_path(start, goal, known, max_nodes=1) is None
    assert find_path(start, Position(3, 1, 8), known) is None


def test_route_runner_uses_known_map_detour():
    h = make_harness(start=False)
    h.world.pos = Position(1, 1, 7)
    update(h, 1)
    h.bundle.profile.navigation.known_tiles = [(x, y, 7) for x in range(1, 5) for y in range(1, 4)]
    h.ctrl.ctx.snap.extra["blocked_tiles"] = [[2, 1, 7]]
    route = Route(name="detour", waypoints=[Waypoint(type="walk", pos=[4, 1, 7])])
    cmd = RouteRunner(h.ctrl.ctx, route).tick()
    assert cmd.kind == Kind.STEP and cmd.payload == {"dx": 0, "dy": 1}


def test_failure_diagnosis_distinguishes_focus_mana_and_uncertain_transaction():
    h = make_harness(start=False)
    snap = update(h, 1)
    snap.mana = Obs(0, 1, 1)
    c = Command(Kind.PRESS_KEY, Priority.HEAL, "cura", "test", payload={"key": "F1"})
    args = (h.bundle.profile, h.bundle.server)
    assert diagnose(c, Outcome.FAILED, snap, args)["category"] == "mana"
    assert diagnose(c, Outcome.BLOCKED_FOCUS, snap, args)["category"] == "focus"
    c.kind = Kind.TRADE_BUY
    assert diagnose(c, Outcome.ERROR, snap, args)["category"] == "uncertain_transaction"


def test_transaction_exception_is_not_automatically_repeated():
    h = make_harness(start=False)
    update(h, 1)
    cmd = Command(Kind.TRADE_BUY, Priority.TRADE, "trade", "test")
    proc = send(h.ctrl.ctx, cmd, retries=3)
    assert next(proc) is cmd
    cmd.on_result(cmd, Outcome.ERROR)
    with pytest.raises(ProcFail, match="incerto") as exc:
        next(proc)
    assert exc.value.critical


def test_financial_dialogue_is_not_retyped_after_uncertain_error():
    h=make_harness(start=False); update(h,1)
    cmd=Command(Kind.SAY,Priority.TRADE,"npc","test",payload={"text":"buy 10 potion"},non_idempotent=True)
    proc=send(h.ctrl.ctx,cmd,retries=3)
    next(proc); cmd.on_result(cmd,Outcome.ERROR)
    with pytest.raises(ProcFail) as exc: next(proc)
    assert exc.value.critical


def test_deposit_does_not_reduce_measured_wealth():
    h=make_harness(start=False)
    update(h,1,{"gema_sim":1})
    before=h.ctrl.metrics.wealth()
    h.world.inventory["gema_sim"]=0
    h.ctrl.metrics.deposited_value+=h.ctrl.ctx.item_value("gema_sim")
    update(h,2)
    assert h.ctrl.metrics.wealth()==before


def test_recording_roundtrip_and_replay_has_no_physical_input(tmp_path):
    h = make_harness()
    recorder = FrameRecorder(tmp_path, limit=4)
    for _ in range(20):
        h.step(); recorder.record(h.ctrl)
    rows = [json.loads(line) for line in recorder.path.read_text().splitlines()]
    assert len(rows) == 4
    restored = snapshot_from_dict(rows[-1]["snapshot"])
    assert restored.position.value == Position.of(rows[-1]["snapshot"]["position"]["value"])
    result = replay(recorder.path, h.bundle)
    assert result["frames"] == 4 and result["physical_input"] is False


def test_npc_greeting_timeout_is_recovered_once_then_continues():
    h = make_harness()
    h.world.inject("npc_silent")
    h.run(30,until=lambda h:bool(h.log.find("reaproximando")))
    assert h.log.find("reaproximando")
    h.world.clear_fault("npc_silent")
    assert run_until_state(h,"CACAR",120)


def test_permanently_silent_npc_has_bounded_recovery():
    h = make_harness()
    h.world.inject("npc_silent")
    h.run(100,until=lambda h:h.ctrl.state.value=="PAUSADO")
    assert h.ctrl.state.value=="PAUSADO"
    assert len(h.log.find("reaproximando")) == h.bundle.profile.autonomy.npc_recovery_attempts


def test_inventory_becoming_unknown_pauses_cycle_without_using_potions():
    h = make_harness()
    assert run_until_state(h,"CACAR",120)
    original = h.perception.read
    def invalid_inventory():
        s=original(); s.supplies=Obs.unknown(s.ts); return s
    h.perception.read = invalid_inventory
    h.world.hp=100
    before=len(h.input.sent)
    h.step()
    assert h.ctrl.state.value=="PAUSADO" and len(h.input.sent)==before


@pytest.mark.parametrize("slots,items", [
    ([{"index": 0, "item": "gold", "count": 3}], [["gold", 4]]),
    ([{"index": 0, "item": "gold", "count": 3}, {"index": 0, "item": "gold", "count": 1}], []),
    ([{"index": 3, "item": "gold", "count": 1}], []),
])
def test_json_rejects_inconsistent_slots(slots, items):
    with pytest.raises(ValueError):
        StateFrame.model_validate({"wall_ts": 1, "open_containers": [
            {"ref": "backpack", "kind": "backpack", "capacity_slots": 2, "slots": slots, "items": items}]})
