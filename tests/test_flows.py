"""Testes de fluxos críticos no simulador (sem acessar nenhuma conta real)."""
from autobot.core.types import Position
from autobot.modules.navigation import RouteRecorder
from autobot.modules.trade import plan_purchase

from .conftest import make_harness, run_until_state


def sent(h, source=None, kind=None, state=None):
    return [s for s in h.sent_log if (source is None or s[2] == source)
            and (kind is None or s[3] == kind) and (state is None or s[1] == state)]


# ------------------------------------------------------------ ciclo completo
def test_full_cycle_reaches_all_phases_and_ends_safely():
    def guaranteed_deposit_loot(sc):
        # O fluxo de depósito deve ser coberto sem depender de um drop raro do RNG.
        sc["creature_types"]["rato_sim"]["loot"].append(["gema_sim", 1.0, 1])
    h = make_harness(seed=1, scenario_mut=guaranteed_deposit_loot)
    h.run(25 * 60 + 300)
    seen = set(h.states_seen)
    for st in ("PREPARAR", "REABASTECER", "IR_PARA_CACA", "CACAR", "COLETAR", "VENDER",
               "DEPOSITAR", "DESCANSAR", "ENCERRADO"):
        assert st in seen, f"estado {st} não visitado: {h.states_seen}"
    w = h.world
    assert not w.dead
    assert w.stats.pvp_incidents == 0
    assert w.logged_out
    assert w.inventory.get("anel_missao_sim") == 1      # item de missão preservado
    assert w.inventory.get("espada_sim") == 1           # equipamento preservado
    assert w.depot.get("gema_sim", 0) > 0               # depositou
    assert not sent(h, kind="move_item") or all(s[4]["dst"] != "ground" for s in sent(h, kind="move_item"))
    m = h.ctrl.metrics.per_hour()
    assert m["exp_por_hora"] > 0 and m["lucro_liquido"] is not None
    # exaustão no cliente simulado deve ser rara: cooldowns respeitados
    assert w.stats.exhausted <= 0.05 * sum(w.stats.keys_pressed.values())


# ------------------------------------------------------ cura x loot / cooldown
def test_heal_preempts_loot_and_loot_resumes():
    h = make_harness(seed=1)
    assert run_until_state(h, "COLETAR", 300)
    h.world.hp = 150                      # 50%: abaixo da cura leve (75%), acima da emergência
    n_before = len(sent(h, source="loot"))
    h.run(15, until=lambda x: x.ctrl.state.value != "COLETAR")
    heals = [s for s in sent(h, source="cura") if s[0] >= h.world.t - 15]
    assert heals, "cura não foi enviada durante a coleta"
    assert len(sent(h, source="loot")) > n_before, "loot não prosseguiu após a cura"


def test_emergency_uses_emergency_rules_first():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.hp = 90                       # 30% <= 35% emergência
    h.world.mana = 100
    t0 = h.world.t
    h.run(3)
    first = [s for s in sent(h, source="cura") if s[0] > t0][0]
    assert first[4]["key"] in ("F2", "F3")    # cura forte ou poção de vida
    assert "EMERGENCIA" in h.states_seen


def test_no_redundant_heal_when_one_is_pending():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.sc["hotkeys"]["F1"]["amount"] = 0     # cura leve "sem efeito" visível em vida
    h.world.hp = 200                              # 66%: só regra normal
    t0 = h.world.t
    h.run(1.0)
    heals = [s for s in sent(h, source="cura") if s[0] > t0]
    assert len(heals) <= 1


def test_missing_potion_is_detected():
    def mut(sc):
        sc["character"]["inventory"]["pocao_vida_sim"] = 0
    h = make_harness(scenario_mut=mut, start=False)
    h.world.pos = Position(20, 5, 8)
    h.world.mana = 0
    h.ctrl.start()
    h.world.hp = 120
    h.run(2)
    assert "pocao_vida_sim" in h.ctrl.ctx.bb.missing_supplies
    assert not [s for s in sent(h, source="cura") if s[4]["key"] == "F3"]


