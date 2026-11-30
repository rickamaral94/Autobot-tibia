import pytest

from autobot.config.models import GearSpec, ItemInfo, SkillTask
from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.types import Obs, Position
from autobot.modules.equipment import optimize_loadout, apply_loadout
from autobot.modules.trade import sellable, depositable

from .conftest import make_harness


def sync(h):
    s=h.perception.read()
    h.ctrl.ctx.update(s,h.ctrl.validator.check(s,h.clock.now()))
    return s


def gear(h,name,slot,stats=None,skill=None,two_handed=False,**kwargs):
    h.bundle.server.items[name]=ItemInfo(verified=True,weight=1,gear=GearSpec(
        slots=[slot],stats=stats or {},weapon_skill=skill,two_handed=two_handed,**kwargs))
    h.world.inventory[name]=1
    return h.bundle.server.items[name]


def base():
    h=make_harness(start=False)
    h.bundle.profile.equipment_optimizer.enabled=True
    h.bundle.profile.equipment_optimizer.primary_skill="axe"
    h.world.skills.update(axe=20,sword=20)
    sync(h)
    return h


def test_joint_loadout_prefers_one_hand_and_shield_over_stronger_two_hand():
    h=base()
    gear(h,"axe_one","weapon",{"attack":30},"axe")
    gear(h,"axe_two","weapon",{"attack":50},"axe",True)
    gear(h,"shield","shield",{"defense":60})
    sync(h); r=optimize_loadout(h.ctrl.ctx)
    assert r["complete"] and r["recommended"]["weapon"]=="axe_one"
    assert r["recommended"]["shield"]=="shield"


def test_two_hand_weapon_excludes_shield_when_better_overall():
    h=base()
    gear(h,"axe_one","weapon",{"attack":10},"axe")
    gear(h,"axe_two","weapon",{"attack":100},"axe",True)
    gear(h,"shield","shield",{"defense":10})
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert r["recommended"]["weapon"]=="axe_two" and r["recommended"]["shield"] is None


@pytest.mark.parametrize("restriction",["level","vocation","unverified","charges"])
def test_optimizer_rejects_unusable_or_unknown_items(restriction):
    h=base()
    gear(h,"ordinary","weapon",{"attack":10},"axe")
    info=gear(h,"invalid","weapon",{"attack":999},"axe")
    if restriction=="level":info.gear.required_level=999
    if restriction=="vocation":info.gear.vocations=["another_vocation"]
    if restriction=="unverified":info.verified=False
    if restriction=="charges":info.gear.min_charges=1
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert r["recommended"]["weapon"]=="ordinary"


def test_search_limit_cannot_trigger_automatic_swap():
    h=base();gear(h,"axe","weapon",{"attack":10},"axe")
    h.bundle.profile.equipment_optimizer.max_search_nodes=1
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert not r["complete"] and "limite" in " ".join(r["reasons"])


def test_resistance_profile_changes_best_armor():
    h=base()
    gear(h,"armor","armor",{"armor":10})
    gear(h,"fire_armor","armor",{"armor":2},resistances={"fire":30})
    h.bundle.profile.equipment_optimizer.incoming_damage={"fire":1}
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert r["recommended"]["armor"]=="fire_armor"


def test_unknown_existing_item_is_preserved():
    h=base();h.world.equipment["helmet"]="unknown_helmet"
    gear(h,"new_helmet","helmet",{"armor":99})
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert r["recommended"]["helmet"]=="unknown_helmet"
    assert r["reasons"]


def test_training_selects_matching_low_damage_weapon():
    h=base()
    gear(h,"weak_axe","weapon",{"attack":5},"axe")
    gear(h,"strong_axe","weapon",{"attack":100},"axe")
    gear(h,"weak_sword","weapon",{"attack":5},"sword")
    sync(h)
    t=SkillTask(skill="axe",method="combat",target_names=["trainer"])
    r=optimize_loadout(h.ctrl.ctx,t)
    assert r["recommended"]["weapon"]=="weak_axe"


def test_shielding_cannot_select_two_hand_without_shield():
    h=base();gear(h,"two_hand","weapon",{"attack":100},"axe",True)
    gear(h,"one_hand","weapon",{"attack":5},"axe")
    gear(h,"shield","shield",{"defense":10})
    sync(h)
    t=SkillTask(skill="shielding",method="combat",target_names=["trainer"])
    r=optimize_loadout(h.ctrl.ctx,t)
    assert r["recommended"]["weapon"]=="one_hand" and r["recommended"]["shield"]=="shield"


