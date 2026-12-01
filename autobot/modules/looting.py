"""Coleta de loot: detecção de corpos, decisão por item, confirmação de movimentos."""
from __future__ import annotations

import math
from typing import Optional

from ..core.commands import Command, Kind, Priority
from ..core.proc import Proc, ProcFail, send, wait_until
from ..core.types import Corpse
from .navigation import walk_to
from .inventory import movement_confirmed


class Looting:
    SOURCE = "loot"

    def __init__(self, ctx):
        self.ctx = ctx
        self.seen: dict = {}             # ref -> criação; retém IDs mesmo fora da tela até expirar
        self.last_monsters: dict = {}     # ref -> (nome, pos)
        self.vanished: list = []          # [(t, nome, pos)]
        self.picked: dict = {}            # item -> quantidade coletada
        self.kills = 0

    # ------------------------------------------------------------------
    def decide(self, item: str) -> tuple:
        """Retorna (coletar: bool, motivo)."""
        L = self.ctx.profile.loot
        if item in L.ignore:
            return False, "na lista de ignorar"
        if item in L.pick or item in L.protected:
            return True, "na lista de coleta"
        if not L.pick_unknown:
            return False, "fora da lista de coleta"
        value = self.ctx.item_value(item)
        if value < L.min_value:
            return False, f"valor {value} < {L.min_value}"
        w = self.ctx.item_weight(item)
        if w is None:
            return False, "peso desconhecido"
        if w > 0 and value / w < L.min_value_per_oz:
            return False, f"valor/oz {value / w:.1f} < {L.min_value_per_oz}"
        return True, "valor suficiente"

    def observe(self) -> None:
        """Chamado a cada tick nos estados de caça; registra mortes e corpos novos."""
        ctx = self.ctx
        if not ctx.health.is_ok("creatures", "position"):
            return
        now = ctx.now()
        me = ctx.pos()
        current = {c.ref: (c.name, c.pos) for c in ctx.snap.monsters() if c.pos}
        for ref, (name, pos) in self.last_monsters.items():
            if ref not in current:
                self.vanished.append((now, name, pos))
        self.last_monsters = current
        self.vanished = [v for v in self.vanished if now - v[0] < 3.0]
        L = ctx.profile.loot
        if not ctx.usable(ctx.snap.corpses):
            return
        # Retém IDs fora da tela até expirar: reaparecer não significa um novo abate.
        self.seen = {ref: created for ref, created in self.seen.items()
                     if now - created <= L.max_corpse_age_s}
        ctx.bb.looted.intersection_update(self.seen)
        ctx.bb.ignored_targets = {ref: until for ref, until in ctx.bb.ignored_targets.items() if until > now}
        for corpse in ctx.snap.corpses.value:
            if corpse.ref in self.seen or now - corpse.created > L.max_corpse_age_s:
                continue
            self.seen[corpse.ref] = corpse.created
            match = next((v for v in self.vanished if v[2].dist(corpse.pos) <= 1), None)
            if match is None:
                continue   # corpo que não sabemos de onde veio: ignorar
            self.kills += 1
            if getattr(ctx, "planner", None) and not ctx.arbiter.observe:
                ctx.planner.killed(match[1])
            ctx.bb.last_kill_t = now
            ctx.bb.kills.append((now, corpse.pos, match[1]))
            ctx.bb.kills = ctx.bb.kills[-300:]
            rule = ctx.profile.targeting.creatures.get(match[1] or "")
            if not L.enabled or (rule is not None and not rule.loot):
                continue
            if me.dist(corpse.pos) > L.max_loot_distance or now - corpse.created > L.max_corpse_age_s:
                continue
            ctx.bb.loot_queue[corpse.ref] = {"corpse": corpse, "name": match[1], "t": corpse.created}
        # remove corpos velhos/desaparecidos
        visible = {c.ref for c in ctx.snap.corpses.value}
        for ref, info in list(ctx.bb.loot_queue.items()):
            if ref not in visible or now - info["t"] > L.max_corpse_age_s:
                del ctx.bb.loot_queue[ref]

    def pending(self) -> bool:
        return bool(self.ctx.bb.loot_queue)

    def next_corpse(self) -> Optional[Corpse]:
        me = self.ctx.pos()
        q = self.ctx.bb.loot_queue
        if not q or me is None:
            return None
        return min((i["corpse"] for i in q.values()), key=lambda c: me.dist(c.pos))

    # ------------------------------------------------------------------
    def _container(self, ref: str):
        s = self.ctx.snap
        if not self.ctx.usable(s.open_containers):
            return None
        for c in s.open_containers.value:
            if c.ref == ref:
                return c
        return None

    def loot_corpse(self, corpse: Corpse) -> Proc:
        ctx = self.ctx
        L = ctx.profile.loot
        t0 = ctx.now()
        cref = f"corpse:{corpse.ref}"
        try:
            yield from walk_to(ctx, corpse.pos, tolerance=1, source=self.SOURCE,
                               priority=Priority.LOOT, timeout=L.max_seconds_per_corpse)

            # Um clique de rota pode continuar caminhando mesmo após mudar de estado.
            # Não arrastar itens enquanto a posição ainda está mudando.
            stationary_pos, stationary_since = ctx.pos(), ctx.now()
            def stationary():
                nonlocal stationary_pos, stationary_since
                if ctx.pos() != stationary_pos:
                    stationary_pos, stationary_since = ctx.pos(), ctx.now()
                return ctx.now() - stationary_since >= 0.6
            yield from wait_until(ctx, stationary, 4, "caminhada ainda ativa durante a coleta")
            if ctx.pos() is None or ctx.pos().dist(corpse.pos) > 1:
                raise ProcFail("personagem se afastou do corpo antes da coleta")

            def opened(base, cur):
                return True if any(c.ref == cref for c in (cur.open_containers.value or [])) else None
            res = yield from send(ctx, Command(Kind.USE_AT, Priority.LOOT, self.SOURCE,
                                               "abrir corpo", payload={"pos": corpse.pos},
                                               verify=opened, verify_timeout=2.0,
                                               key=f"loot:abrir:{corpse.ref}"), retries=1)
            if res.value != "confirmado":
                raise ProcFail("corpo não abriu")
            attempts: dict = {}
            while True:
                if ctx.now() - t0 > L.max_seconds_per_corpse:
                    raise ProcFail("tempo máximo por corpo excedido")
                if not ctx.usable(ctx.snap.corpses) or ctx.now() - corpse.created > L.max_corpse_age_s or \
                        not any(c.ref == corpse.ref for c in (ctx.snap.corpses.value or [])):
                    raise ProcFail("corpo expirou/desapareceu antes do movimento")
                if ctx.pos() is None or ctx.pos().dist(corpse.pos) > 1:
                    raise ProcFail("personagem se afastou do corpo antes do movimento")
                cont = self._container(cref)
                if cont is None:
                    raise ProcFail("corpo fechou/desapareceu")
                todo = None
                for item, count in cont.items:
                    if attempts.get(item, 0) >= L.max_attempts_per_item:
                        continue
                    ok, why = self.decide(item)
                    if not ok:
                        continue
                    n = self._fit(item, count)
                    if cont.slots:
                        slot_count = max((s.count for s in cont.slots if s.item == item), default=0)
                        n = min(n, slot_count)
                    if n <= 0:
                        ctx.bb.flags["cap_full"] = True
                        ctx.once("cap_full", f"Capacidade insuficiente para {item}; "
                                 f"ignorado (itens protegidos nunca são descartados)", "aviso", 30)
                        attempts[item] = L.max_attempts_per_item
                        continue
                    todo = (item, n)
                    break
                if todo is None:
                    break
                item, n = todo
                attempts[item] = attempts.get(item, 0) + 1
                dst = L.containers.get(item, "backpack")

                def moved(base, cur, item=item, n=n, dst=dst):
                    return movement_confirmed(ctx, base, cur, cref, dst, item, n)
                def counted(_cmd, outcome, item=item, n=n):
                    if outcome.value == "confirmado":
                        self.picked[item] = self.picked.get(item, 0) + n
                        ctx.log.emit(ctx.now(), "loot", f"Coletado {n}x {item}")
                res = yield from send(ctx, Command(
                    Kind.MOVE_ITEM, Priority.LOOT, self.SOURCE, f"coletar {n}x {item}",
                    payload={"item": item, "count": n, "src": cref, "dst": dst},
                    verify=moved, verify_timeout=2.0, key=f"loot:{corpse.ref}:{item}", on_result=counted))
            yield from send(ctx, Command(Kind.CLOSE_WINDOW, Priority.LOOT, self.SOURCE,
                                         "fechar corpo", payload={"ref": cref}))
        finally:
            ctx.bb.loot_queue.pop(corpse.ref, None)
            ctx.bb.looted.add(corpse.ref)

    def _fit(self, item: str, count: int) -> int:
        ctx = self.ctx
        w = ctx.item_weight(item)
        if w == 0:
            return count
        cap = ctx.snap.capacity.value if ctx.snap.capacity.known else None
        if cap is None:
            return 0
        free = cap - ctx.profile.capacity.min_free
        if item in ctx.profile.loot.protected:
            free = cap   # item protegido pode usar a margem, mas nunca forçar descarte
        if w is None:
            return 0
        return max(0, min(count, int(math.floor(free / w))))


def loot_proc(ctx, looting: Looting) -> Proc:
    """Coleta todos os corpos da fila, mais próximo primeiro."""
    while True:
        corpse = looting.next_corpse()
        if corpse is None:
            return True
        try:
            yield from looting.loot_corpse(corpse)
        except ProcFail as f:
            if f.critical:
                raise
            ctx.log.emit(ctx.now(), "loot", f"Corpo {corpse.ref} abandonado: {f.reason}",
                         level="aviso")
        yield None


__all__ = ["Looting", "loot_proc", "wait_until"]
