"""Bounded exact loadout search over verified, owned items; calibrated application."""
from __future__ import annotations

from collections import Counter
import json

from ..core.commands import Command, Kind, Priority
from ..core.proc import ProcFail, send

SLOTS = ("weapon", "shield", "helmet", "armor", "legs", "boots", "amulet", "ring", "backpack", "ammo")
WEIGHTS = {
    "balanced": {"attack": 1, "defense": .6, "armor": 1, "resistance": 1.5, "skill": 1,
                 "magic": 1, "speed": .1, "mana_leech": 1, "life_leech": 1, "critical": 1},
    "damage": {"attack": 2, "defense": .2, "armor": .3, "resistance": .4, "skill": 2,
               "magic": 2, "critical": 2},
    "survival": {"attack": .3, "defense": 1.5, "armor": 2, "resistance": 3, "life_leech": 2},
    "mana_efficiency": {"attack": .5, "armor": .7, "resistance": 1, "magic": 2, "mana_leech": 3},
}


def eligible(ctx, item):
    info = ctx.server.items.get(item)
    if info is None or not info.verified or info.gear is None:
        return False
    g = info.gear
    level = ctx.snap.level.value if ctx.usable(ctx.snap.level) else ctx.profile.level
    if level < g.required_level or (g.vocations and ctx.profile.vocation not in g.vocations):
        return False
    if g.min_charges is not None and (not ctx.usable(ctx.snap.item_charges) or
            ctx.snap.item_charges.value.get(item, 0) < g.min_charges):
        return False
    return True


def score_item(ctx, item, skill=None, training=False):
    if item is None:
        return 0.0
    info = ctx.server.items.get(item)
    if not info or not info.gear or not info.verified:
        return 0.0
    cfg, g = ctx.profile.equipment_optimizer, info.gear
    weights = {**WEIGHTS[cfg.objective], **cfg.weights}
    stats = dict(g.stats)
    attack = stats.pop("attack", 0)
    if g.damage:
        attack = sum(amount * (1-cfg.target_resistances.get(element, 0)/100)
                     for element, amount in g.damage.items())
    if training and "weapon" in g.slots and skill in ("axe","sword","club","distance"):
        attack_score = 100 - abs(attack-cfg.training_attack_target)*10
    else:
        base_skill = (ctx.snap.skills.value or {}).get(g.weapon_skill, 0) if ctx.usable(ctx.snap.skills) else ctx.profile.skills.get(g.weapon_skill, 0)
        attack_score = attack * (1+base_skill/100) * weights.get("attack", 0)
    total = attack_score + sum(value*weights.get(name, 0) for name, value in stats.items())
    if skill:
        total += g.stats.get(skill, 0)*weights.get("skill", 0)
    scale = sum(cfg.incoming_damage.values()) or 1
    total += sum(g.resistances.get(element, 0)*fraction/scale
                 for element, fraction in cfg.incoming_damage.items())*weights.get("resistance", 0)
    return total


