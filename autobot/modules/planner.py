"""Measured resource horizon and conservative risk estimates; no game constants."""
from __future__ import annotations

from collections import deque


class Planner:
    ACTIVE = {"CACAR", "COLETAR", "EMERGENCIA"}

    def __init__(self, ctx, memory):
        self.ctx, self.memory = ctx, memory
        self.cfg = ctx.profile.autonomy
        self.hunt_seconds = 0.0
        self.consumed = {}
        self.history = memory.stats("supply")
        self.previous = None
        self.losses = deque()
        self.recent_consumption = deque()
        self._recent_seconds = 0.0
        self._recent_counts = {}
        self.decision = {}
        self._persist_t = 0.0
        self._saved_seconds = 0.0
        self._saved_counts = {}
        self.encounters = memory.stats("encounter")
        self._engaged = None
        self._finished = False
        self._route_cache = {}
        self._route_revision = -1
        self._route_cache_time = -1e9

    def update(self, state, observe=False):
        ctx, s, now = self.ctx, self.ctx.snap, self.ctx.now()
        current = (now, state, s)
        previous, self.previous = self.previous, current
        if not self.cfg.enabled or observe or previous is None:
            return
        pt, ps, old = previous
        dt = now - pt
        if state not in self.ACTIVE or ps not in self.ACTIVE or not 0 < dt <= 2 \
                or not ctx.health.is_ok("vitals", "inventory"):
            self.losses.clear()
            return
        self.hunt_seconds += dt
        consumed = {}
        if old.supplies.known:
            for item in ctx.profile.supplies:
                delta = max(0, (old.supply(item) or 0) - (s.supply(item) or 0))
                self.consumed[item] = self.consumed.get(item, 0) + delta
                consumed[item] = delta
        self.recent_consumption.append((now, dt, consumed))
        self._recent_seconds += dt
        for item, count in consumed.items():
            self._recent_counts[item] = self._recent_counts.get(item, 0) + count
        self._expire_recent()
        if old.hp.known and s.hp.known:
            self.losses.append((now, max(0, old.hp.value - s.hp.value), dt))
        while self.losses and now - self.losses[0][0] > self.cfg.risk_window_seconds:
            self.losses.popleft()
        if now - self._persist_t >= 30:
            self.flush()

    def flush(self):
        elapsed = self.hunt_seconds - self._saved_seconds
        if elapsed <= 0:
            return
        for item in self.ctx.profile.supplies:
            count = self.consumed.get(item, 0)
            self.memory.add("supply", item, count - self._saved_counts.get(item, 0), elapsed)
            self._saved_counts[item] = count
        self._saved_seconds = self.hunt_seconds
        self._persist_t = self.ctx.now()

    def rates(self):
        rates = {}
        self._expire_recent()
        recent_seconds = self._recent_seconds
        for item in self.ctx.profile.supplies:
            h = self.history.get(item, {})
            seconds = h.get("seconds", 0) + self.hunt_seconds
            amount = h.get("amount", 0) + self.consumed.get(item, 0)
            rate = amount / seconds if seconds >= self.cfg.learning_min_seconds and seconds > 0 else 0
            if recent_seconds >= self.cfg.learning_min_seconds:
                rate = max(rate, self._recent_counts.get(item, 0) / recent_seconds)
            if rate > 0:
                rates[item] = rate * self.cfg.consumption_margin
        return rates

    def _expire_recent(self):
        while self.recent_consumption and self.ctx.now() - self.recent_consumption[0][0] > self.cfg.recent_consumption_window_s:
            _t, seconds, counts = self.recent_consumption.popleft()
            self._recent_seconds -= seconds
            for item, count in counts.items():
                self._recent_counts[item] -= count

    def return_seconds(self):
        route = self.ctx.bundle.routes["to_town"].name
        revision = self.memory.revision("route")
        if revision != self._route_revision or self.ctx.now() - self._route_cache_time >= 5:
            self._route_cache = self.memory.stats("route")
            self._route_revision, self._route_cache_time = revision, self.ctx.now()
        measured = self._route_cache.get(route)
        # Use the more conservative of configured estimate and historical mean.
        estimate = self.cfg.return_seconds
        if measured and measured["samples"]:
            estimate = max(estimate, measured["seconds"] / measured["samples"] * 1.25)
        return estimate + self.cfg.return_margin_seconds

    def evaluate(self):
        ctx, s = self.ctx, self.ctx.snap
        horizon, remaining, reason = self.return_seconds(), {}, None
        if self.cfg.enabled and ctx.health.is_ok("inventory"):
            for item, rate in self.rates().items():
                rule = ctx.profile.supplies[item]
                remaining[item] = max(0, s.supply(item) - rule.return_below) / rate
                if remaining[item] <= horizon and reason is None:
                    reason = f"planejador: {item} dura {remaining[item]:.0f}s; retorno e margem exigem {horizon:.0f}s"
        loss_seconds = sum(x[2] for x in self.losses)
        damage_rate = sum(x[1] for x in self.losses) / loss_seconds if loss_seconds >= 2 else 0
        survival = s.hp.value / damage_rate if damage_rate > 0 and s.hp.known else None
        retreat = self.cfg.enabled and survival is not None and \
            survival <= self.cfg.retreat_below_survival_seconds
        self.decision = {"return_seconds": round(horizon, 1), "supply_seconds": {k: round(v, 1) for k, v in remaining.items()},
                         "observed_loss_per_second": round(damage_rate, 2),
                         "survival_estimate_seconds": round(survival, 1) if survival is not None else None,
                         "retreat": retreat, "return_reason": reason,
                         "consumption_window_seconds": self.cfg.recent_consumption_window_s,
                         "learning_seconds": round(self.hunt_seconds, 1)}
        return self.decision

    def engage(self, creature):
        if self._engaged is None or self._engaged[0] != creature.ref:
            self._engaged = (creature.ref, creature.name, self.ctx.now())

    def killed(self, name):
        if self._engaged and self._engaged[1] == name:
            duration = self.ctx.now() - self._engaged[2]
            if duration > 0:
                self.memory.add("encounter", name, 1, duration)
                self.encounters = self.memory.stats("encounter")
            self._engaged = None

    def target_bonus(self, name):
        h = self.encounters.get(name)
        if not self.cfg.adaptive_targeting or not h or h["samples"] < self.cfg.min_encounters:
            return 0
        # At most 20 points: cannot override a configured priority difference (100).
        return min(20.0, 20.0 / max(1, h["seconds"] / h["samples"]))

    def suggestions(self):
        out = []
        for name, h in self.encounters.items():
            if h["samples"] >= self.cfg.min_encounters:
                out.append(f"{name}: {h['seconds']/h['samples']:.1f}s por combate em {h['samples']} encontros observados")
        return out
