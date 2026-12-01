"""Adaptadores falsos: percepção e entrada ligadas ao SimWorld."""
from __future__ import annotations

from ..core.commands import Command, InputBackend, Kind
from ..core.types import (Connection, ContainerView, Corpse, Creature, NpcWindow, Obs, Position,
                          Snapshot)
from .world import SimWorld


class SimInput(InputBackend):
    name = "simulador"

    def __init__(self, world: SimWorld):
        self.world = world
        self.sent: list = []

    def supports(self, kind: Kind) -> bool:
        return True

    def is_target_focused(self) -> bool:
        return not self.world.faults.get("unfocused")

    def send(self, cmd: Command, snapshot: Snapshot) -> None:
        self.sent.append(cmd)
        self.world.enqueue(cmd)


class SimPerception:
    """Lê o SimWorld como se fosse a tela. Suporta falhas de leitura injetadas:
    perception_garbage, perception_unknown, perception_stale, perception_low_conf,
    ui_changed."""

    source = "sim"

    def __init__(self, world: SimWorld):
        self.world = world
        self._last: Snapshot | None = None

    def read(self) -> Snapshot:
        w = self.world
        now = w.t
        f = w.faults
        if f.get("perception_stale") and self._last is not None:
            return self._last
        conf = 0.4 if f.get("perception_low_conf") else 1.0

        def o(v, c=None):
            return Obs(v, conf if c is None else c, now, self.source)

        if not w.online:
            s = Snapshot.empty(now, self.source)
            s.connection = o(Connection.OFFLINE)
            s.dead = o(w.dead)
            s.ui_ok = o(True)
            s.messages = o(w.drain_messages())
            self._last = s
            return s
        vx, vy = w.sc["view_range"]
        creatures = []
        for c in w.creatures.values():
            if c.pos.z == w.pos.z and abs(c.pos.x - w.pos.x) <= vx and abs(c.pos.y - w.pos.y) <= vy:
                creatures.append(Creature(c.id, c.name, c.is_player, round(100 * c.hp / c.hp_max, 1),
                                          c.pos, (not c.is_player and c.pos.dist(w.pos) <= 1)))
        corpses = [Corpse(c.id, c.pos, c.created) for c in w.corpses.values()
                   if c.pos.z == w.pos.z and c.pos.dist(w.pos) <= max(vx, vy)]
        containers = [ContainerView("backpack", "backpack", tuple(sorted(w.inventory.items())))]
        if w.open_corpse and w.open_corpse in w.corpses:
            cc = w.corpses[w.open_corpse]
            containers.append(ContainerView(f"corpse:{cc.id}", "corpse", tuple(sorted(cc.items.items()))))
        if w.depot_open:
            containers.append(ContainerView("depot", "depot", tuple(sorted(w.depot.items()))))
        if w.trade_open:
            npc = NpcWindow("trade", w.npc_talking,
                            tuple((k, v[0], v[1]) for k, v in sorted(w._offers().items())))
        elif w.depot_open:
            npc = NpcWindow("depot")
        elif w.npc_talking:
            npc = NpcWindow("dialogue", w.npc_talking)
        else:
            npc = NpcWindow("none")
        s = Snapshot(
            ts=now,
            hp=o(int(w.hp)), hp_max=o(w.hp_max), mana=o(int(w.mana)), mana_max=o(w.mana_max),
            position=o(w.pos), creatures=o(creatures), target=o(w.target or ""),
            capacity=o(w.free_cap()), supplies=o(dict(w.inventory)), money=o(w.money),
            bank=o(w.bank), conditions=o(frozenset({"alimentado"} if w.t < w.food_until else set())
                                         | ({"em_combate"} if w.t < w.combat_until else set())),
            in_protection_zone=o(w.in_pz()), combat_lock=o(w.t < w.combat_until),
            cooldowns=o({g: max(0.0, r - w.t) for g, r in w.group_ready.items()}),
            npc_window=o(npc), open_containers=o(containers), corpses=o(corpses),
            messages=o(w.drain_messages()), connection=o(Connection.ONLINE), dead=o(False),
            ui_ok=o(not f.get("ui_changed")), level=o(w.level), experience=o(w.experience),
            skills=o(dict(w.skills)), stamina_min=o(int(w.stamina)),
            equipment=o(dict(w.equipment)), fight_mode=o(w.fight_mode),
            skill_progress=o(dict(w.skill_progress_by_skill)), item_charges=o(dict(w.item_charges)),
            movement_mode=o(w.movement_mode),
            extra={"players_detectable": True},
        )
        if w.exercise_active:
            s.conditions=o(frozenset(s.conditions.value)|{"training"})
        if f.get("perception_garbage"):
            s.hp = o(w.hp_max * 3)          # leitura impossível
            s.position = o(Position(w.pos.x + 500, w.pos.y, w.pos.z))
        if f.get("perception_unknown"):
            s.hp = Obs.unknown(now, self.source)
            s.mana = Obs.unknown(now, self.source)
        self._last = s
        return s
