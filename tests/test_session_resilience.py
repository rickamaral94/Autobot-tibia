import pytest
import threading

from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.controller import State
from autobot.core.memory import profile_scope
from autobot.core.types import ManualClock, Obs, Position
from autobot.runtime import BotRuntime, Watchdog
from autobot.modules.navigation import RouteRunner
from autobot.config.models import Route, Waypoint

from .conftest import make_harness, run_until_state
from .test_autonomy import update


def wait_for_buy(h):
    h.run(60, until=lambda x: any(c.kind == Kind.TRADE_BUY for c in x.input.sent))
    return next(c for c in h.input.sent if c.kind == Kind.TRADE_BUY)


def test_late_purchase_and_perception_loss_do_not_allow_automatic_duplicate():
    h = make_harness(start=False)
    original = h.input.send
    def delayed(cmd, snap):
        latency = h.world.sc["latency"]
        if cmd.kind == Kind.TRADE_BUY:
            h.world.sc["latency"] = [5, 5]
        try:
            return original(cmd, snap)
        finally:
            h.world.sc["latency"] = latency
    h.input.send = delayed
    h.start()
    first = wait_for_buy(h)
    cost = first.payload["count"] * first.payload["unit_price"]
    h.world.inject("perception_garbage"); h.run(.4)
    h.world.clear_fault("perception_garbage"); h.run(12)
    assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "critico"
    assert len([c for c in h.input.sent if c.kind == Kind.TRADE_BUY]) == 1
    assert h.ctrl.ctx.bb.spent_session == cost
    assert h.ctrl.ctx.bb.transaction_interrupted
    # Conferência manual após a entrega permite continuar com o estoque já recebido.
    h.input.send = original
    h.ctrl.resume()
    assert run_until_state(h, "CACAR", 180), h.ctrl.reason
    assert len([c for c in h.input.sent if c.kind == Kind.TRADE_BUY and
                c.payload["item"] == first.payload["item"]]) == 1
    assert h.ctrl.ctx.bb.transaction is None


def test_preempted_unsent_transaction_does_not_reserve_money():
    h = make_harness(start=False); s = update(h, 0)
    cmd = Command(Kind.TRADE_BUY, Priority.TRADE, "comercio", "compra",
        payload={"item": "pocao_vida_sim", "count": 1},
        on_result=lambda c,o: h.ctrl.ctx.track_transaction(c,o,50))
    h.ctrl.arbiter.propose(cmd)
    h.ctrl.arbiter.propose(Command(Kind.PRESS_KEY, Priority.HEAL, "cura", "prioritária", payload={"key": "F1"}))
    results = h.ctrl.arbiter.step(s)
    assert (cmd, Outcome.PREEMPTED) in results
    assert h.ctrl.ctx.bb.transaction is None and h.ctrl.ctx.bb.spent_session == 0


def test_stale_money_after_purchase_keeps_reservation_and_blocks_resume():
    h = make_harness(); first = wait_for_buy(h)
    read = h.perception.read
    def stale():
        s = read(); s.money = Obs(s.money.value, 1, s.ts - 10, "teste"); return s
    h.perception.read = stale
    h.run(6)
    assert h.ctrl.state == State.PAUSADO
    assert h.ctrl.ctx.bb.spent_session == first.payload["count"] * first.payload["unit_price"]
    with pytest.raises(ValueError, match="saldo"):
        h.ctrl.resume()


def test_confirmed_loot_is_counted_even_when_combat_interrupts_the_procedure():
    h = make_harness(scenario_mut=lambda sc: sc.update(spawns=[]), start=False)
    h.world.pos = Position(20, 5, 8)
    h.world.add_creature("rato_sim", [20, 5, 8])
    creature = next(iter(h.world.creatures.values()))
    update(h, 0); h.ctrl.looting.observe()
    h.world._kill(creature)
    corpse = next(iter(h.world.corpses.values())); corpse.items = {"gold": 7}
    h.world.sc["creature_types"]["rato_sim"]["loot"] = []
    original = h.input.send
    def delayed(cmd, snap):
        latency = h.world.sc["latency"]
        if cmd.kind == Kind.MOVE_ITEM:
            h.world.sc["latency"] = [.4, .4]
        try:
            return original(cmd, snap)
        finally:
            h.world.sc["latency"] = latency
    h.input.send = delayed; h.start()
    h.run(30, until=lambda x: any(c.kind == Kind.MOVE_ITEM for c in x.input.sent))
    assert any(c.kind == Kind.MOVE_ITEM for c in h.input.sent)
    h.world.add_creature("rato_sim", [21, 5, 8])
    h.run(3)
    assert len([c for c in h.input.sent if c.kind == Kind.MOVE_ITEM and
                c.payload["src"] == "corpse:" + corpse.id]) == 1
    assert h.ctrl.looting.picked["gold"] == 7
    assert not h.ctrl.ctx.bb.interrupted_mutations and not h.ctrl.ctx.bb.transaction_interrupted
    assert h.ctrl.state != State.PAUSADO