# ----------------------------------------------------------- inventário cheio
def test_inventory_full_returns_and_never_discards_protected():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.cap_max = h.world.weight() + 55          # pouca capacidade livre
    h.run(400, until=lambda x: x.ctrl.state.value in ("VENDER", "REABASTECER", "DEPOSITAR"))
    assert h.ctrl.state.value in ("VENDER", "REABASTECER", "DEPOSITAR")
    assert "capacidade" in (h.ctrl.ctx.bb.return_reason or "")
    assert all(s[4].get("dst") != "ground" for s in sent(h, kind="move_item"))
    assert h.world.inventory.get("anel_missao_sim") == 1


# ------------------------------------------------------------- rota bloqueada
def test_blocked_route_pauses_after_limited_recovery():
    h = make_harness(start=False)
    h.world.inject("blocked_tiles", tiles=[[11, 3, 7]])   # única passagem da cidade
    h.ctrl.start()
    h.run(400, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert h.ctrl.state.value == "PAUSADO"
    assert h.ctrl.pause_kind == "critico"
    assert "rota" in h.ctrl.reason
    steps = sent(h, kind="step")
    assert len(steps) <= 3 * 3            # recuperação limitada (3 tentativas x 3 retomadas)
    n = len(h.input.sent)
    h.run(60)
    assert len(h.input.sent) == n         # nada enviado enquanto pausado


# --------------------------------------------------------- leitura incorreta
def test_inconsistent_reading_suspends_and_recovers():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.inject("perception_garbage")
    h.run(2)
    assert h.ctrl.state.value == "PAUSADO" and h.ctrl.pause_kind == "percepcao"
    n = len(h.input.sent)
    h.run(10)
    assert len(h.input.sent) == n
    h.world.clear_fault("perception_garbage")
    h.run(5)
    assert h.ctrl.state.value not in ("PAUSADO",)
    assert any("percepção estável" in r[3] for r in h.ctrl.history)


def test_unknown_vitals_never_trigger_heal():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.inject("perception_unknown")
    h.world.hp = 100
    t0 = h.world.t
    h.run(3)
    assert not [s for s in sent(h, source="cura") if s[0] > t0]
    assert h.ctrl.state.value == "PAUSADO"


def test_frozen_image_pauses():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.inject("perception_stale")
    h.run(3)
    assert h.ctrl.state.value == "PAUSADO"


# ---------------------------------------------------------------- desconexão
def test_disconnect_pauses_and_does_not_auto_resume():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world.inject("disconnect")
    h.run(2)
    assert h.ctrl.state.value == "PAUSADO" and h.ctrl.pause_kind == "critico"
    h.world.clear_fault("disconnect")
    h.run(30)
    assert h.ctrl.state.value == "PAUSADO"      # exige retomada manual


def test_death_ends_session_and_disables_execution():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.world._hurt_player(10_000)
    h.run(1)
    assert h.ctrl.state.value == "ENCERRADO"
    assert h.ctrl.arbiter.disabled_reason


# ---------------------------------------------------- transações e NPC
def test_incomplete_transaction_is_detected():
    h = make_harness(start=False)
    h.world.inject("trade_partial")
    h.ctrl.start()
    h.run(60, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert h.ctrl.state.value == "PAUSADO"
    assert "transação incompleta" in h.ctrl.reason
    assert any("incompleta" in a["msg"] for a in h.log.alerts())


def test_no_delivery_transaction_is_detected():
    h = make_harness(start=False)
    h.world.inject("trade_no_delivery")
    h.ctrl.start()
    h.run(60, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert "transação incompleta" in h.ctrl.reason


def test_price_change_blocks_purchase():
    h = make_harness(start=False)
    h.world.inject("price_increase", factor=1.5)
    money = h.world.money
    h.ctrl.start()
    h.run(60, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert h.world.money == money                 # nada comprado
    assert any("difere do configurado" in a["msg"] for a in h.log.alerts())
    assert "suprimentos insuficientes" in h.ctrl.reason


def test_unexpected_npc_reply_aborts():
    h = make_harness(start=False)
    h.world.inject("npc_weird")
    h.ctrl.start()
    h.run(60, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert h.ctrl.state.value == "PAUSADO"
    assert any("inesperada" in a["msg"] or "inesperada" in str(r) for a in h.log.alerts()
               for r in h.ctrl.history)


def test_silent_npc_aborts():
    h = make_harness(start=False)
    h.world.inject("npc_silent")
    h.ctrl.start()
    h.run(60, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert h.ctrl.state.value == "PAUSADO"


def test_purchase_plan_respects_budget_money_and_capacity():
    def mut(p, s):
        p.trade.budget_per_operation = 600
    h = make_harness(profile_mut=mut, start=False)
    h.ctrl.started = True
    h.step()
    plan, notes = plan_purchase(h.ctrl.ctx)
    assert sum(q * pr for _i, q, pr in plan) <= 600
    assert any("limite" in n for n in notes)


# ------------------------------------------------------- foco / observação
def test_unfocused_window_sends_nothing():
    h = make_harness(start=False)
    h.world.inject("unfocused")
    h.ctrl.start()
    h.run(10)
    assert h.input.sent == []
    assert h.log.find("sem foco")


def test_observation_mode_only_logs():
    h = make_harness(observe=True)
    h.run(10)
    assert h.input.sent == []
    assert h.log.recent(category="observacao")


def test_emergency_stop_is_immediate():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    h.ctrl.emergency_stop()
    n = len(h.input.sent)
    h.world.hp = 50
    h.run(5)
    assert len(h.input.sent) == n
    assert h.ctrl.state.value == "ENCERRADO"


# ---------------------------------------------------- segurança em combate
def test_area_attack_never_hits_players():
    def mut(sc):
        sc["players"] = [{"name": "Outro Jogador", "pos": [16, 5, 8], "wander": True},
                         {"name": "Mais Um", "pos": [22, 6, 8], "wander": True}]
        sc["character"]["mana_max"] = 400
        sc["character"]["mana"] = 400
    h = make_harness(scenario_mut=mut, seed=4)
    h.run(8 * 60)
    assert h.world.stats.pvp_incidents == 0


def test_area_attack_used_when_safe():
    def mut(sc):
        sc["character"]["mana_max"] = 400
        sc["character"]["mana"] = 400
        sc["character"]["melee"] = [0, 1]
        sc["spawns"] = [{"type": "troll_sim", "pos": [27, 6, 8], "respawn": 5},
                        {"type": "troll_sim", "pos": [28, 7, 8], "respawn": 5}]
    h = make_harness(scenario_mut=mut, seed=2)
    h.run(4 * 60)
    assert h.world.stats.keys_pressed.get("F6", 0) > 0


def test_avoid_creature_triggers_emergency_and_flight():
    h = make_harness(seed=1)
    assert run_until_state(h, "CACAR", 120)
    p = h.world.pos
    h.world.add_creature("dragao_sim", [min(37, p.x + 3), p.y, p.z])
    h.run(90, until=lambda x: x.world.pos.z == 7)
    assert "EMERGENCIA" in h.states_seen
    assert h.world.pos.z == 7 and not h.world.dead


def test_targets_in_danger_zone_are_ignored():
    def mut(sc):
        sc["spawns"] = [{"type": "rato_sim", "pos": [4, 2, 8], "respawn": 999}]
        sc["creature_types"]["rato_sim"]["speed"] = 999   # não se move
        sc["aggro_range"] = 0
    h = make_harness(scenario_mut=mut, start=False)
    h.world.pos = Position(9, 4, 8)
    h.ctrl.start()
    h.run(30)
    assert not sent(h, kind="attack")
    assert not h.world.tile(h.world.pos) == "~"


# ------------------------------------------------- recuperação / treino
def test_no_regeneration_is_not_assumed():
    def mut(sc):
        sc["character"]["inventory"]["comida_sim"] = 0
        sc["character"]["hp"] = 120
    def pmut(p, s):
        p.supplies["comida_sim"].buy = False
        p.supplies["comida_sim"].min_to_leave = 0
        p.supplies["comida_sim"].desired = 0
    h = make_harness(scenario_mut=mut, profile_mut=pmut)
    h.run(120, until=lambda x: x.ctrl.state.value == "PAUSADO")
    assert "RECUPERAR" in h.states_seen
    assert h.ctrl.state.value == "PAUSADO" and "recuperação" in h.ctrl.reason


def test_training_mana_profile_progresses_and_stops_on_danger():
    def pmut(p, s):
        p.training.enabled = True
        p.training.mode = "mana"
        p.training.min_mana_pct = 60
        p.training.max_minutes = 10
        p.locations.training = [20, 4, 7]
    def mut(sc):
        sc["character"]["pos"] = [20, 4, 7]
        sc["character"]["food_seconds"] = 3000
    h = make_harness(profile_mut=pmut, scenario_mut=mut)
    h.run(150)
    assert "TREINAR" in h.states_seen
    assert h.world.stats.keys_pressed.get("F8", 0) >= 3
    assert h.ctrl.training.progress()["usos"] >= 3
    h.world.add_creature("rato_sim", [24, 4, 7])
    h.run(3)
    assert h.ctrl.state.value in ("PAUSADO", "EMERGENCIA")
    assert "criatura" in h.ctrl.reason or h.ctrl.state.value == "EMERGENCIA"


# ---------------------------------------------------------------- watchdog
def test_watchdog_disables_execution_when_loop_stalls():
    from autobot.runtime import Watchdog
    from autobot.core.types import ManualClock
    h = make_harness(start=True)
    clock = ManualClock(0)
    wd = Watchdog(h.ctrl, clock=clock, timeout=5)
    wd.heartbeat()
    clock.advance(3)
    assert not wd.check()
    clock.advance(3)
    assert wd.check()
    assert h.ctrl.arbiter.disabled_reason and "watchdog" in h.ctrl.arbiter.disabled_reason


# -------------------------------------------------------------- gravador
def test_route_recorder_records_walk_and_floor_change():
    r = RouteRecorder("teste", min_step=3)
    for p in [Position(1, 1, 7), Position(2, 1, 7), Position(4, 1, 7), Position(5, 1, 7),
              Position(5, 2, 8), Position(9, 2, 8)]:
        r.observe(p)
    types = [w["type"] for w in r.waypoints]
    assert types == ["walk", "walk", "floor_change", "walk", "walk"]
    assert r.waypoints[2]["expect_z"] == 8


def test_suggestions_do_not_change_profile():
    import copy
    h = make_harness(seed=2)
    before = copy.deepcopy(h.bundle.profile.model_dump())
    h.run(10 * 60)
    h.ctrl.metrics.suggestions()
    assert h.bundle.profile.model_dump() == before


# ------------------------------------------------------- banco / distância
def test_gold_deposit_via_bank_dialogue():
    def pmut(p, s):
        p.trade.deposit_gold = True
        p.trade.keep_gold = 0
        p.loot.deposit = ["gema_sim"]
    def mut(sc):
        sc["character"]["inventory"]["gema_sim"] = 2
        sc["character"]["inventory"].update({"pocao_vida_sim": 25, "pocao_mana_sim": 15, "comida_sim": 4})
    h = make_harness(profile_mut=pmut, scenario_mut=mut)
    money = h.world.money
    h.run(120, until=lambda x: x.ctrl.state.value == "IR_PARA_CACA")
    assert h.world.depot.get("gema_sim") == 2
    assert h.world.bank == money and h.world.money == 0


def test_distance_stance_keeps_distance():
    def pmut(p, s):
        p.targeting.stance = "distance"
        p.targeting.keep_distance = 3
        p.attacks[0].range = 4
        p.attacks[0].min_mana = 20
    def mut(sc):
        sc["hotkeys"]["F5"]["range"] = 4
        sc["character"]["mana_max"] = 1000
        sc["character"]["mana"] = 1000
        sc["spawns"] = [{"type": "troll_sim", "pos": [20, 5, 8], "respawn": 999}]
        sc["creature_types"]["troll_sim"]["speed"] = 999
    h = make_harness(profile_mut=pmut, scenario_mut=mut, start=False)
    h.world.pos = Position(15, 5, 8)
    h.ctrl.start()
    dists = []
    def track(x):
        for c in x.world.creatures.values():
            if not c.is_player:
                dists.append(c.pos.dist(x.world.pos))
        return x.world.stats.kills > 0
    h.run(60, until=track)
    assert h.world.stats.kills == 1
    assert min(dists) >= 2      # nunca encostou no alvo


def test_maintenance_mode_heals_without_position():
    def pmut(p, s):
        p.session.mode = "manutencao"
    h = make_harness(profile_mut=pmut, start=False)
    h.world.pos = Position(20, 5, 8)
    h.ctrl.start()

    orig = h.perception.read
    from autobot.core.types import Obs

    def no_pos():
        s = orig()
        s.position = Obs.unknown(s.ts)
        return s
    h.perception.read = no_pos
    h.world.hp = 150
    h.run(20)
    assert h.ctrl.state.value in ("PREPARAR", "EMERGENCIA")
    assert sent(h, source="cura")
    assert not sent(h, kind="walk_to")
