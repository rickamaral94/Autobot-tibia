"""Regressões de sessões prolongadas; nenhum teste usa uma conta real."""
import pytest

from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.controller import State
from autobot.core.proc import ProcFail, ProcRunner, send
from autobot.core.types import Corpse, Creature, Obs, Position
from autobot.modules.combat import Risk
from autobot.modules.trade import _new_messages, npc_say

from .conftest import make_harness, run_until_state


def refresh(h):
    snap = h.perception.read()
    h.ctrl.ctx.update(snap, h.ctrl.validator.check(snap, h.clock.now()))
    return snap


@pytest.mark.parametrize("old_count", [299, 300, 900])
def test_npc_dialogue_after_history_rollover(old_count):
    h = make_harness(start=False)
    h.bundle.profile.autonomy.message_history_limit = 300
    h.ctrl.ctx.record_messages(["mensagem antiga"] * old_count)
    h.start()
    assert run_until_state(h, "CACAR", 180), h.ctrl.reason
    assert h.ctrl.ctx.message_cursor > old_count
    assert len(h.ctrl.ctx.messages) <= 300
    assert h.ctrl.ctx.bb.spent_session > 0


def test_expired_npc_cursor_aborts_without_repeating_transaction():
    h = make_harness(start=False)
    h.bundle.profile.autonomy.message_history_limit = 300
    refresh(h)
    runner = ProcRunner(npc_say(h.ctrl.ctx, "deposit all", transaction=True), "banco")
    cmd = runner.tick()
    assert cmd.kind == Kind.SAY
    h.ctrl.ctx.record_messages(["não é possível identificar a resposta"] * 301)
    with pytest.raises(ProcFail) as exc:
        _new_messages(h.ctrl.ctx, 0)
    assert exc.value.critical and exc.value.code == "npc_history"


@pytest.mark.parametrize("field", ["experience", "level"])
def test_progress_loss_suspends_immediately_and_requires_manual_resume(field):
    h = make_harness()
    h.run(2)
    before = len(h.input.sent)
    setattr(h.world, field, getattr(h.world, field) - 1)
    h.step()
    assert h.ctrl.state == State.PAUSADO
    assert len(h.input.sent) == before
    h.run(5)
    assert h.ctrl.pause_kind == "critico"
    assert h.ctrl.progress_guard.confirmed
    assert len(h.input.sent) == before
    h.ctrl.resume()
    h.run(2)
    assert h.ctrl.state != State.PAUSADO


def test_duplicate_and_untrusted_progress_observations_do_not_confirm_loss():
    h = make_harness(start=False)
    s = refresh(h)
    guard = h.ctrl.progress_guard
    guard.check()
    h.clock.t = 1
    s.experience = Obs(s.experience.value - 1, 1, 1, "teste")
    guard.check()
    for _ in range(10):
        guard.check()
    assert guard.reason and not guard.confirmed
    h.clock.t = 2
    s.experience = Obs(s.experience.value, .1, 2, "teste")
    guard.check()
    assert not guard.confirmed
    s.experience = Obs(guard.peaks["experience"], 1, 2, "teste")
    assert guard.check() is None


def test_critical_hp_starts_flight_and_healing_does_not_cancel_it():
    h = make_harness(scenario_mut=lambda sc: sc.update(spawns=[]), start=False)
    h.world.pos = Position(20, 5, 8)
    h.world.hp = 60
    h.start()
    h.step()
    assert h.ctrl.state == State.EMERGENCIA
    assert h.ctrl.proc.name == "fuga"
    assert any(c.source == "cura" for c in h.input.sent)
    h.world.hp = h.world.hp_max
    h.step()
    assert h.ctrl.state == State.EMERGENCIA
    assert h.ctrl.proc.name == "fuga"
    h.run(100, until=lambda x: x.ctrl.state != State.EMERGENCIA)
    assert h.ctrl.state == State.RECUPERAR, h.ctrl.reason
    assert h.world.in_pz() and not h.world.dead


def test_each_emergency_can_use_its_escape_hotkey():
    h = make_harness(start=False)
    h.ctrl.ctx.bb.flags["escape_used"] = True
    h.ctrl._go(State.EMERGENCIA, "nova emergência")
    assert "escape_used" not in h.ctrl.ctx.bb.flags


def test_low_supplies_return_even_with_defensive_targets():
    h = make_harness()
    assert run_until_state(h, "CACAR", 120)
    h.world.inventory["pocao_mana_sim"] = 1
    h.ctrl.combat.has_targets = lambda **kw: True
    h.step()
    assert h.ctrl.state in (State.VENDER, State.DEPOSITAR, State.REABASTECER)
    assert "suprimento" in h.ctrl.ctx.bb.return_reason


@pytest.mark.parametrize("state", [State.COLETAR, State.IR_PARA_CACA, State.RECUPERAR])
def test_session_deadline_is_honored_during_loot_travel_and_recovery(state):
    h = make_harness()
    h.run(1)
    h.ctrl._go(state, "teste")
    h.bundle.profile.session.max_duration_min = .001
    h.step()
    assert h.ctrl.state == State.DESCANSAR
    assert "duração" in h.ctrl.ctx.bb.end_reason


@pytest.mark.parametrize("flag", [None, False])
def test_area_attack_requires_explicit_player_detection(flag):
    h = make_harness(start=False)
    s = refresh(h)
    if flag is None:
        s.extra.pop("players_detectable", None)
    else:
        s.extra["players_detectable"] = flag
    h.world.mana = 100
    reason = h.ctrl.combat._spell_ok(h.bundle.profile.attacks[1], Risk(), None)
    assert "bloqueado" in reason