def optimize_loadout(ctx, task=None):
    cfg, snap = ctx.profile.equipment_optimizer, ctx.snap
    report = {"complete": False, "current": {}, "recommended": {}, "changes": [], "reasons": [], "ineligible_current": []}
    if snap is None or not ctx.usable(snap.equipment) or not ctx.health.is_ok("inventory"):
        report["reasons"] = ["equipamento atual ou inventário desconhecido"]
        return report
    current = {slot: snap.equipment.value.get(slot) or None for slot in SLOTS}
    owned = Counter(snap.supplies.value)
    owned.update(item for item in current.values() if item)
    skill = task.skill if task else cfg.primary_skill
    if skill is None:
        skills = snap.skills.value if ctx.usable(snap.skills) else ctx.profile.skills
        skill = max(("axe","sword","club","distance","magic","fist"), key=lambda k: skills.get(k, 0))
    pinned = dict(cfg.pinned_items)
    if task and task.training_weapon:
        pinned["weapon"] = task.training_weapon
    if task and task.shield_item:
        pinned["shield"] = task.shield_item
    options = {}
    for slot in SLOTS:
        old = current[slot]
        old_info = ctx.server.items.get(old)
        unknown_old = old and (old_info is None or not old_info.verified or old_info.gear is None)
        if old and not unknown_old and not eligible(ctx,old):
            report["ineligible_current"].append(slot)
        # Unknown existing gear is held in place rather than assigned invented attributes.
        if slot in cfg.locked_slots or unknown_old:
            options[slot] = [old]
            if unknown_old:
                report["reasons"].append(f"{slot}: item atual mantido sem atributos/requisitos confirmados")
        else:
            candidates = [item for item, n in owned.items() if n > 0 and eligible(ctx, item)
                          and slot in ctx.server.items[item].gear.slots]
            if slot == "weapon" and (task is not None or cfg.primary_skill is not None) and \
                    skill in ("axe","sword","club","distance","magic"):
                candidates = [i for i in candidates if ctx.server.items[i].gear.weapon_skill == skill]
            if task and task.skill == "fist" and slot == "weapon":
                candidates = []
            keep_old = old and eligible(ctx,old) and not (task and task.skill == "fist" and slot == "weapon")
            options[slot] = list(dict.fromkeys([*candidates, *([old] if keep_old else [])]))
            if old is None or slot == "shield" or (task and task.skill == "fist" and slot == "weapon"):
                options[slot].append(None)
        if slot in pinned:
            item = pinned[slot]
            if item not in options[slot]:
                report["reasons"].append(f"{slot}: item fixado não está disponível/compatível")
                return report
            options[slot] = [item]
        options[slot] = sorted(set(options[slot]), key=lambda i: (-score_item(ctx, i, skill, task is not None),
                                                               i != old, str(i)))
        if not options[slot]:
            report["reasons"].append(f"sem candidato válido para {slot}")
            return report

    def compatible(loadout):
        weapon, shield = loadout.get("weapon"), loadout.get("shield")
        wg = ctx.server.items[weapon].gear if weapon in ctx.server.items else None
        if wg and wg.two_handed and shield:
            return False
        if task and task.skill == "shielding" and "shield" in loadout and not shield:
            return False
        if task and task.skill == "fist" and "weapon" in loadout and weapon:
            return False
        if task and task.skill in ("axe","sword","club","distance") and "weapon" in loadout and not weapon:
            return False
        if task and task.skill in ("axe","sword","club","distance") and weapon:
            if wg is None or wg.weapon_skill != task.skill:
                return False
        ammo = loadout.get("ammo")
        if wg and wg.requires_ammo and "ammo" in loadout:
            ag = ctx.server.items[ammo].gear if ammo in ctx.server.items else None
            if not ag or ag.ammo_type != wg.requires_ammo:
                return False
        return True

    maxima = [max(score_item(ctx, i, skill, task is not None) for i in options[slot]) for slot in SLOTS]
    upper = [sum(maxima[i:]) for i in range(len(SLOTS)+1)]
    best, best_score, nodes, exhausted = None, float("-inf"), 0, False
    def search(index, selected, used, score):
        nonlocal best, best_score, nodes, exhausted
        if nodes >= cfg.max_search_nodes:
            exhausted = True
            return
        nodes += 1
        if score+upper[index] <= best_score:
            return
        if index == len(SLOTS):
            if compatible(selected) and score > best_score:
                best, best_score = dict(selected), score
            return
        slot = SLOTS[index]
        for item in options[slot]:
            if item and used[item] >= owned[item]:
                continue
            selected[slot] = item
            if not compatible(selected):
                selected.pop(slot); continue
            if item: used[item] += 1
            search(index+1, selected, used, score+score_item(ctx, item, skill, task is not None))
            if item: used[item] -= 1
            selected.pop(slot)
    search(0, {}, Counter(), 0)
    old_score = sum(score_item(ctx, i, skill, task is not None) for i in current.values())
    report.update(current=current, recommended=best or current, score=best_score if best else None,
                  current_score=old_score, nodes=nodes, complete=not exhausted and best is not None,
                  objective="training" if task else cfg.objective, skill=skill)
    if exhausted:
        report["reasons"].append("limite da busca atingido; nenhuma troca automática")
    if best:
        report["changes"] = [{"slot": slot, "from": current[slot], "to": best[slot]}
                              for slot in SLOTS if current[slot] != best[slot]]
    return report