def test_repeated_emergency_returns_are_bounded_and_end_in_safety():
    h = make_harness(scenario_mut=lambda sc: sc.update(spawns=[]))
    h.bundle.profile.session.max_duration_min = 60
    h.world.add_creature("dragao_sim", [28, 5, 8])
    h.run(1000)
    assert h.ctrl.state == State.ENCERRADO and h.world.logged_out and not h.world.dead
    assert h.ctrl.metrics.emergencies == h.bundle.profile.autonomy.max_emergencies_per_window
    assert "emergências repetidas" in h.ctrl.ctx.bb.end_reason
    assert h.world.t < 600 and h.world.stats.kills == 0


def test_cooldown_holds_reentry_while_recovered_in_safe_zone():
    h = make_harness(start=False); h.start(); update(h, 1)
    h.ctrl._go(State.RECUPERAR, "após fuga"); h.ctrl.reentry_after = 30
    h.ctrl._h_recuperar()
    assert h.ctrl.state == State.RECUPERAR
    update(h, 31); h.ctrl._h_recuperar()
    assert h.ctrl.state == State.PREPARAR


def test_start_cannot_reset_session_clock_or_progress_guard():
    h = make_harness(); h.run(1)
    start, guard = h.ctrl.ctx.session_start, h.ctrl.progress_guard
    h.ctrl.start(); h.run(1); h.ctrl.pause(); h.run(1); h.ctrl.start()
    assert h.ctrl.ctx.session_start == start and h.ctrl.progress_guard is guard
    h.ctrl.stop()
    with pytest.raises(ValueError, match="Reiniciar"):
        h.ctrl.start()


def test_watchdog_is_latched_and_cannot_be_bypassed_by_start_or_enable():
    h = make_harness(); h.run(1)
    clock = ManualClock(); watchdog = Watchdog(h.ctrl, clock, timeout=1)
    clock.advance(2); assert watchdog.check()
    h.step()
    assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "critico"
    for fn in (h.ctrl.start, h.ctrl.resume, h.ctrl.arbiter.enable):
        with pytest.raises(ValueError, match="[Rr]eini"):
            fn()


def test_runtime_exception_is_visible_and_requires_rebuild():
    h = make_harness()
    def broken():
        raise ValueError("falha de percepção de teste")
    h.perception.read = broken
    rt = BotRuntime(h.ctrl)
    rt.start(); rt._thread.join(timeout=3)
    try:
        assert rt.error and h.ctrl.arbiter.latched_reason
        assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "critico"
        with pytest.raises(ValueError, match="Reiniciar"):
            rt.call(h.ctrl.start)
    finally:
        rt.shutdown()


def test_emergency_cancels_without_waiting_for_hung_capture():
    h = make_harness()
    entered, release, stopped = threading.Event(), threading.Event(), threading.Event()
    read = h.perception.read
    def blocked():
        entered.set()
        assert release.wait(5)
        return read()
    h.perception.read = blocked
    rt = BotRuntime(h.ctrl)
    rt.start()
    try:
        assert entered.wait(2)
        sent = len(h.input.sent)
        def stop():
            h.ctrl.emergency_stop("captura bloqueada")
            stopped.set()
        worker = threading.Thread(target=stop, daemon=True); worker.start()
        assert stopped.wait(1), "emergência esperou a captura"
        assert h.ctrl.arbiter.disabled_reason
        release.set(); worker.join(2)
        rt.shutdown()
        assert h.ctrl.state == State.ENCERRADO and len(h.input.sent) == sent
    finally:
        release.set(); rt.shutdown()


def test_route_cache_avoids_per_frame_queries_and_refreshes_after_new_measurement():
    h = make_harness(start=False); planner = h.ctrl.planner
    calls = []
    stats = h.ctrl.memory.stats
    def counted(category):
        calls.append(category); return stats(category)
    h.ctrl.memory.stats = counted
    for _ in range(1000):
        planner.return_seconds()
    assert calls == ["route"]
    route = h.bundle.routes["to_town"].name
    h.ctrl.memory.add("route", route, 1, 500)
    assert planner.return_seconds() >= 625
    assert calls == ["route", "route"]
    h.clock.advance(5); planner.return_seconds()
    assert len(calls) == 3


def test_changing_route_content_invalidates_learning_context():
    h = make_harness(start=False)
    original = profile_scope(h.bundle, "sim")
    h.bundle.routes["to_town"].waypoints[0].tolerance += 1
    assert profile_scope(h.bundle, "sim") != original


def test_temporary_walks_do_not_pollute_persisted_route_statistics():
    h = make_harness(start=False); update(h, 0)
    pos = h.world.pos
    route = Route(name=h.bundle.routes["to_town"].name,
                  waypoints=[Waypoint(type="walk", pos=[pos.x,pos.y,pos.z])])
    runner = RouteRunner(h.ctrl.ctx, route); runner.tick()
    assert runner.status == "done" and not h.ctrl.memory.stats("route")
