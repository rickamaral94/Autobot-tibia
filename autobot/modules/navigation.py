"""Navegação por waypoints, detecção de ausência de progresso e gravação de rotas."""
from __future__ import annotations

import random
from typing import Optional

from ..config.models import Route, Waypoint
from ..core.commands import Command, Kind, Priority
from ..core.proc import Proc, ProcFail
from ..core.types import Position
from .pathfinding import find_path


def _moved_closer(dest: Position):
    def verify(base, cur):
        if not (base.position.known and cur.position.known):
            return None
        a, b = base.position.value, cur.position.value
        if b.z != a.z or b.dist(dest) < a.dist(dest) or b == dest:
            return True
        return None
    return verify


class RouteRunner:
    """Percorre uma rota conhecida. Nunca improvisa caminhos novos: em caso de
    obstáculo faz recuperação limitada e depois falha com motivo."""

    def __init__(self, ctx, route: Route, source: str = "navegacao",
                 priority: Priority = Priority.NAVIGATION, start_index: int = 0,
                 stuck_s: float = 6.0, max_recoveries: int = 3, max_deviation: int = 12,
                 seed: int = 7):
        self.ctx = ctx
        self.route = route
        self.source = source
        self.priority = priority
        self.index = start_index
        self.stuck_s = stuck_s
        self.max_recoveries = max_recoveries
        self.max_deviation = max_deviation
        self.status = "running"
        self.reason = ""
        self.rng = random.Random(seed)
        self.laps = 0
        self.started_at = ctx.now()
        self._recorded = False
        self._reset_wp()

    # ------------------------------------------------------------------
    def _reset_wp(self) -> None:
        self.best: Optional[int] = None
        self.last_progress_t = self.ctx.now()
        self.issued_t: Optional[float] = None
        self.recoveries = 0
        self.wp_start_z: Optional[int] = None
        self.wait_start: Optional[float] = None
        self.said = False
        self.npc_line = 0

    def reset_progress(self) -> None:
        """Chamado ao retomar a rota depois de uma interrupção (combate, loot)."""
        self.last_progress_t = self.ctx.now()
        self.best = None
        self.issued_t = None

    @property
    def current(self) -> Optional[Waypoint]:
        if 0 <= self.index < len(self.route.waypoints):
            return self.route.waypoints[self.index]
        return None

    def nearest_index(self, pos: Position, max_dist: int = 15) -> Optional[int]:
        best = None
        for i, wp in enumerate(self.route.waypoints):
            p = wp.position()
            if p is None or p.z != pos.z:
                continue
            d = p.dist(pos)
            if d <= max_dist and (best is None or d < best[0]):
                best = (d, i)
        return best[1] if best else None

    def _segment_len(self, target: Position) -> int:
        """Comprimento do trecho waypoint anterior -> atual (0 se não houver)."""
        for j in range(self.index - 1, -1, -1):
            p = self.route.waypoints[j].position()
            if p is not None:
                return p.dist(target) if p.z == target.z else 0
        return 0

    def _advance(self) -> None:
        self.index += 1
        if self.index >= len(self.route.waypoints):
            if self.route.loop:
                self.index = 0
                self.laps += 1
            else:
                self.status = "done"
                planner = getattr(self.ctx, "planner", None)
                configured = any(r is self.route for r in self.ctx.bundle.routes.values())
                if planner and configured and not self.ctx.arbiter.observe and not self._recorded:
                    planner.memory.add("route", self.route.name, 1, self.ctx.now() - self.started_at)
                    self._recorded = True
        self._reset_wp()

    def _fail(self, reason: str) -> None:
        self.status = "failed"
        self.reason = reason
        self.ctx.log.alert(self.ctx.now(), f"Rota '{self.route.name}' falhou no waypoint "
                           f"{self.index}: {reason}")

    def _cmd(self, kind: Kind, reason: str, verify=None, key=None, **payload) -> Command:
        return Command(kind, self.priority, self.source, reason, payload=payload, verify=verify,
                       verify_timeout=3.0, key=key)

    # ------------------------------------------------------------------
    def tick(self) -> Optional[Command]:
        if self.status != "running":
            return None
        ctx = self.ctx
        wp = self.current
        if wp is None:
            self.status = "done"
            return None
        now = ctx.now()
        if wp.type == "label":
            self._advance()
            return self.tick()
        if wp.type == "wait":
            if self.wait_start is None:
                self.wait_start = now
            if now - self.wait_start >= (wp.seconds or 0):
                self._advance()
            return None
        if wp.type == "say":
            if self.said:
                self._advance()
                return None
            self.said = True
            return self._cmd(Kind.SAY, f"rota: falar '{wp.text}'", text=wp.text)
        if wp.type == "npc":
            lines = wp.lines or []
            if self.npc_line >= len(lines):
                self._advance()
                return None
            if self.wait_start is None or now - self.wait_start >= 1.5:
                self.wait_start = now
                line = lines[self.npc_line]
                self.npc_line += 1
                return self._cmd(Kind.SAY, f"rota: NPC '{line}'", text=line)
            return None
        pos = ctx.pos()
        if pos is None or not ctx.health.is_ok("position"):
            return None   # sem posição confiável não navega
        target = wp.position()
        if self.wp_start_z is None:
            self.wp_start_z = pos.z
        # mudança de andar concluída?
        if wp.type in ("floor_change", "use"):
            exp_z = wp.expect_z
            if (exp_z is not None and pos.z == exp_z) or (exp_z is None and pos.z != self.wp_start_z):
                ctx.log.emit(now, "navegacao", f"Mudança de andar confirmada: {pos}")
                self._advance()
                return None
        elif pos.z != target.z:
            self._fail(f"andar inesperado {pos.z} (esperado {target.z})")
            return None
        if pos.z == target.z and pos.dist(target) > self._segment_len(target) + self.max_deviation:
            self._fail(f"desvio excessivo: {pos} está a {pos.dist(target)} tiles de {target}")
            return None
        d = pos.dist(target)
        if wp.type == "walk" and d <= wp.tolerance:
            self._advance()
            return None
        known = ctx.profile.navigation.known_tiles or ctx.snap.extra.get("walkable_tiles", [])
        if wp.type == "walk" and known:
            occupied = [c.pos for c in (ctx.snap.creatures.value or []) if c.pos is not None]
            forbidden = [Position.of(p) for p in known if ctx.in_danger_zone(Position.of(p), forbidden_only=True)]
            blocked = [*occupied, *forbidden, *ctx.snap.extra.get("blocked_tiles", [])]
            path = find_path(pos, target, known, blocked, wp.tolerance,
                             ctx.profile.navigation.max_search_nodes)
            if path is None:
                self._fail("nenhum caminho no mapa conhecido (obstáculo ou destino desconhecido)")
                return None
            if self.issued_t is None or now - self.issued_t >= ctx.profile.navigation.tile_seconds:
                self.issued_t = now
                nxt = path[1] if len(path) > 1 else path[0]
                return self._cmd(Kind.STEP, "replanejamento no mapa conhecido", dx=nxt.x-pos.x, dy=nxt.y-pos.y,
                                 verify=_moved_closer(nxt), key=f"path:{self.source}")
            return None
        # progresso
        if self.best is None or d < self.best:
            self.best = d
            self.last_progress_t = now
        if now - self.last_progress_t > self.stuck_s:
            self.recoveries += 1
            if self.recoveries > self.max_recoveries:
                self._fail(f"sem progresso até {target} (obstáculo?)")
                return None
            self.last_progress_t = now
            self.best = None
            dx, dy = self.rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1)])
            ctx.log.emit(now, "navegacao", f"Sem progresso; recuperação {self.recoveries}/"
                         f"{self.max_recoveries}: passo ({dx},{dy})", level="aviso")
            self.issued_t = now
            return self._cmd(Kind.STEP, "recuperação de obstáculo", dx=dx, dy=dy)
        if wp.type == "use" and d <= 1:
            if self.issued_t is None or now - self.issued_t > 2.0:
                self.issued_t = now
                return self._cmd(Kind.USE_AT, f"rota: usar {target}", pos=target)
            return None
        if self.issued_t is None or (now - self.issued_t > 1.5 and now - self.last_progress_t > 1.0):
            self.issued_t = now
            return self._cmd(Kind.WALK_TO, f"rota '{self.route.name}' wp {self.index} -> {target}",
                             verify=_moved_closer(target), key=f"walk:{self.source}", pos=target)
        return None


