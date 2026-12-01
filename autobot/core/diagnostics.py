"""Action failure diagnostics with bounded histories; never resends transactions."""
from __future__ import annotations

from collections import deque

from .commands import Kind, Outcome


def diagnose(cmd, outcome, snapshot, server):
    category, recovery = "unknown", "pause_and_inspect"
    if outcome == Outcome.BLOCKED_FOCUS:
        category, recovery = "focus", "wait_for_client_focus"
    elif outcome == Outcome.UNSUPPORTED:
        category, recovery = "capability", "configure_client_binding"
    elif cmd.kind in (Kind.TRADE_BUY, Kind.TRADE_SELL, Kind.MOVE_ITEM):
        category, recovery = "uncertain_transaction", "reconcile_inventory_and_money"
    elif cmd.kind in (Kind.STEP, Kind.WALK_TO):
        category, recovery = "navigation", "replan_known_map"
    elif cmd.kind == Kind.SAY:
        category, recovery = "npc", "check_dialogue_and_distance"
    elif cmd.kind == Kind.PRESS_KEY:
        rule = next((r for r in list(server[0].healing) + list(server[0].attacks)
                     if r.hotkey == cmd.payload.get("key")), None)
        if rule and snapshot.mana.known and snapshot.mana.value < max(rule.min_mana, rule.mana_cost or 0):
            category, recovery = "mana", "use_alternative_rule_or_recover"
        elif cmd.cooldown_group and snapshot.cooldowns.known and \
                snapshot.cooldowns.value.get(cmd.cooldown_group, 0) > 0:
            category, recovery = "cooldown", "wait_for_cooldown"
        else:
            category, recovery = "hotkey", "try_configured_fallback_with_repeat_limit"
    return {"category": category, "recovery": recovery, "outcome": outcome.value,
            "command": cmd.to_dict()}


class Diagnostics:
    def __init__(self, ctx, memory):
        self.ctx, self.memory = ctx, memory
        self.recent = deque(maxlen=30)
        self._seen = {}

    def observe(self, results, observe=False):
        if observe:
            return
        for cmd, outcome in results:
            if outcome not in (Outcome.FAILED, Outcome.ERROR, Outcome.UNSUPPORTED, Outcome.BLOCKED_FOCUS):
                continue
            now, key = self.ctx.now(), (cmd.dedup_key(), outcome)
            if len(self._seen) > 1000:
                self._seen = {k: t for k, t in self._seen.items() if now - t < 300}
            if now - self._seen.get(key, -1e9) < 5:
                continue
            self._seen[key] = now
            rec = diagnose(cmd, outcome, self.ctx.snap, (self.ctx.profile, self.ctx.server))
            rec.update(t=now, state=self.ctx.bb.flags.get("state"))
            self.recent.append(rec)
            self.ctx.log.emit(now, "diagnostico", f"{rec['category']}: {rec['recovery']}", diagnosis=rec)
            self.memory.incident({**rec, "snapshot": self.ctx.snap.to_dict()})
