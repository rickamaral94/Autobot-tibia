"""Mundo simulado determinístico para testar o robô sem acessar contas.

Modela, de forma simplificada e FICTÍCIA: mapa em grade com andares, criaturas,
combate, cura, poções, loot em corpos, NPC com diálogo/comércio/banco, depósito,
capacidade, comida/regeneração, trava de combate, stamina e injeção de falhas.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from ..core.commands import Command, Kind
from ..core.types import Position
from .scenario import default_scenario


@dataclass
class SimCreature:
    id: str
    name: str
    hp: float
    hp_max: float
    pos: Position
    ctype: dict
    is_player: bool = False
    next_attack: float = 0.0
    next_move: float = 0.0
    spawn_index: Optional[int] = None
    wander: bool = False


@dataclass
class SimCorpse:
    id: str
    pos: Position
    items: dict
    created: float


@dataclass
class _Queued:
    at: float
    cmd: Command


@dataclass
class SimStats:
    kills: int = 0
    pvp_incidents: int = 0
    damage_taken: float = 0
    keys_pressed: dict = field(default_factory=dict)
    exhausted: int = 0


class SimWorld:
    def __init__(self, scenario: Optional[dict] = None, seed: int = 1):
        self.sc = scenario or default_scenario()
        self.rng = random.Random(seed)
        self.t = 0.0
        self.maps = {int(z): rows for z, rows in self.sc["maps"].items()}
        self.links = {Position.of(l["from"]): Position.of(l["to"]) for l in self.sc["links"]}
        ch = self.sc["character"]
        self.name = ch["name"]
        self.level = ch["level"]
        self.experience = ch["experience"]
        self.hp = float(ch["hp"])
        self.hp_max = ch["hp_max"]
        self.mana = float(ch["mana"])
        self.mana_max = ch["mana_max"]
        self.cap_max = ch["cap_max"]
        self.pos = Position.of(ch["pos"])
        self.money = ch["money"]
        self.bank = ch["bank"]
        self.stamina = float(ch["stamina_min"])
        self.inventory: dict = dict(ch["inventory"])
        self.skills = dict(ch["skills"])
        self.skill_progress = 0.0
        self.skill_progress_by_skill = dict(ch.get("skill_progress",{}))
        self.equipment = dict(ch.get("equipment",{}))
        for item in self.equipment.values():
            if item and self.inventory.get(item,0)>0:
                self.inventory[item]-=1
        self.fight_mode = ch.get("fight_mode","balanced")
        self.movement_mode = ch.get("movement_mode","stand")
        self.item_charges = dict(ch.get("item_charges",{}))
        self.exercise_active = None
        self.food_until = ch.get("food_seconds", 0)
        self.online = True
        self.logged_out = False
        self.dead = False
        self.combat_until = -1.0
        self.target: Optional[str] = None
        self.next_melee = 0.0
        self.walk_path: deque = deque()
        self.walk_dest: Optional[Position] = None
        self.next_step = 0.0
        self.creatures: dict = {}
        self.corpses: dict = {}
        self.depot: dict = {}
        self.open_corpse: Optional[str] = None
        self.depot_open = False
        self.npc_talking: Optional[str] = None
        self.npc_pending: Optional[str] = None
        self.trade_open = False
        self.messages: list = []
        self.group_ready: dict = {}
        self.queue: list = []
        self.stats = SimStats()
        self.faults: dict = {}       # nome -> parâmetros (ver inject)
        self._ids = 0
        self._respawn_at: dict = {}
        self._dmg_acc = 0.0
        for i, sp in enumerate(self.sc["spawns"]):
            self._spawn(i)
        for pl in self.sc.get("players", []):
            self.add_player(pl["name"], pl["pos"], pl.get("wander", True))

    # ------------------------------------------------------------------ util
    def _nid(self, prefix: str) -> str:
        self._ids += 1
        return f"{prefix}{self._ids}"

    def tile(self, p: Position) -> str:
        rows = self.maps.get(p.z)
        if rows is None or p.y < 0 or p.y >= len(rows) or p.x < 0 or p.x >= len(rows[p.y]):
            return "#"
        return rows[p.y][p.x]

    def npc_positions(self) -> set:
        return {Position.of(n["pos"]) for n in self.sc["npcs"].values()}

    def walkable(self, p: Position, for_creature: bool = False, ignore_creatures=False) -> bool:
        t = self.tile(p)
        if t == "#":
            return False
        if p in self.npc_positions() or p in self.blocked_tiles():
            return False
        if for_creature and (t == "P" or p in self.links):
            return False
        if not ignore_creatures:
            for c in self.creatures.values():
                if c.pos == p:
                    return False
        return True

    def blocked_tiles(self) -> set:
        return set(self.faults.get("blocked_tiles", ()))

    def in_pz(self, p: Optional[Position] = None) -> bool:
        return self.tile(p or self.pos) == "P"

    def weight(self) -> float:
        w = self.sc["items"]
        return sum(w.get(i, 1.0) * n for i, n in self.inventory.items()) + \
            sum(w.get(i,1.0) for i in self.equipment.values() if i)

    def free_cap(self) -> float:
        return round(self.cap_max - self.weight(), 2)

    def say_msg(self, text: str) -> None:
        self.messages.append(text)

    def add_player(self, name: str, pos, wander: bool = True) -> str:
        cid = self._nid("p")
        self.creatures[cid] = SimCreature(cid, name, 100, 100, Position.of(pos), {}, True,
                                          wander=wander)
        return cid

    def add_creature(self, ctype: str, pos) -> str:
        info = self.sc["creature_types"][ctype]
        cid = self._nid("c")
        self.creatures[cid] = SimCreature(cid, ctype, info["hp"], info["hp"], Position.of(pos), info)
        return cid

    def _spawn(self, idx: int) -> None:
        sp = self.sc["spawns"][idx]
        pos = Position.of(sp["pos"])
        if not self.walkable(pos, for_creature=True):
            self._respawn_at[idx] = self.t + 2
            return
        cid = self.add_creature(sp["type"], pos)
        self.creatures[cid].spawn_index = idx
        self._respawn_at.pop(idx, None)

    # ----------------------------------------------------------- falhas
    def inject(self, name: str, **params) -> None:
        """Falhas suportadas: disconnect, unfocused, blocked_tiles(tiles=[...]),
        npc_silent, npc_weird, trade_partial, trade_no_delivery, price_increase(factor),
        perception_* (tratadas no adaptador de percepção), ignore_key(key)."""
        if name == "blocked_tiles":
            self.faults["blocked_tiles"] = [Position.of(t) for t in params["tiles"]]
            return
        if name == "disconnect":
            self.online = False
        self.faults[name] = params or True

    def clear_fault(self, name: str) -> None:
        self.faults.pop(name, None)
        if name == "disconnect" and not self.logged_out and not self.dead:
            self.online = True

    # ----------------------------------------------------------- entrada
    def enqueue(self, cmd: Command) -> None:
        lo, hi = self.sc["latency"]
        self.queue.append(_Queued(self.t + self.rng.uniform(lo, hi), cmd))

    def _apply(self, cmd: Command) -> None:
        if not self.online or self.dead:
            return
        k = cmd.kind
        p = cmd.payload
        if k == Kind.PRESS_KEY:
            self._press(p["key"])
        elif k == Kind.SAY:
            self._say(p["text"])
        elif k == Kind.WALK_TO:
            self._walk_to(Position.of(p["pos"]))
        elif k == Kind.STEP:
            self._walk_to(self.pos.offset(p["dx"], p["dy"]))
        elif k == Kind.ATTACK:
            c = self.creatures.get(p["ref"])
            if c and c.pos.z == self.pos.z and self.pos.dist(c.pos) <= 8:
                self.target = c.id
                if not c.is_player:
                    self.combat_until = max(self.combat_until, self.t + self.sc["character"]["combat_lock_s"])
        elif k == Kind.STOP_ATTACK:
            self.target = None
            self.exercise_active = None
        elif k == Kind.SET_FIGHT_MODE:
            if p["mode"] in ("defensive","balanced","offensive"):
                self.fight_mode=p["mode"]
        elif k == Kind.SET_MOVEMENT_MODE:
            if p["mode"] in ("stand","chase"):
                self.movement_mode=p["mode"]
        elif k == Kind.EQUIP_ITEM:
            if self.inventory.get(p["item"],0)>0:
                old=self.equipment.get(p["slot"])
                if old: self.inventory[old]=self.inventory.get(old,0)+1
                self._take(p["item"],1)
                self.equipment[p["slot"]]=p["item"]
        elif k == Kind.UNEQUIP_ITEM:
            old=self.equipment.pop(p["slot"],None)
            if old: self.inventory[old]=self.inventory.get(old,0)+1
        elif k == Kind.USE_TOOL:
            action=self.sc.get("tool_actions",{}).get(p["item"])
            if action and self.inventory.get(p["item"],0)>0:
                target=Position.of(p["pos"])
                tiles=action.get("tiles")
                if tiles and target not in [Position.of(t) for t in tiles]:
                    return
                if action.get("exercise"):
                    if self.item_charges.get(p["item"],0)>0:
                        self.exercise_active=(p["item"],action["skill"],self.t)
                else:
                    consumes=action.get("consumes")
                    if consumes and not self.inventory.get(consumes,0): return
                    if consumes: self._take(consumes,1)
                    self._gain_skill(action["skill"],10)
        elif k == Kind.USE_AT:
            self._use_at(Position.of(p["pos"]))
        elif k == Kind.MOVE_ITEM:
            self._move_item(p["item"], int(p["count"]), p["src"], p["dst"])
        elif k == Kind.TRADE_BUY:
            self._trade_buy(p["item"], int(p["count"]))
        elif k == Kind.TRADE_SELL:
            self._trade_sell(p["item"], int(p["count"]))
        elif k == Kind.CLOSE_WINDOW:
            self.open_corpse = None
            self.depot_open = False
            self.trade_open = False
        elif k == Kind.LOGOUT:
            if self.t < self.combat_until:
                self.say_msg("Você não pode sair durante ou logo após um combate.")
            else:
                self.online = False
                self.logged_out = True

    def _press(self, key: str) -> None:
        self.stats.keys_pressed[key] = self.stats.keys_pressed.get(key, 0) + 1
        if self.faults.get("ignore_key") and self.faults["ignore_key"].get("key") == key:
            return
        eff = self.sc["hotkeys"].get(key)
        if not eff:
            return
        group = eff.get("group")
        if group and self.group_ready.get(group, -1) > self.t:
            self.stats.exhausted += 1
            self.say_msg("Você está exausto.")
            return
        mana = eff.get("mana", 0)
        if mana > self.mana:
            self.say_msg("Mana insuficiente.")
            return
        item = eff.get("item")
        if item and self.inventory.get(item, 0) <= 0:
            self.say_msg(f"Você não possui {item}.")
            return
        typ = eff["type"]
        if typ == "attack":
            tgt = self.creatures.get(self.target or "")
            if not tgt or self.pos.dist(tgt.pos) > eff["range"]:
                self.say_msg("Alvo fora de alcance.")
                return
            self._damage(tgt, self.rng.randint(*eff["damage"]))
        elif typ == "area":
            for c in list(self.creatures.values()):
                if c.pos.z == self.pos.z and self.pos.dist(c.pos) <= eff["radius"]:
                    if c.is_player:
                        self.stats.pvp_incidents += 1
                        self.say_msg(f"Você atingiu o jogador {c.name}!")
                    else:
                        self._damage(c, self.rng.randint(*eff["damage"]))
            self.combat_until = max(self.combat_until, self.t + self.sc["character"]["combat_lock_s"])
        elif typ in ("heal", "potion"):
            if eff["resource"] == "hp":
                self.hp = min(self.hp_max, self.hp + eff["amount"])
            else:
                self.mana = min(self.mana_max, self.mana + eff["amount"])
        elif typ == "food":
            if self.food_until - self.t > 600:
                self.say_msg("Você está cheio.")
                return
            self.food_until = max(self.food_until, self.t) + eff["seconds"]
        elif typ == "train":
            self._gain_skill(eff.get("skill","magic"),10)
        self.mana -= mana
        if item:
            self._take(item, 1)
        if group:
            self.group_ready[group] = self.t + self.sc["cooldowns"].get(group, 1.0)

    def _take(self, item: str, n: int) -> None:
        self.inventory[item] = self.inventory.get(item, 0) - n
        if self.inventory[item] <= 0:
            del self.inventory[item]

    def _walk_to(self, dest: Position) -> None:
        if dest.z != self.pos.z:
            self.say_msg("Não há caminho.")
            return
        path = self._bfs(self.pos, dest)
        if path is None:
            self.walk_path.clear()
            self.walk_dest = None
            self.say_msg("Não há caminho.")
            return
        self.walk_path = deque(path)
        self.walk_dest = dest

    def _bfs(self, start: Position, dest: Position, limit: int = 4000):
        if start == dest:
            return []
        if not self.walkable(dest, ignore_creatures=True):
            return None
        prev = {start: None}
        q = deque([start])
        n = 0
        while q and n < limit:
            cur = q.popleft()
            n += 1
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if dx == dy == 0:
                        continue
                    nxt = cur.offset(dx, dy)
                    if nxt in prev:
                        continue
                    if nxt != dest and not self.walkable(nxt):
                        continue
                    if nxt == dest and not self.walkable(nxt, ignore_creatures=True):
                        continue
                    # só atravessa link se for o destino
                    if nxt in self.links and nxt != dest:
                        continue
                    prev[nxt] = cur
                    if nxt == dest:
                        path = []
                        node = nxt
                        while node != start:
                            path.append(node)
                            node = prev[node]
                        return list(reversed(path))
                    q.append(nxt)
        return None

    def _use_at(self, p: Position) -> None:
        if self.pos.dist(p) > 1:
            self.say_msg("Muito longe.")
            return
        here = [c for c in self.corpses.values() if c.pos == p]
        if here:   # abre o corpo do topo (mais recente), como num empilhamento real
            self.open_corpse = max(here, key=lambda c: c.created).id
            return
        if [p.x, p.y, p.z] in self.sc["depots"]:
            self.depot_open = True
            return
        if p in self.links:
            self.pos = self.links[p]
            return
        self.say_msg("Você não pode usar isto.")

    def _move_item(self, item: str, count: int, src: str, dst: str) -> None:
        if src.startswith("corpse:"):
            cid = src.split(":", 1)[1]
            corpse = self.corpses.get(cid)
            if not corpse or self.open_corpse != cid or self.pos.dist(corpse.pos) > 1:
                self.say_msg("Recipiente não está aberto.")
                return
            have = corpse.items.get(item, 0)
            n = min(have, count)
            if n <= 0:
                return
            if item == "gold":
                self.money += n
            else:
                w = self.sc["items"].get(item, 1.0) * n
                if w > self.free_cap():
                    self.say_msg("Você não pode carregar este objeto. Capacidade insuficiente.")
                    return
                self.inventory[item] = self.inventory.get(item, 0) + n
            corpse.items[item] = have - n
            if corpse.items[item] <= 0:
                del corpse.items[item]
        elif src == "backpack" and dst == "depot":
            if not self.depot_open:
                self.say_msg("Depósito não está aberto.")
                return
            n = min(self.inventory.get(item, 0), count)
            if n <= 0:
                return
            self._take(item, n)
            self.depot[item] = self.depot.get(item, 0) + n
        elif src == "backpack" and dst == "ground":
            n = min(self.inventory.get(item, 0), count)
            if n > 0:
                self._take(item, n)
        else:
            self.say_msg("Movimento não suportado.")

    def _npc_near(self) -> Optional[str]:
        for name, n in self.sc["npcs"].items():
            if self.pos.dist(Position.of(n["pos"])) <= 3:
                return name
        return None

    def _npc_reply(self, npc: str, text: str) -> None:
        if self.faults.get("npc_silent"):
            return
        if self.faults.get("npc_weird"):
            self.say_msg(f"{npc}: Hmm? Não estou atendendo agora.")
            return
        self.say_msg(f"{npc}: {text}")

    def _say(self, text: str) -> None:
        t = text.strip().lower()
        npc = self._npc_near()
        if not npc:
            return
        info = self.sc["npcs"][npc]
        if t in ("hi", "hello", "oi"):
            self.npc_talking = npc
            self._npc_reply(npc, f"Olá, {self.name}. Diga trade para negociar.")
        elif self.npc_talking != npc:
            return
        elif t == "trade":
            if self.faults.get("npc_silent") or self.faults.get("npc_weird"):
                self._npc_reply(npc, "...")
                return
            self.trade_open = True
            self._npc_reply(npc, "Veja minhas ofertas.")
        elif t == "deposit all" and info.get("bank"):
            self.npc_pending = "deposit_all"
            self._npc_reply(npc, f"Depositar {self.money} moedas? (yes)")
        elif t == "yes" and self.npc_pending == "deposit_all":
            self.bank += self.money
            self.money = 0
            self.npc_pending = None
            self._npc_reply(npc, "Depósito realizado.")
        elif t == "bye":
            self.npc_talking = None
            self.trade_open = False
            self._npc_reply(npc, "Até logo.")

    def _offers(self) -> dict:
        npc = self.npc_talking
        if not npc:
            return {}
        offers = dict(self.sc["npcs"][npc]["offers"])
        f = self.faults.get("price_increase")
        if f:
            offers = {k: [None if b is None else int(b * f["factor"]), s] for k, (b, s) in offers.items()}
        return offers

    def _trade_buy(self, item: str, count: int) -> None:
        if not self.trade_open:
            self.say_msg("Janela de comércio fechada.")
            return
        off = self._offers().get(item)
        if not off or off[0] is None:
            self.say_msg("O NPC não vende este item.")
            return
        total = off[0] * count
        if total > self.money:
            self.say_msg("Você não tem dinheiro suficiente.")
            return
        w = self.sc["items"].get(item, 1.0) * count
        if w > self.free_cap():
            self.say_msg("Capacidade insuficiente.")
            return
        deliver = count
        charge = total
        if self.faults.get("trade_partial"):
            deliver = count // 2
            charge = off[0] * deliver
        if self.faults.get("trade_no_delivery"):
            deliver = 0
        self.money -= charge
        if deliver:
            self.inventory[item] = self.inventory.get(item, 0) + deliver
        self.say_msg(f"Você comprou {deliver}x {item} por {charge} moedas.")

    def _trade_sell(self, item: str, count: int) -> None:
        if not self.trade_open:
            self.say_msg("Janela de comércio fechada.")
            return
        off = self._offers().get(item)
        if not off or off[1] is None:
            self.say_msg("O NPC não compra este item.")
            return
        n = min(count, self.inventory.get(item, 0))
        if n <= 0:
            return
        self._take(item, n)
        self.money += off[1] * n
        self.say_msg(f"Você vendeu {n}x {item} por {off[1] * n} moedas.")

    # ------------------------------------------------------------ combate
    def _gain_skill(self, skill, amount):
        pct=self.skill_progress_by_skill.get(skill,0)+amount
        if pct>=100:
            self.skills[skill]=self.skills.get(skill,0)+int(pct//100)
        self.skill_progress_by_skill[skill]=pct%100

    def _damage(self, c: SimCreature, dmg: float) -> None:
        c.hp -= dmg
        if c.hp <= 0:
            self._kill(c)

    def _kill(self, c: SimCreature) -> None:
        self.creatures.pop(c.id, None)
        if self.target == c.id:
            self.target = None
        self.stats.kills += 1
        self.experience += c.ctype.get("exp", 0)
        items = {}
        for item, chance, maxn in c.ctype.get("loot", []):
            if self.rng.random() < chance:
                items[item] = self.rng.randint(1, maxn)
        cid = self._nid("k")
        self.corpses[cid] = SimCorpse(cid, c.pos, items, self.t)
        if c.spawn_index is not None:
            sp = self.sc["spawns"][c.spawn_index]
            self._respawn_at[c.spawn_index] = self.t + sp["respawn"]

    def _hurt_player(self, dmg: float) -> None:
        self.hp -= dmg
        self.stats.damage_taken += dmg
        if self.hp <= 0:
            self.hp = 0
            self.dead = True
            self.online = False
            self.say_msg("Você morreu.")

    def _creature_step(self, c: SimCreature) -> None:
        if c.is_player:
            if c.wander and self.t >= c.next_move:
                c.next_move = self.t + 1.0
                dx, dy = self.rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1), (0, 0)])
                n = c.pos.offset(dx, dy)
                if self.walkable(n, for_creature=True) and n != self.pos:
                    c.pos = n
            return
        if c.pos.z != self.pos.z or not self.online:
            return
        d = c.pos.dist(self.pos)
        if d > self.sc["aggro_range"]:
            return
        if d <= 1:
            if self.t >= c.next_attack:
                c.next_attack = self.t + c.ctype["interval"]
                self._hurt_player(self.rng.randint(*c.ctype["damage"]))
                if self.equipment.get("shield"):
                    self._gain_skill("shielding",2)
                self.combat_until = max(self.combat_until, self.t + self.sc["character"]["combat_lock_s"])
            return
        if self.t < c.next_move:
            return
        c.next_move = self.t + c.ctype["speed"]
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                n = c.pos.offset(dx, dy)
                if (dx or dy) and self.walkable(n, for_creature=True) and n != self.pos:
                    nd = n.dist(self.pos) * 10 + n.manhattan(self.pos)
                    if best is None or nd < best[0]:
                        best = (nd, n)
        if best:
            c.pos = best[1]

    # --------------------------------------------------------------- passo
    def step(self, dt: float) -> None:
        self.t += dt
        if self.exercise_active and self.online and not self.dead:
            item,skill,last=self.exercise_active
            if self.item_charges.get(item,0)<=0:
                self.exercise_active=None
            elif self.t-last>=2:
                self.item_charges[item]-=1
                self._gain_skill(skill,10)
                self.exercise_active=(item,skill,self.t)
        due = [q for q in self.queue if q.at <= self.t]
        self.queue = [q for q in self.queue if q.at > self.t]
        for q in due:
            self._apply(q.cmd)
        if not self.online or self.dead:
            return
        self.stamina = max(0.0, self.stamina - dt / 60.0)
        # caminhada
        if self.walk_path and self.t >= self.next_step:
            nxt = self.walk_path[0]
            if self.walkable(nxt) or (nxt in self.links and self.walkable(nxt, ignore_creatures=True)):
                self.walk_path.popleft()
                self.pos = nxt
                self.next_step = self.t + self.sc["character"]["step_time"]
                if self.pos in self.links:
                    self.pos = self.links[self.pos]
                    self.walk_path.clear()
            else:
                dest = self.walk_dest
                self.walk_path.clear()
                if dest is not None:
                    path = self._bfs(self.pos, dest)
                    if path:
                        self.walk_path = deque(path)
                    else:
                        self.say_msg("Não há caminho.")
        # dano de tile
        dps = self.sc["damage_tiles"].get(self.tile(self.pos))
        if dps:
            self._dmg_acc += dps * dt
            if self._dmg_acc >= 1:
                d = int(self._dmg_acc)
                self._dmg_acc -= d
                self._hurt_player(d)
        # regeneração (somente alimentado)
        if self.t < self.food_until:
            reg = self.sc["character"]["regen"]
            self.hp = min(self.hp_max, self.hp + reg["hp"] * dt)
            self.mana = min(self.mana_max, self.mana + reg["mana"] * dt)
        # ataque corpo a corpo automático
        tgt = self.creatures.get(self.target or "")
        if tgt is None:
            self.target = None
        elif tgt.pos.dist(self.pos) <= (7 if self.sc.get("training_weapon_skills",{}).get(self.equipment.get("weapon"))=="distance" else 1) and self.t >= self.next_melee:
            self.next_melee = self.t + self.sc["character"]["melee_interval"]
            self._damage(tgt, self.rng.randint(*self.sc["character"]["melee"]))
            skill=self.sc.get("training_weapon_skills",{}).get(self.equipment.get("weapon"))
            if not self.equipment.get("weapon"): skill="fist"
            if skill: self._gain_skill(skill,5)
        for c in list(self.creatures.values()):
            self._creature_step(c)
        # corpos se decompõem
        for cid, c in list(self.corpses.items()):
            if self.t - c.created > self.sc["corpse_decay_s"]:
                del self.corpses[cid]
                if self.open_corpse == cid:
                    self.open_corpse = None
        for idx, at in list(self._respawn_at.items()):
            if self.t >= at:
                self._spawn(idx)
        # NPC encerra conversa se o personagem se afastar
        if self.npc_talking and self._npc_near() != self.npc_talking:
            self.npc_talking = None
            self.trade_open = False

    def drain_messages(self) -> list:
        m, self.messages = self.messages, []
        return m
