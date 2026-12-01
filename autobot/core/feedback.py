"""Retroalimentação numérica limitada a ações configuradas e observadas.

Não interpreta chat como instrução, não altera orçamento/limites e não presume DPS.
Confirmação significa efeito observado pelo verificador do comando, não causalidade
completa do dano ou lucro. Dados do modo observação não treinam a política.
"""
from .commands import Kind, Outcome


class Feedback:
    def __init__(self, ctx, memory):
        self.ctx, self.memory = ctx, memory
        self.pending = {}
        self.sent = {}
        self._last_flush = self._last_review = ctx.now()
        self._baseline = None
        self.history = memory.stats("action")
        self.unverified = memory.stats("action_unverified")

    def signature(self, cmd):
        source = cmd.source if cmd.source in ("cura", "combate", "loot", "navegacao", "comercio", "treino", "descanso", "fuga") else "outro"
        key = ""
        if cmd.kind == Kind.PRESS_KEY:
            allowed = {r.hotkey for r in [*self.ctx.profile.healing, *self.ctx.profile.attacks]}
            candidate = cmd.payload.get("key")
            key = ":" + candidate if candidate in allowed else ":atalho"
        return source + ":" + cmd.kind.value + key

    def observe(self, results, observe=False):
        ctx, now = self.ctx, self.ctx.now()
        if observe:
            self.sent.clear()
            self._baseline = None
            return
        valid = ctx.health is not None and ctx.health.is_ok("ui", "vitals", "position", "creatures", "inventory")
        for cmd, outcome in results:
            signature = self.signature(cmd)
            if outcome == Outcome.SENT:
                if cmd.verify is not None:
                    self.sent[cmd.id] = (now, signature)
                else:
                    row = self.pending.setdefault(("action_unverified", signature), [0, 0, 0])
                    row[2] += 1
            elif outcome in (Outcome.CONFIRMED, Outcome.FAILED):
                started = self.sent.pop(cmd.id, None)
                if started is None or not valid:
                    continue
                row = self.pending.setdefault(("action", started[1]), [0, 0, 0])
                row[0] += int(outcome == Outcome.CONFIRMED)
                row[1] += max(0, now - started[0])
                row[2] += 1
        self.sent = {id_: rec for id_, rec in self.sent.items() if now - rec[0] <= 300}
        if now - self._last_flush >= 30:
            self.flush()
        if now - self._last_review >= ctx.profile.autonomy.feedback_interval_s:
            self._last_review = now
            self.review()

    def flush(self):
        for (category, signature), (successes, seconds, samples) in self.pending.items():
            self.memory.add(category, signature, successes, seconds, samples=samples)
        self.pending.clear()
        self.history = self.memory.stats("action")
        self.unverified = self.memory.stats("action_unverified")
        self._last_flush = self.ctx.now()

    def stats(self, category="action"):
        source = self.history if category == "action" else self.unverified
        rows = {name: dict(row) for name, row in source.items()}
        for (cat, name), values in self.pending.items():
            if cat != category:
                continue
            row = rows.setdefault(name, {"amount": 0, "seconds": 0, "samples": 0})
            for field, value in zip(("amount", "seconds", "samples"), values):
                row[field] += value
        return rows

    def attack_bonus(self, rule):
        cfg = self.ctx.profile.autonomy
        if not cfg.enabled or not cfg.adaptive_attacks:
            return 0.0
        data = self.stats().get("combate:press_key:" + rule.hotkey)
        if not data or data["samples"] < cfg.min_encounters:
            return 0.0
        reliability = data["amount"] / data["samples"]
        latency = data["seconds"] / data["samples"]
        return max(-20.0, min(20.0, 20 * (2 * reliability - 1) - min(5, latency)))

    def review(self):
        ctx, s = self.ctx, self.ctx.snap
        if s is None or ctx.bb.flags.get("state") in ("PAUSADO", "ENCERRADO") or \
                not ctx.health.is_ok("ui", "vitals", "inventory"):
            self._baseline = None
            return
        metrics = ctx.metrics.per_hour()
        xp = s.experience.value if ctx.usable(s.experience) else None
        wealth = ctx.metrics.wealth() if all(ctx.usable(o) for o in (s.money, s.bank, s.supplies)) else None
        now = ctx.now()
        base, self._baseline = self._baseline, (now, xp, wealth, ctx.metrics.emergencies)
        row = {"t": round(now, 2), "state": ctx.bb.flags.get("state"), "seconds": None,
               "xp_per_hour": None, "estimated_profit_per_hour": None, "emergencies": None,
               "consumption": metrics.get("consumo_por_hora_caca", {}), "recommendations": []}
        if base and now > base[0]:
            hours = (now - base[0]) / 3600
            row["seconds"] = round(now - base[0], 2)
            if xp is not None and base[1] is not None:
                row["xp_per_hour"] = round((xp - base[1]) / hours)
            if wealth is not None and base[2] is not None:
                row["estimated_profit_per_hour"] = round((wealth - base[2]) / hours)
                if wealth < base[2]:
                    row["recommendations"].append("Patrimônio estimado caiu nesta janela; revisar loot e consumo.")
            row["emergencies"] = ctx.metrics.emergencies - base[3]
            if row["emergencies"]:
                row["recommendations"].append("Houve emergência: revisar a dificuldade e a rota antes de prolongar a caça.")
        self.memory.review(row, ctx.profile.autonomy.feedback_history_limit)
        ctx.log.emit(now, "aprendizado", "Janela de eficiência registrada", review=row)

    def report(self):
        cfg = self.ctx.profile.autonomy
        actions = []
        rules = {"combate:press_key:" + rule.hotkey: rule for rule in self.ctx.profile.attacks}
        for name, data in self.stats().items():
            samples = data["samples"]
            actions.append({"action": name, "samples": samples, "confirmed": data["amount"],
                "failed": samples - data["amount"], "confirmation_pct": round(100 * data["amount"] / samples, 1),
                "mean_confirmation_s": round(data["seconds"] / samples, 3),
                "attack_bonus": round(self.attack_bonus(rules[name]), 2) if name in rules else 0})
        return {"enabled": cfg.enabled, "adaptive_attacks": cfg.enabled and cfg.adaptive_attacks,
            "adaptive_targeting": cfg.enabled and cfg.adaptive_targeting, "min_samples": cfg.min_encounters,
            "actions": sorted(actions, key=lambda r: -r["samples"]),
            "unverified": {name: int(data["samples"]) for name, data in self.stats("action_unverified").items()},
            "reviews": self.memory.recent_reviews(30), "scope": self.memory.scope, "session": self.memory.session,
            "limits": "Somente ataques elegíveis do mesmo tipo; sem mudar cura, orçamento, rotas ou limites de risco.",
            "message_history_limit": cfg.message_history_limit}
