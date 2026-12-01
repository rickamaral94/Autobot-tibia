"""Cura, poções e manutenção de mana (camada reflexa, roda em quase todos os estados)."""
from __future__ import annotations

from typing import Optional

from ..config.models import HealRule
from ..core.commands import Command, Kind, Outcome, Priority


class Healing:
    SOURCE = "cura"

    def __init__(self, ctx):
        self.ctx = ctx
        self.inflight: dict = {}       # recurso -> (comando, instante)
        self.uses: dict = {}           # nome da regra -> contagem
        self.failures: dict = {}
        self.failed_until: dict = {}

    # ------------------------------------------------------------------
    def _applicable(self, rule: HealRule) -> bool:
        p = self.ctx.profile
        if not rule.enabled:
            return False
        if rule.vocations and p.vocation not in rule.vocations:
            return False
        if rule.min_level and p.level < rule.min_level:
            return False
        return True

    def _triggered(self, rule: HealRule, pct: Optional[float], absval: Optional[float]) -> bool:
        if rule.below_pct is not None and pct is not None and pct < rule.below_pct:
            return True
        if rule.below_abs is not None and absval is not None and absval < rule.below_abs:
            return True
        return False

    def _verify(self, rule: HealRule):
        res = rule.resource
        item = rule.consumes
        cost = rule.mana_cost

        def verify(base, cur):
            if item and base.supplies.known and cur.supplies.known:
                if cur.supplies.value.get(item, 0) < base.supplies.value.get(item, 0):
                    return True
            b, c = base.get(res), cur.get(res)
            if b.known and c.known and c.value > b.value:
                return True
            bp, cp = base.get(res+'_percent'), cur.get(res+'_percent')
            if bp.known and cp.known and cp.value > bp.value:
                return True
            if cost and base.mana.known and cur.mana.known and \
                    base.mana.value - cur.mana.value >= 0.8 * cost:
                return True
            if cur.messages.known and any(("exaust" in m.lower() or "insuficiente" in m.lower()
                                           or "não possui" in m.lower()) for m in cur.messages.value):
                return False
            return None
        return verify

    def _on_result(self, resource: str, rule: HealRule):
        def cb(cmd, outcome):
            if outcome == Outcome.SENT:
                self.inflight[resource] = (cmd, self.ctx.now())
                self.uses[rule.name] = self.uses.get(rule.name, 0) + 1
            elif outcome in (Outcome.CONFIRMED, Outcome.FAILED):
                cur = self.inflight.get(resource)
                if cur and cur[0].id == cmd.id:
                    del self.inflight[resource]
                if outcome == Outcome.FAILED:
                    self.failed_until[rule.name] = self.ctx.now() + 3
                    self.failures[rule.name] = self.failures.get(rule.name, 0) + 1
                    self.ctx.once(f"healfail:{rule.name}", f"Cura '{rule.name}' não confirmada "
                                  f"(hotkey {rule.hotkey}). Verifique hotkey/cooldown/mana.", "aviso", 10)
        return cb

    # ------------------------------------------------------------------
    def propose(self) -> list:
        ctx = self.ctx
        if not ctx.health.is_ok("vitals"):
            ctx.once("heal_vitals", f"Cura suspensa: leitura de vida/mana inválida "
                     f"({ctx.health.why('vitals')})", "aviso", 10)
            return []
        snap = ctx.snap
        v = ctx.profile.vitals
        hp_pct, mana_pct = ctx.hp_pct(), ctx.mana_pct()
        mana = snap.mana.value
        out = []
        emergency = hp_pct is not None and hp_pct <= v.hp_emergency_pct
        for resource in ("hp", "mana"):
            if resource == "mana" and emergency:
                continue   # vida crítica tem precedência sobre mana
            pct = hp_pct if resource == "hp" else mana_pct
            absval = snap.get(resource).value
            rules = [r for r in ctx.profile.healing if r.resource == resource and self._applicable(r)
                     and self._triggered(r, pct, absval)]
            if not rules:
                continue
            # em emergência, regras de emergência primeiro; fora dela, regras normais primeiro
            rules.sort(key=lambda r: (0 if r.emergency == emergency else 1))
            infl = self.inflight.get(resource)
            for rule in rules:
                if self.failed_until.get(rule.name, -1e9) > ctx.now():
                    continue
                if infl is not None:
                    # evita redundância: com uma cura aguardando confirmação, só empilha
                    # ação de OUTRO grupo de cooldown e somente em emergência
                    if not emergency:
                        break
                    if infl[0].cooldown_group == rule.cooldown_group:
                        continue
                if rule.consumes:
                    if not ctx.health.is_ok("inventory"):
                        continue
                    cnt = snap.supply(rule.consumes)
                    if cnt is None:
                        continue
                    if cnt <= 0:
                        if rule.consumes not in ctx.bb.missing_supplies:
                            ctx.bb.missing_supplies.add(rule.consumes)
                            ctx.log.alert(ctx.now(), f"Sem '{rule.consumes}' para a regra "
                                          f"'{rule.name}'")
                        continue
                reserve = 0 if (emergency or rule.emergency) else rule.keep_mana_for_emergency
                needed_mana = max(rule.min_mana, rule.mana_cost or 0) + reserve
                if (needed_mana > 0 and mana is None) or (mana is not None and mana < needed_mana):
                    continue
                if ctx.arbiter.group_ready_in(rule.cooldown_group) > 0:
                    continue
                key = f"cura:{rule.name}"
                if ctx.arbiter.is_blocked(key) or ctx.arbiter.is_pending(key):
                    continue
                prio = Priority.EMERGENCY if (emergency and resource == "hp") else Priority.HEAL
                reason = (f"{resource} {pct:.0f}% < {rule.below_pct}%" if pct is not None and
                          rule.below_pct is not None else f"{resource} {absval} < {rule.below_abs}")
                out.append(Command(Kind.PRESS_KEY, prio, self.SOURCE, f"{rule.name}: {reason}",
                                   payload={"key": rule.hotkey}, cooldown_group=rule.cooldown_group,
                                   verify=self._verify(rule), verify_timeout=1.5, key=key,
                                   on_result=self._on_result(resource, rule)))
                break
        return out
