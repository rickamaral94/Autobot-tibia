"""Bounded A* over known tiles. Unknown tiles are never traversed."""
from __future__ import annotations

import heapq
import itertools

from ..core.types import Position


def find_path(start: Position, goal: Position, known, blocked=(), tolerance=0, max_nodes=10000):
    if start.z != goal.z:
        return None  # floor changes remain explicit actions in the waypoint route
    allowed = {Position.of(p) for p in known}
    blocked = {Position.of(p) for p in blocked}
    if start not in allowed:
        return None
    seq, queue, cost, parent = itertools.count(), [], {start: 0}, {}
    heapq.heappush(queue, (start.dist(goal), next(seq), start))
    visited = set()
    while queue and len(visited) < max_nodes:
        _, _, at = heapq.heappop(queue)
        if at in visited:
            continue
        visited.add(at)
        if at.dist(goal) <= tolerance:
            result = [at]
            while at in parent:
                at = parent[at]
                result.append(at)
            return list(reversed(result))
        # Cardinal movement avoids corner cutting and works with default step keys.
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            nxt = at.offset(dx, dy)
            if nxt not in allowed or nxt in blocked:
                continue
            new_cost = cost[at] + 1
            if new_cost < cost.get(nxt, float("inf")):
                cost[nxt], parent[nxt] = new_cost, at
                heapq.heappush(queue, (new_cost + nxt.manhattan(goal), next(seq), nxt))
    return None