def test_attacker_without_position_is_counted_and_invalid_target_is_stopped():
    h = make_harness(start=False)
    s = refresh(h)
    c = Creature("alvo", "dragao_sim", False, 90, None, True)
    s.creatures = Obs([c], 1, h.clock.now(), "teste")
    s.target = Obs(c.ref, 1, h.clock.now(), "teste")
    combat = h.ctrl.combat
    combat.target_ref = c.ref
    risk = combat.assess()
    assert risk.near == 1 and risk.attackers == 1 and risk.avoid == ["dragao_sim"]
    assert [cmd.kind for cmd in combat.propose()] == [Kind.STOP_ATTACK]


def test_arbiter_expires_inactive_keys_but_preserves_pending_and_blocked():
    h = make_harness(start=False)
    s = refresh(h)
    arb = h.ctrl.arbiter
    for i in range(400):
        key = str(i)
        arb._key_last_seen[key] = 0
        arb._failures[key] = 1
    arb._blocked_until["1"] = 1000
    arb._pending["2"] = type("Pending", (), {"cmd": Command(Kind.SAY, Priority.TRADE, "t", "t"),
        "base": s, "deadline": 1000})()
    h.clock.t = 400
    arb.step(s)
    assert set(arb._key_last_seen) == {"1", "2"}
    assert set(arb._failures) == {"1", "2"}


def test_manual_pause_is_not_converted_to_auto_resume_by_transient_xp_drop():
    h = make_harness()
    h.run(1)
    original = h.world.experience
    h.ctrl.pause()
    h.world.experience -= 1
    h.step()
    h.world.experience = original
    h.run(5)
    assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "usuario"


def test_disconnect_during_return_to_rest_is_not_reported_as_successful_logout():
    h = make_harness()
    h.run(1)
    h.ctrl._go(State.DESCANSAR, "retorno ao descanso")
    h.step()
    h.world.inject("disconnect")
    h.step()
    assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "critico"
    assert "desconexão" in h.ctrl.reason


def test_send_preserves_original_callback_and_expected_offline_requires_send():
    h = make_harness(start=False)
    s = refresh(h)
    received = []
    cmd = Command(Kind.LOGOUT, Priority.TRADE, "t", "logout", on_result=lambda c,o: received.append(o))
    runner = ProcRunner(send(h.ctrl.ctx, cmd), "logout")
    h.ctrl.arbiter.observe = True
    h.ctrl.arbiter.propose(runner.tick())
    h.ctrl.arbiter.step(s)
    assert received == [Outcome.OBSERVED_ONLY]
    assert not h.ctrl.ctx.bb.flags.get("expected_offline")


def test_loot_remembers_body_outside_view_and_expires_old_ids():
    h = make_harness(start=False)
    s = refresh(h)
    loot, ctx = h.ctrl.looting, h.ctrl.ctx
    corpse = Corpse("corpo", h.world.pos, 0)
    loot.vanished = [(0, "rato_sim", h.world.pos)]
    s.corpses = Obs([corpse], 1, 0, "teste")
    loot.observe()
    assert loot.kills == 1
    s.corpses = Obs([], 1, 0, "teste")
    loot.observe()
    s.corpses = Obs([corpse], 1, 0, "teste")
    loot.observe()
    assert loot.kills == 1
    h.clock.t = h.world.t = ctx.profile.loot.max_corpse_age_s + 1
    s = refresh(h)
    s.corpses = Obs([corpse], 1, h.clock.t, "teste")
    loot.observe()
    assert not loot.seen and not ctx.bb.loot_queue and loot.kills == 1


def test_moving_character_does_not_open_or_drag_a_corpse():
    h = make_harness(start=False)
    refresh(h)
    corpse = Corpse("corpo", h.world.pos, 0)
    runner = ProcRunner(h.ctrl.looting.loot_corpse(corpse), "loot")
    commands = []
    for i in range(30):
        h.clock.t = h.world.t = i * .2
        h.world.pos = Position(5 + i % 2, 4, 7)
        refresh(h)
        cmd = runner.tick()
        if cmd:
            commands.append(cmd)
        if runner.done:
            break
    assert runner.done and runner.failed and not runner.failed.critical
    assert not any(c.kind in (Kind.USE_AT, Kind.MOVE_ITEM) for c in commands)


def test_insufficient_budget_stops_before_leaving_and_never_raises_limits():
    h = make_harness(profile_mut=lambda p,s: setattr(p.trade, "budget_per_session", 300))
    h.run(180, until=lambda x: x.ctrl.state == State.PAUSADO)
    assert h.ctrl.state == State.PAUSADO and h.ctrl.pause_kind == "critico"
    assert h.ctrl.ctx.bb.spent_session <= 300
    assert h.bundle.profile.trade.budget_per_session == 300
    assert "CACAR" not in h.states_seen and not h.world.dead


def test_return_without_viable_town_task_still_travels_home():
    h = make_harness(scenario_mut=lambda sc: sc.update(spawns=[]), start=False)
    h.world.pos = Position(20, 5, 8)
    h.world.inventory["pocao_vida_sim"] = 0
    h.ctrl.ctx.bb.town_done.update({"vender", "depositar", "reabastecer"})
    h.start()
    h.run(100)
    assert h.ctrl.state == State.ENCERRADO, h.ctrl.reason
    assert h.world.in_pz() and h.world.logged_out
    assert "CACAR" not in h.states_seen