def walk_to(ctx, dest: Position, tolerance: int = 0, source: str = "navegacao",
            priority: Priority = Priority.NAVIGATION, timeout: float = 120.0) -> Proc:
    """Procedimento: caminha até `dest` no mesmo andar com detecção de bloqueio."""
    if ctx.in_danger_zone(dest, forbidden_only=True):
        raise ProcFail(f"destino {dest} está em zona proibida")
    route = Route(name=f"ir_para_{dest.x}_{dest.y}_{dest.z}", waypoints=[
        Waypoint(type="walk", pos=[dest.x, dest.y, dest.z], tolerance=tolerance)])
    runner = RouteRunner(ctx, route, source=source, priority=priority, max_deviation=60)
    t0 = ctx.now()
    while runner.status == "running":
        if ctx.now() - t0 > timeout:
            raise ProcFail(f"tempo esgotado indo para {dest}")
        yield runner.tick()
    if runner.status == "failed":
        raise ProcFail(runner.reason)


def follow_route(ctx, route: Route, source: str, priority: Priority = Priority.NAVIGATION,
                 resume_nearest: bool = True, max_resumes: int = 2) -> Proc:
    """Segue uma rota conhecida; em falha tenta retomar pelo waypoint conhecido mais
    próximo um número limitado de vezes."""
    pos = ctx.pos()
    start = 0
    runner = RouteRunner(ctx, route, source=source, priority=priority)
    if resume_nearest and pos is not None:
        idx = runner.nearest_index(pos)
        if idx is not None:
            start = idx
    runner.index = start
    resumes = 0
    while True:
        while runner.status == "running":
            yield runner.tick()
        if runner.status == "done":
            return True
        resumes += 1
        pos = ctx.pos()
        idx = runner.nearest_index(pos) if pos else None
        if resumes > max_resumes or idx is None:
            raise ProcFail(f"rota '{route.name}': {runner.reason}")
        ctx.log.emit(ctx.now(), "navegacao", f"Retomando rota '{route.name}' pelo waypoint "
                     f"conhecido {idx} ({resumes}/{max_resumes})", level="aviso")
        runner = RouteRunner(ctx, route, source=source, priority=priority, start_index=idx,
                             seed=7 + resumes)


class RouteRecorder:
    """Grava waypoints a partir das posições observadas."""

    def __init__(self, name: str, min_step: int = 4):
        self.name = name
        self.min_step = min_step
        self.waypoints: list = []
        self.last: Optional[Position] = None

    def observe(self, pos: Optional[Position]) -> None:
        if pos is None:
            return
        if self.last is None:
            self.waypoints.append({"type": "walk", "pos": pos.to_dict()})
        elif pos.z != self.last.z:
            # o tile exato da escada/buraco não é observável: marcar para revisão
            self.waypoints.append({"type": "floor_change", "pos": self.last.to_dict(),
                                   "expect_z": pos.z, "tolerance": 1})
            self.waypoints.append({"type": "walk", "pos": pos.to_dict()})
        elif pos.dist(self.last) >= self.min_step or \
                pos.dist(Position.of(self.waypoints[-1]["pos"])) >= self.min_step:
            self.waypoints.append({"type": "walk", "pos": pos.to_dict()})
        else:
            return
        self.last = pos

    def add(self, wp: dict) -> None:
        self.waypoints.append(wp)

    def to_route(self, loop: bool = False) -> dict:
        return {"name": self.name, "loop": loop, "waypoints": list(self.waypoints)}