def test_ammunition_compatibility_is_part_of_combination():
    h=base();h.bundle.profile.equipment_optimizer.primary_skill="distance"
    gear(h,"bow","weapon",{"attack":100},"distance",True,requires_ammo="arrow")
    gear(h,"spear","weapon",{"attack":10},"distance")
    gear(h,"bolt","ammo",{"attack":5},ammo_type="bolt")
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert r["recommended"]["weapon"]=="spear"


def test_automatic_equipping_is_observed_before_hunt_starts():
    h=base();gear(h,"axe","weapon",{"attack":10},"axe");gear(h,"shield","shield",{"defense":10})
    h.ctrl.start();h.run(120,until=lambda h:h.ctrl.state.value=="CACAR")
    assert h.world.equipment.get("weapon")=="axe" and h.world.equipment.get("shield")=="shield"
    assert h.ctrl.state.value=="CACAR"


def test_equipping_two_hand_removes_shield_first():
    h=base();gear(h,"axe","weapon",{"attack":100},"axe",True)
    gear(h,"shield","shield",{"defense":1})
    h.world.equipment["shield"]="shield";h.world.inventory.pop("shield")
    sync(h);proc=apply_loadout(h.ctrl.ctx,{"weapon":"axe","shield":None})
    cmd=next(proc)
    assert cmd.kind==Kind.UNEQUIP_ITEM and cmd.payload["slot"]=="shield"


def test_equipment_and_training_tools_are_reserved_from_sale_and_deposit():
    h=base();gear(h,"axe","weapon",{"attack":10},"axe")
    p=h.bundle.profile
    p.loot.sell.append("axe");p.loot.deposit.append("axe")
    sync(h)
    assert "axe" not in sellable(h.ctrl.ctx) and "axe" not in depositable(h.ctrl.ctx)


def test_one_owned_item_cannot_fill_two_slots():
    h=base();gear(h,"universal","helmet",{"armor":10})
    h.bundle.server.items["universal"].gear.slots=["helmet","armor"]
    sync(h);r=optimize_loadout(h.ctrl.ctx)
    assert list(r["recommended"].values()).count("universal")==1


def training_harness(task):
    h=make_harness(start=False)
    p=h.bundle.profile
    p.training.enabled=True;p.training.tasks=[task]
    p.locations.training=[9,4,7]
    h.world.inventory.update(pocao_vida_sim=25,pocao_mana_sim=15,comida_sim=4)
    h.world.skills.update(axe=10,sword=10,shielding=10,fishing=10,magic=10)
    h.world.food_until=1000
    return h


def test_magic_task_enters_defensive_then_restores_original_mode():
    t=SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,max_minutes=.2)
    h=training_harness(t)
    h.ctrl.start();h.run(180)
    modes=[c.payload["mode"] for c in h.input.sent if c.kind==Kind.SET_FIGHT_MODE]
    assert modes==["defensive","balanced"]
    assert h.ctrl.training.advanced.finished
    assert h.world.fight_mode=="balanced"
    assert h.world.stats.keys_pressed.get("F8",0)>0


def test_fishing_uses_tool_and_bait_and_finishes_without_combat_attacks():
    t=SkillTask(skill="fishing",method="fishing",tool_item="rod",hotkey="F9",consumes="worms",
                target_tiles=[(10,4,7)],max_minutes=.2)
    h=training_harness(t)
    h.world.inventory.update(rod=1,worms=10)
    h.world.sc["tool_actions"]={"rod":{"skill":"fishing","consumes":"worms","tiles":[[10,4,7]]}}
    h.ctrl.start();h.run(180)
    assert h.world.inventory["worms"]<10
    assert any(c.kind==Kind.USE_TOOL for c in h.input.sent)
    assert not any(c.kind==Kind.ATTACK for c in h.input.sent)
    assert h.ctrl.training.advanced.finished


