import copy
import json
import sqlite3

import pytest

from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.eventlog import EventLog
from autobot.core.memory import SessionMemory, profile_scope
from autobot.core.types import Creature, Obs

from .conftest import make_harness, run_until_state
from .test_autonomy import update


def test_more_than_ten_thousand_messages_keep_absolute_cursor_and_fresh_npc_reply():
    h = make_harness(start=False)
    ctx = h.ctrl.ctx
    ctx.record_messages([f"antiga {i}" for i in range(10500)])
    assert len(ctx.messages) == 10000 and ctx.message_cursor == 10500
    assert ctx.messages[0][1] == "antiga 500"
    h.start()
    assert run_until_state(h, "CACAR", 180), h.ctrl.reason
    assert ctx.message_cursor > 10500 and len(ctx.messages) == 10000


def test_message_history_limit_and_context_identity_are_independent():
    h = make_harness(start=False)
    original = profile_scope(h.bundle, "sim")
    h.bundle.profile.autonomy.message_history_limit = 20000
    h.bundle.profile.autonomy.log_retention_events = 200000
    assert profile_scope(h.bundle, "sim") == original
    assert profile_scope(h.bundle, "real") != original
    h.bundle.profile.vitals.hp_emergency_pct += 1
    assert profile_scope(h.bundle, "sim") != original


def test_logs_persist_more_than_memory_and_paginate_without_duplicates(tmp_path):
    path = tmp_path / "events.jsonl"
    log = EventLog(path, memory=100, retention=2000)
    for i in range(1205):
        log.emit(i, "mensagem", f"evento {i}")
    page = log.query(limit=500)
    assert len(page["events"]) == 500 and page["stored"] == 1205
    last = page["next_before"]
    log.emit(1206, "mensagem", "novo durante paginação")
    older = log.query(limit=500, before=last)
    assert not {r["id"] for r in page["events"]} & {r["id"] for r in older["events"]}
    assert older["events"][0]["msg"] == "evento 704"
    log.close()
    reopened = EventLog(path)
    assert reopened.query(text="evento 0")["events"][0]["t"] == 0
    assert reopened.query()["stored"] == 1206
    reopened.close()


def test_log_filters_are_literal_and_profiles_isolated(tmp_path):
    path = tmp_path / "shared.sqlite3"
    a = EventLog(db_path=path, scope="A")
    a.emit(1, "loot", "item ' OR 1=1 --", level="aviso")
    a.emit(2, "comando", "comando comum")
    a.close()
    b = EventLog(db_path=path, scope="B")
    b.emit(3, "loot", "outro personagem")
    assert len(b.query()["events"]) == 1
    b.close()
    a = EventLog(db_path=path, scope="A")
    assert len(a.query(category="loot", level="aviso", text="' OR 1=1 --")["events"]) == 1
    assert not a.query(category="loot", level="critico")["events"]
    assert not a.query(current_session=True)["events"]
    a.close()


def test_retention_rotation_and_critical_commit(tmp_path):
    path = tmp_path / "rotating.jsonl"
    log = EventLog(path, retention=10, rotate_bytes=1000, backups=2)
    for i in range(30):
        log.emit(i, "mensagem", "á" * 150)
    log.emit(31, "alerta", "falha crítica", level="critico")
    assert log.query()["stored"] == 10
    assert len(list(tmp_path.glob("rotating.jsonl*"))) == 3
    assert max(p.stat().st_size for p in tmp_path.glob("rotating.jsonl*")) <= 1000
    reader = sqlite3.connect(path.with_suffix(".sqlite3"))
    assert reader.execute("SELECT count(*) FROM events WHERE level='critico'").fetchone()[0] == 1
    reader.close()
    log.close()


def test_redaction_applies_to_text_nested_data_and_export(tmp_path):
    log = EventLog(tmp_path / "redact.jsonl")
    log.emit(1, "mensagem", "email pessoa@example.test token=abc123", nested={"password": "test-secret", "text": "senha=valor"})
    serialized = json.dumps(log.query(), ensure_ascii=False)
    assert "pessoa@" not in serialized and "abc123" not in serialized
    assert "test-secret" not in serialized and "senha=valor" not in serialized
    log.close()
    assert "abc123" not in (tmp_path / "redact.jsonl").read_text()


def outcome(h, key="F5", success=True, verify=True, observe=False):
    fb = h.ctrl.feedback
    cmd = Command(Kind.PRESS_KEY, Priority.COMBAT, "combate", "teste",
        payload={"key": key}, verify=(lambda b,c: True) if verify else None)
    fb.observe([(cmd, Outcome.SENT)], observe=observe)
    h.clock.t += .2
    update(h, h.clock.t)
    fb.observe([(cmd, Outcome.CONFIRMED if success else Outcome.FAILED)], observe=observe)
    return cmd