def check_swap_state(ctx):
    if not ctx.usable(ctx.snap.equipment):
        raise ProcFail("equipamento atual desconhecido", critical=True)
    if not ctx.health.is_ok("inventory") or not ctx.usable(ctx.snap.supplies):
        raise ProcFail("inventário atual desconhecido para trocar set", critical=True)
    if ctx.profile.equipment_optimizer.safe_zone_only and not (
            ctx.usable(ctx.snap.in_protection_zone) and ctx.snap.in_protection_zone.value):
        raise ProcFail("troca de set exige zona segura", critical=True)
    if not ctx.usable(ctx.snap.combat_lock):
        raise ProcFail("trava de combate desconhecida para trocar set", critical=True)
    if ctx.snap.combat_lock.value:
        raise ProcFail("troca de set suspensa durante combate", critical=True)


def apply_loadout(ctx, desired):
    check_swap_state(ctx)
    current = dict(ctx.snap.equipment.value)
    order = list(SLOTS)
    new_weapon = desired.get("weapon")
    info = ctx.server.items.get(new_weapon)
    if info and info.gear and info.gear.two_handed and current.get("shield"):
        order.remove("shield"); order.insert(0, "shield")
    for slot in order:
        if slot not in desired:
            continue
        item = desired[slot]
        old = ctx.snap.equipment.value.get(slot) or None
        if old == item:
            continue
        check_swap_state(ctx)
        if item and (not eligible(ctx, item) or slot not in ctx.server.items[item].gear.slots):
            raise ProcFail(f"item {item} não é elegível para {slot}", critical=True)
        if item and (ctx.snap.supply(item) or 0) < 1:
            raise ProcFail(f"item {item} não está no inventário", critical=True)
        def verify(base, cur, slot=slot, item=item):
            if ctx.usable(cur.equipment) and (cur.equipment.value.get(slot) or None) == item:
                return True
            return None
        yield from send(ctx, Command(Kind.EQUIP_ITEM if item else Kind.UNEQUIP_ITEM,
            Priority.TRADE, "equipamentos", f"equipar {slot}: {item or 'vazio'}",
            payload={"slot": slot, "item": item, "previous": old,
                     "require_safe_zone": ctx.profile.equipment_optimizer.safe_zone_only,
                     "min_confidence": ctx.profile.safety.min_confidence,
                     "max_observation_age_s": ctx.profile.safety.max_observation_age_s}, verify=verify,
            verify_timeout=3, key=f"equip:{slot}", non_idempotent=True))


class EquipmentManager:
    def __init__(self, ctx):
        self.ctx, self.report, self._key = ctx, {}, None

    def evaluate(self, task=None):
        if self.ctx.snap is None:
            return self.report
        key = json.dumps([self.ctx.snap.equipment.value, self.ctx.snap.supplies.value,
                          self.ctx.snap.skills.value, self.ctx.snap.item_charges.value, self.ctx.snap.level.value,
                          self.ctx.profile.equipment_optimizer.model_dump(), task.model_dump() if task else None,
                          {name: info.model_dump() for name, info in self.ctx.server.items.items()},
                          self.ctx.profile.vocation, self.ctx.profile.level, self.ctx.profile.skills,
                          {field: self.ctx.usable(self.ctx.snap.get(field)) for field in
                           ("equipment", "supplies", "skills", "level", "item_charges")}], sort_keys=True)
        # Observation timestamps do not alter the result, but validity is checked separately.
        if key != self._key or not self.ctx.usable(self.ctx.snap.equipment) or not self.ctx.health.is_ok("inventory"):
            self.report = optimize_loadout(self.ctx, task)
            from ..knowledge.advisor import preview_loadout
            self.report["catalogue_analysis"] = preview_loadout(self.ctx, task)
            self._key = key if self.report.get("complete") else None
        return self.report

    def reserved_items(self):
        reserved = set()
        if self.ctx.profile.equipment_optimizer.enabled:
            reserved.update(i for i, info in self.ctx.server.items.items() if info.gear is not None)
        if self.ctx.profile.training.enabled:
            for task in self.ctx.profile.training.tasks:
                reserved.update(i for i in (task.training_weapon,task.shield_item,task.tool_item,task.consumes) if i)
        return reserved