def test_exercise_starts_once_then_monitors_charges():
    t=SkillTask(skill="axe",method="exercise",tool_item="exercise_axe",hotkey="F9",
                target_tiles=[(10,4,7)],max_minutes=1)
    h=training_harness(t);h.world.inventory["exercise_axe"]=1;h.world.item_charges["exercise_axe"]=3
    h.world.sc["tool_actions"]={"exercise_axe":{"skill":"axe","exercise":True}}
    h.ctrl.start();h.run(180)
    uses=[c for c in h.input.sent if c.kind==Kind.USE_TOOL]
    assert len(uses)==1 and h.world.item_charges["exercise_axe"]==0
    assert h.ctrl.training.advanced.finished


def test_combat_training_uses_defensive_mode_and_never_hunting_spells():
    t=SkillTask(skill="axe",method="combat",target_names=["rato_sim"],max_minutes=.3)
    h=training_harness(t)
    gear(h,"weak_axe","weapon",{"attack":5},"axe")
    h.world.equipment["weapon"]="weak_axe";h.world.inventory.pop("weak_axe")
    h.world.sc["training_weapon_skills"]={"weak_axe":"axe"}
    h.world.sc["aggro_range"]=0;h.world.sc["character"]["melee"]=[0,1]
    ref=h.world.add_creature("rato_sim",[10,4,7]);c=h.world.creatures[ref];c.hp=c.hp_max=10000
    h.ctrl.start();h.run(180)
    assert any(c.kind==Kind.ATTACK and c.source=="treino" for c in h.input.sent)
    assert not any(c.kind==Kind.PRESS_KEY and c.source=="combate" for c in h.input.sent)
    assert h.world.skills["axe"]>10 or h.world.skill_progress_by_skill.get("axe",0)>0
    assert h.world.fight_mode=="balanced" and h.ctrl.training.advanced.finished


def test_task_queue_advances_and_preserves_initial_mode():
    h=training_harness(SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,max_minutes=.1))
    h.bundle.profile.training.tasks.append(SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,max_minutes=.1))
    h.ctrl.start();h.run(180)
    assert len(h.ctrl.training.advanced.completed)==2
    assert h.world.fight_mode=="balanced"


def test_combat_training_stands_still_then_restores_chase():
    t=SkillTask(skill="axe",method="combat",target_names=["trainer"],max_minutes=.1)
    h=training_harness(t)
    gear(h,"axe","weapon",{"attack":5},"axe")
    h.world.equipment["weapon"]="axe";h.world.inventory.pop("axe")
    h.world.movement_mode="chase"
    h.ctrl.start();h.run(180)
    modes=[c.payload["mode"] for c in h.input.sent if c.kind==Kind.SET_MOVEMENT_MODE]
    assert modes==["stand","chase"]
    assert h.world.movement_mode=="chase" and h.ctrl.training.advanced.finished


def test_global_session_limit_restores_training_configuration():
    t=SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,max_minutes=30)
    h=training_harness(t)
    h.bundle.profile.session.max_duration_min=.5
    h.ctrl.start();h.run(180)
    assert h.ctrl.state.value=="ENCERRADO"
    assert h.world.fight_mode=="balanced"
    assert "duração máxima" in h.ctrl.ctx.bb.end_reason


def test_unconfirmed_mode_restoration_pauses_instead_of_reporting_success():
    t=SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,max_minutes=.1)
    h=training_harness(t)
    original=h.world._apply
    def apply(cmd):
        if cmd.kind==Kind.SET_FIGHT_MODE and cmd.payload["mode"]=="balanced":
            return
        return original(cmd)
    h.world._apply=apply
    h.ctrl.start();h.run(180,until=lambda h:h.ctrl.state.value=="PAUSADO")
    assert h.ctrl.state.value=="PAUSADO" and "não confirmada" in h.ctrl.reason
    assert not h.ctrl.training.advanced.finished


def test_training_restores_original_weapon_after_optimizer_changes_it():
    t=SkillTask(skill="axe",method="combat",target_names=["trainer"],training_weapon="weak_axe",max_minutes=.1)
    h=training_harness(t)
    h.bundle.profile.equipment_optimizer.enabled=True
    gear(h,"original_sword","weapon",{"attack":50},"sword")
    gear(h,"weak_axe","weapon",{"attack":5},"axe")
    h.world.equipment={"weapon":"original_sword"};h.world.inventory.pop("original_sword")
    h.ctrl.start();h.run(180)
    equipped=[c.payload["item"] for c in h.input.sent if c.kind==Kind.EQUIP_ITEM]
    assert equipped==["weak_axe","original_sword"]
    assert h.world.equipment["weapon"]=="original_sword"
    assert h.ctrl.training.advanced.finished