def test_feedback_uses_only_executed_verified_results_and_deduplicates():
    h = make_harness(start=False)
    update(h, 0)
    fb = h.ctrl.feedback
    cmd = outcome(h)
    fb.observe([(cmd, Outcome.CONFIRMED)])
    outcome(h, success=False)
    outcome(h, verify=False)
    outcome(h, observe=True)
    data = fb.report()
    row = data["actions"][0]
    assert row["samples"] == 2 and row["confirmed"] == 1 and row["failed"] == 1
    assert data["unverified"]["combate:press_key:F5"] == 1


def test_feedback_does_not_learn_from_inconsistent_perception():
    h = make_harness(start=False)
    update(h, 0)
    fb = h.ctrl.feedback
    cmd = Command(Kind.ATTACK, Priority.COMBAT, "combate", "teste", verify=lambda b,c: True)
    fb.observe([(cmd, Outcome.SENT)])
    h.world.inject("perception_unknown")
    update(h, 1)
    fb.observe([(cmd, Outcome.CONFIRMED)])
    assert fb.report()["actions"] == []


def test_feedback_persists_and_stays_within_same_profile(tmp_path):
    path = tmp_path / "memory.sqlite3"
    h = make_harness(start=False)
    memory = SessionMemory(path, "A")
    h.ctrl.feedback.memory = memory
    update(h, 0)
    outcome(h)
    h.ctrl.feedback.flush()
    memory.review({"xp_per_hour": 100}, limit=2)
    memory.review({"xp_per_hour": 200}, limit=2)
    memory.review({"xp_per_hour": 300}, limit=2)
    memory.close()
    a, b = SessionMemory(path, "A"), SessionMemory(path, "B")
    assert a.stats("action")["combate:press_key:F5"]["amount"] == 1
    assert [r["xp_per_hour"] for r in a.recent_reviews()] == [300, 200]
    assert not b.stats("action") and not b.recent_reviews()
    a.close(); b.close()


def test_attack_ranking_learns_but_never_overrides_eligibility_or_healing():
    h = make_harness(start=False)
    update(h, 0)
    p = h.bundle.profile
    alternative = copy.deepcopy(p.attacks[0])
    alternative.name, alternative.hotkey = "alternativa", "F9"
    p.attacks.append(alternative)
    for _ in range(5):
        outcome(h, success=False)
        outcome(h, key="F9", success=True)
    assert -20 <= h.ctrl.feedback.attack_bonus(p.attacks[0]) < 0
    assert 0 < h.ctrl.feedback.attack_bonus(alternative) <= 20
    s = update(h, h.clock.now())
    c = Creature("alvo", "rato_sim", False, 100, h.world.pos.offset(1, 0), True)
    s.creatures, s.target = Obs([c], 1, h.clock.now()), Obs(c.ref, 1, h.clock.now())
    h.ctrl.combat.target_ref = c.ref
    proposed = h.ctrl.combat.propose()
    assert next(cmd for cmd in proposed if cmd.kind == Kind.PRESS_KEY).payload["key"] == "F9"
    alternative.min_mana = 10000
    proposed = h.ctrl.combat.propose()
    assert next(cmd for cmd in proposed if cmd.kind == Kind.PRESS_KEY).payload["key"] == "F5"
    p.autonomy.adaptive_attacks = False
    assert h.ctrl.feedback.attack_bonus(alternative) == 0


def test_recent_consumption_anticipates_return_without_lowering_safety_margin():
    h = make_harness(start=False)
    p, planner = h.bundle.profile, h.ctrl.planner
    p.autonomy.learning_min_seconds = 2
    for t, n in ((1, 30), (2, 30), (3, 30), (4, 28), (5, 26)):
        update(h, t, {"pocao_mana_sim": n})
        planner.update("CACAR")
    # Historicamente barato; aumento recente continua prevalecendo.
    planner.history["pocao_mana_sim"] = {"seconds": 10000, "amount": 1}
    assert planner.rates()["pocao_mana_sim"] == pytest.approx(1.25)
    update(h, 400)
    assert not planner.recent_consumption or planner.rates()["pocao_mana_sim"] < 1.25


def test_efficiency_reviews_do_not_train_from_observation_or_unknown_xp():
    h = make_harness()
    h.bundle.profile.autonomy.feedback_interval_s = 10
    h.run(25)
    reviews = h.ctrl.memory.recent_reviews()
    assert reviews and any(r["seconds"] for r in reviews)
    h.ctrl.set_observe(True)
    before = len(reviews)
    h.run(10)
    assert len(h.ctrl.memory.recent_reviews()) == before
