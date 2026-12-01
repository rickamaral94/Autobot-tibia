"""Seleção de alvos, avaliação de risco, posicionamento e ataques."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..config.models import AttackRule, CreatureRule
from ..core.commands import Command, Kind, Priority
from ..core.types import Creature, Position


@dataclass
class Risk:
    near: int = 0
    attackers: int = 0
    danger_sum: int = 0
    avoid: list = field(default_factory=list)
    players: list = field(default_factory=list)
    unknown_players_pos: bool = False
    reasons: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"near": self.near, "attackers": self.attackers, "danger_sum": self.danger_sum,
                "avoid": self.avoid, "players": [p.name for p in self.players],
                "reasons": self.reasons}


class Combat:
    SOURCE = "combate"

    def __init__(self, ctx):
        self.ctx = ctx
        self.target_ref: Optional[str] = None
        self.target_since = 0.0
        self.last_switch = -1e9
        self.chase_start: Optional[float] = None
        self.attacks_used: dict = {}

    # ------------------------------------------------------------------
    def rule(self, c: Creature) -> Optional[CreatureRule]:
        if c.name is None:
            return None
        return self.ctx.profile.targeting.creatures.get(c.name)

    def assess(self) -> Risk:
        ctx = self.ctx
        r = Risk()
        pos = ctx.pos()
        snap = ctx.snap
        if pos is None or not ctx.health.is_ok("creatures"):
            return r
        for c in snap.monsters():
            # Um atacante sem posição conhecida continua representando risco.
            d = pos.dist(c.pos) if c.pos else 0
            rule = self.rule(c)
            if d <= 2:
                r.near += 1
            if c.attacking_me:
                r.attackers += 1
            if d <= 7:
                r.danger_sum += rule.danger if rule else 5
                if rule is None and c.name is not None and not ctx.profile.targeting.attack_unknown:
                    r.reasons.append(f"criatura não configurada: {c.name}")
                if rule and rule.action == "avoid":
                    r.avoid.append(c.name)
        r.players = snap.players()
        r.unknown_players_pos = any(p.pos is None for p in r.players)
        return r

    def _ignored(self, ref: str) -> bool:
        return self.ctx.bb.ignored_targets.get(ref, -1e9) > self.ctx.now()

    def _candidates(self, defensive: bool) -> list:
        ctx = self.ctx
        pos = ctx.pos()
        t = ctx.profile.targeting
        out = []
        for c in ctx.snap.monsters():
            if c.pos is None or self._ignored(c.ref):
                continue
            rule = self.rule(c)
            if rule is None:
                if not t.attack_unknown:
                    continue
                rule = CreatureRule(priority=0, danger=5)
            if rule.action != "attack":
                continue
            d = pos.dist(c.pos)
            if d > t.max_chase_distance:
                continue
            if defensive and not (c.attacking_me or d <= 1):
                continue
            if ctx.in_danger_zone(c.pos):
                continue
            if not defensive and ctx.in_hunt_area(pos) and not ctx.in_hunt_area(c.pos):
                continue
            score = rule.priority * 100 - d * 10 + (50 if c.attacking_me else 0) \
                - (c.hp_pct or 100) * 0.1
            planner = getattr(ctx, "planner", None)
            if planner:
                score += planner.target_bonus(c.name)
            out.append((score, c))
        out.sort(key=lambda x: -x[0])
        return out

    def current_target(self) -> Optional[Creature]:
        if not self.target_ref or not self.ctx.snap.creatures.known:
            return None
        for c in self.ctx.snap.creatures.value:
            if c.ref == self.target_ref:
                return c
        return None

    def has_targets(self, defensive: bool = False) -> bool:
        if not self.ctx.health.is_ok("creatures", "position"):
            return False
        return bool(self._candidates(defensive))

    # ------------------------------------------------------------------
    def _attack_cmd(self, c: Creature, reason: str) -> Command:
        ref = c.ref

        def verify(base, cur):
            if cur.target.known and cur.target.value == ref:
                return True
            return None
        return Command(Kind.ATTACK, Priority.COMBAT, self.SOURCE, reason, payload={"ref": ref},
                       verify=verify, verify_timeout=1.5, key=f"atacar:{ref}")

    def _adjacent_spot(self, me: Position, tpos: Position) -> Optional[Position]:
        ctx = self.ctx
        occupied = {c.pos for c in ctx.snap.creatures.value if c.pos is not None}
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                p = tpos.offset(dx, dy)
                if p in occupied or ctx.in_danger_zone(p):
                    continue
                d = me.dist(p)
                if best is None or d < best[0]:
                    best = (d, p)
        return best[1] if best else None

    def _retreat_spot(self, me: Position, tpos: Position, keep: int) -> Optional[Position]:
        ctx = self.ctx
        best = None
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                p = me.offset(dx, dy)
                if ctx.in_danger_zone(p) or (ctx.in_hunt_area(me) and not ctx.in_hunt_area(p)):
                    continue
                score = -abs(p.dist(tpos) - keep) * 10 - me.dist(p)
                if best is None or score > best[0]:
                    best = (score, p)
        return best[1] if best else None

    def _spell_ok(self, rule: AttackRule, risk: Risk, target: Optional[Creature]) -> Optional[str]:
        ctx = self.ctx
        me = ctx.pos()
        mana = ctx.snap.mana.value if ctx.snap.mana.known else None
        hp = ctx.hp_pct()
        if not rule.enabled:
            return "desativada"
        reserve = ctx.profile.autonomy.emergency_mana_reserve
        if mana is None or mana < max(rule.min_mana, (rule.mana_cost or 0) + reserve):
            return "mana insuficiente"
        if hp is None or hp < rule.min_hp_pct_to_use:
            return "vida baixa para atacar"
        if rule.consumes:
            n = ctx.snap.supply(rule.consumes)
            if not n:
                return f"sem {rule.consumes}"
        if ctx.arbiter.group_ready_in(rule.cooldown_group) > 0:
            return "cooldown"
        if rule.kind == "target":
            if target is None or target.pos is None or ctx.snap.target.value != target.ref:
                return "sem alvo confirmado"
            if me.dist(target.pos) > rule.range:
                return "fora de alcance"
            if rule.only_creatures and target.name not in rule.only_creatures:
                return "criatura não permitida para esta magia"
            return None
        # área: conta monstros e garante que nenhum jogador será atingido
        radius = rule.area_radius
        safety = rule.player_safety_radius or (radius + 1)
        if ctx.snap.extra.get("players_detectable") is not True:
            return "a percepção atual não distingue jogadores: ataque em área bloqueado"
        if risk.unknown_players_pos:
            return "jogador com posição desconhecida na tela"
        for p in risk.players:
            if me.dist(p.pos) <= safety:
                return f"jogador {p.name} perto ({me.dist(p.pos)} tiles)"
        n = sum(1 for c in ctx.snap.monsters() if c.pos and me.dist(c.pos) <= radius
                and (self.rule(c) is None or self.rule(c).action == "attack"))
        if n < rule.min_monsters:
            return f"{n} monstro(s) na área < {rule.min_monsters}"
        return None

    def propose(self, defensive: bool = False, priority: Priority = Priority.COMBAT) -> list:
        ctx = self.ctx
        if not ctx.health.is_ok("creatures", "position"):
            ctx.once("combat_perc", f"Combate suspenso: {ctx.health.why('creatures', 'position')}",
                     "aviso", 10)
            return []
        t = ctx.profile.targeting
        now = ctx.now()
        me = ctx.pos()
        cands = self._candidates(defensive)
        cur = self.current_target()
        if cur is not None and not any(c.ref == cur.ref for _, c in cands):
            self.target_ref = None
            self.chase_start = None
            if ctx.usable(ctx.snap.target) and ctx.snap.target.value == cur.ref:
                return [Command(Kind.STOP_ATTACK, priority, self.SOURCE,
                    "alvo deixou de ser permitido; interromper ataque",
                    verify=lambda b,c: True if ctx.usable(c.target) and not c.target.value else None,
                    key="combate:parar_alvo")]
            cur = None
        if cur is None:
            self.target_ref = None
            self.chase_start = None
        out = []
        # escolha do alvo com histerese de troca
        if cands:
            best = cands[0][1]
            if cur is None or (best.ref != cur.ref and now - self.last_switch > t.target_switch_cooldown_s
                               and cands[0][0] > self._score_of(cur, cands) + 30):
                self.target_ref = best.ref
                self.target_since = now
                self.last_switch = now
                self.chase_start = None
                cur = best
        elif cur is not None and not defensive:
            rule = self.rule(cur)
            if rule is None or rule.action != "attack":
                self.target_ref = None
                cur = None
        if cur is None:
            return out
        if getattr(ctx, "planner", None) and not ctx.arbiter.observe and ctx.snap.target.known \
                and ctx.snap.target.value == cur.ref:
            ctx.planner.engage(cur)
        if ctx.snap.target.value != cur.ref:
            out.append(self._attack_cmd(cur, f"alvo {cur.name} ({cur.hp_pct}%) a {me.dist(cur.pos)} tiles"))
        d = me.dist(cur.pos)
        # limite de perseguição
        if d > 1:
            if self.chase_start is None:
                self.chase_start = now
            elif now - self.chase_start > t.max_chase_seconds:
                ctx.bb.ignored_targets[cur.ref] = now + 30
                ctx.log.emit(now, "decisao", f"Perseguição a {cur.name} excedeu "
                             f"{t.max_chase_seconds}s; ignorando por 30s", level="aviso")
                self.target_ref = None
                return out
        else:
            self.chase_start = None
        # posicionamento
        risk = self.assess()
        if t.stance == "melee" and d > 1:
            spot = self._adjacent_spot(me, cur.pos)
            if spot is not None and self._should_move(spot):
                out.append(self._move_cmd(spot, priority, f"aproximar de {cur.name}"))
        elif t.stance == "distance" and (d < t.keep_distance or d > t.keep_distance + 1):
            spot = self._retreat_spot(me, cur.pos, t.keep_distance)
            if spot is not None and spot != me and self._should_move(spot):
                out.append(self._move_cmd(spot, priority,
                                          f"manter distância {t.keep_distance} de {cur.name}"))
        # magias/runas
        # regras de área têm preferência quando suas condições (monstros, jogadores) são satisfeitas
        feedback = getattr(ctx, "feedback", None)
        for rule in sorted(ctx.profile.attacks, key=lambda r:
                (0 if r.kind == "area" else 1, -feedback.attack_bonus(r) if feedback else 0)):
            why = self._spell_ok(rule, risk, cur)
            if why is not None:
                continue
            key = f"ataque:{rule.name}"
            if ctx.arbiter.is_pending(key) or ctx.arbiter.is_blocked(key):
                continue
            cost = rule.mana_cost
            tref = cur.ref
            item = rule.consumes

            def verify(base, curs, cost=cost, tref=tref, item=item):
                if cost and base.mana.known and curs.mana.known and \
                        base.mana.value - curs.mana.value >= 0.8 * cost:
                    return True
                if item and base.supply(item) is not None and (curs.supply(item) or 0) < base.supply(item):
                    return True
                for b in (base.creatures.value or []):
                    if b.ref == tref:
                        now_c = [c for c in (curs.creatures.value or []) if c.ref == tref]
                        if not now_c or (now_c[0].hp_pct or 0) < (b.hp_pct or 0):
                            return True
                return None
            out.append(Command(Kind.PRESS_KEY, priority, self.SOURCE, f"{rule.name} em {cur.name}",
                               payload={"key": rule.hotkey}, cooldown_group=rule.cooldown_group,
                               verify=verify, verify_timeout=1.5, key=key))
            self.attacks_used[rule.name] = self.attacks_used.get(rule.name, 0) + 1
            break
        return out

    def _should_move(self, spot: Position) -> bool:
        """Evita reenviar o mesmo deslocamento a cada tick."""
        last = getattr(self, "_last_move", None)
        now = self.ctx.now()
        return last is None or last[0] != spot or now - last[1] > 1.5

    def _move_cmd(self, spot: Position, priority: Priority, reason: str) -> Command:
        def cb(cmd, outcome):
            if outcome.value == "enviado":
                self._last_move = (spot, self.ctx.now())
        return Command(Kind.WALK_TO, priority, self.SOURCE, reason, payload={"pos": spot},
                       key="combate:posicionar", on_result=cb)

    def _score_of(self, c: Creature, cands: list) -> float:
        for s, x in cands:
            if x.ref == c.ref:
                return s
        return -1e9