def test_training_stops_when_observed_skill_target_is_already_met():
    h=training_harness(SkillTask(skill="magic",method="magic",hotkey="F8",mana_cost=20,target_level=10))
    h.ctrl.start();h.run(180)
    assert h.ctrl.training.advanced.finished
    assert not any(c.source=="treino" and c.kind==Kind.PRESS_KEY for c in h.input.sent)


def test_training_no_progress_limit_stops_ineffective_magic():
    h=training_harness(SkillTask(skill="magic",method="magic",hotkey="WRONG",mana_cost=20,
                                no_progress_seconds=4,max_minutes=10))
    h.ctrl.start();h.run(30,until=lambda h:h.ctrl.state.value=="PAUSADO")
    assert h.ctrl.state.value=="PAUSADO" and "progresso" in h.ctrl.reason


def test_new_training_command_does_not_attack_unknown_creature():
    t=SkillTask(skill="axe",method="combat",target_names=["trainer"],max_minutes=1)
    h=training_harness(t);h.world.pos=Position(9,4,7)
    gear(h,"axe","weapon",{"attack":5},"axe")
    h.world.equipment["weapon"]="axe"
    h.world.add_creature("rato_sim",[10,4,7]);sync(h)
    status,cmd=h.ctrl.training.advanced.tick()
    assert status.startswith("stop:") and cmd is None


@pytest.mark.parametrize("data",[
    {"skill":"fishing","method":"offline"},
    {"skill":"fishing","method":"combat","target_names":["trainer"]},
    {"skill":"magic","method":"magic","hotkey":"F8"},
    {"skill":"axe","method":"combat"},
    {"skill":"fishing","method":"fishing","tool_item":"rod","hotkey":"F9"},
])
def test_invalid_training_methods_are_rejected(data):
    with pytest.raises(ValueError):SkillTask(**data)


def test_equipment_manager_invalidates_cache_after_catalog_change():
    h=base()
    gear(h,"axe_a","weapon",{"attack":10},"axe")
    gear(h,"axe_b","weapon",{"attack":20},"axe")
    sync(h)
    manager=h.ctrl.equipment_manager
    assert manager.evaluate()["recommended"]["weapon"]=="axe_b"
    h.bundle.server.items["axe_a"].gear.stats["attack"]=100
    assert manager.evaluate()["recommended"]["weapon"]=="axe_a"


def test_equipment_manager_invalidates_cache_after_charge_confidence_loss():
    h=base()
    gear(h,"ordinary","weapon",{"attack":10},"axe")
    gear(h,"charged","weapon",{"attack":100},"axe",min_charges=1)
    h.world.item_charges["charged"]=10
    sync(h)
    manager=h.ctrl.equipment_manager
    assert manager.evaluate()["recommended"]["weapon"]=="charged"
    h.ctrl.ctx.snap.item_charges=Obs({"charged":10},.01,h.clock.now())
    assert manager.evaluate()["recommended"]["weapon"]=="ordinary"


@pytest.mark.parametrize("failure",["pz","combat","unknown_combat","inventory"])
def test_loadout_rechecks_state_between_confirmed_slots(failure):
    from autobot.core.proc import ProcFail
    h=base()
    gear(h,"axe","weapon",{"attack":10},"axe")
    gear(h,"shield","shield",{"defense":10})
    sync(h)
    ctx=h.ctrl.ctx
    operation=apply_loadout(ctx,{"weapon":"axe","shield":"shield"})
    cmd=next(operation)
    assert cmd.payload["item"]=="axe"
    assert cmd.payload["require_safe_zone"] is True
    cmd.on_result(cmd,Outcome.SENT)
    h.world.equipment["weapon"]="axe"
    h.world.inventory.pop("axe")
    sync(h)
    cmd.on_result(cmd,Outcome.CONFIRMED)
    if failure=="pz":ctx.snap.in_protection_zone=Obs(False,1,h.clock.now())
    elif failure=="combat":ctx.snap.combat_lock=Obs(True,1,h.clock.now())
    elif failure=="unknown_combat":ctx.snap.combat_lock=Obs.unknown(h.clock.now())
    else:ctx.snap.supplies=Obs.unknown(h.clock.now())
    with pytest.raises(ProcFail):
        next(operation)
