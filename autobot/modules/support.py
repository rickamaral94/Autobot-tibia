"""Treinamento, recuperação/descanso e métricas."""
from __future__ import annotations

from typing import Optional

from ..core.commands import Command, Kind, Outcome, Priority
from ..core.proc import Proc, ProcFail, send, wait_until
from ..core.types import Connection
from .trade import travel_to
from .skill_training import SkillTrainer


# ===========================================================================
# Recuperação (RECUPERAR) e descanso/encerramento (DESCANSAR)
# ===========================================================================
class Rest:
    SOURCE = "descanso"

    def __init__(self, ctx):
        self.ctx = ctx
        self.last_eat = -1e9
        self.reset()

    def reset(self) -> None:
        self.start: Optional[float] = None
        self.best_sum: Optional[float] = None
        self.last_regen_t: Optional[float] = None

    def needs_recovery(self) -> bool:
        v = self.ctx.profile.vitals
        hp, mana = self.ctx.hp_pct(), self.ctx.mana_pct()
        return (hp is not None and hp < v.hp_min_pct) or (mana is not None and mana < v.mana_min_pct)

    def recovered(self) -> bool:
        v = self.ctx.profile.vitals
        hp, mana = self.ctx.hp_pct(), self.ctx.mana_pct()
        return hp is not None and mana is not None and hp >= v.hp_desired_pct \
            and mana >= v.mana_desired_pct

    def food_cmd(self, force: bool = False) -> Optional[Command]:
        ctx = self.ctx
        r = ctx.profile.rest
        if not r.food_hotkey:
            return None
        if r.food_item:
            if not ctx.health.is_ok("inventory"):
                return None
            n = ctx.snap.supply(r.food_item)
            if not n:
                ctx.once("no_food", f"Sem comida ({r.food_item})", "aviso", 60)
                return None
        conds = ctx.snap.conditions.value if ctx.snap.conditions.known else None
        now = ctx.now()
        fed = conds is not None and "alimentado" in conds
        if (not fed or force) and now - self.last_eat > r.eat_interval_s:
            def cb(cmd, outcome):
                if outcome.value == "enviado":
                    self.last_eat = ctx.now()
            return Command(Kind.PRESS_KEY, Priority.HEAL, self.SOURCE, "comer",
                           payload={"key": r.food_hotkey}, key="comer", on_result=cb)
        return None

    def recover_tick(self) -> tuple:
        """Retorna (status, comando). status: running | done | no_regen | timeout."""
        ctx = self.ctx
        r = ctx.profile.rest
        now = ctx.now()
        if self.start is None:
            self.start = now
            self.last_regen_t = now
        if self.recovered():
            return "done", None
        s = (ctx.snap.hp.value or 0) + (ctx.snap.mana.value or 0)
        if self.best_sum is None or s > self.best_sum:
            self.best_sum = s
            self.last_regen_t = now
        if now - self.last_regen_t > r.no_regen_timeout_s:
            return "no_regen", None
        if now - self.start > r.recover_timeout_s:
            return "timeout", None
        return "running", self.food_cmd()

    def end_session_proc(self) -> Proc:
        ctx = self.ctx
        p = ctx.profile
        yield from travel_to(ctx, p.locations.pos("rest"), source=self.SOURCE)
        action = p.session.end_action
        if action == "stop" or (action == "rest" and not p.rest.logout_at_end):
            return "parado no local de descanso"
        if ctx.server.logout_requires_no_combat_lock:
            yield from wait_until(ctx, lambda: ctx.snap.combat_lock.known and not ctx.snap.combat_lock.value,
                                  120, "trava de combate não terminou para logout")
        cmd = Command(Kind.LOGOUT, Priority.TRADE, self.SOURCE, "encerrar sessão (logout)")
        if p.rest.logout_hotkey:
            cmd = Command(Kind.PRESS_KEY, Priority.TRADE, self.SOURCE, "encerrar sessão (logout)",
                          payload={"key": p.rest.logout_hotkey})
        def logout_sent(_cmd, outcome):
            if outcome == Outcome.SENT:
                ctx.bb.flags["expected_offline"] = True
        cmd.on_result = logout_sent
        yield from send(ctx, cmd)
        yield from wait_until(ctx, lambda: ctx.snap.connection.known and
                              ctx.snap.connection.value == Connection.OFFLINE, 10,
                              "logout não confirmado")
        return "logout"


# ===========================================================================
# Treinamento
# ===========================================================================
class Training:
    SOURCE = "treino"

    def __init__(self, ctx):
        self.ctx = ctx
        self.start: Optional[float] = None
        self.start_skills: Optional[dict] = None
        self.start_supply: Optional[int] = None
        self.uses = 0
        self.advanced = SkillTrainer(ctx)

    def progress(self) -> dict:
        if self.ctx.profile.training.tasks:
            return self.advanced.progress()
        ctx = self.ctx
        sk = ctx.snap.skills.value if ctx.snap.skills.known else {}
        delta = {k: v - (self.start_skills or {}).get(k, v) for k, v in sk.items()}
        cfg = ctx.profile.training
        used = None
        if cfg.consumes and self.start_supply is not None:
            used = self.start_supply - (ctx.snap.supply(cfg.consumes) or 0)
        return {"minutos": round((ctx.now() - (self.start or ctx.now())) / 60, 1),
                "ganho_skills": delta, "usos": self.uses, "consumido": used}

    def tick(self) -> tuple:
        """Retorna (status, comando). status: running | stop:<motivo> | done."""
        if self.ctx.profile.training.tasks:
            return self.advanced.tick()
        ctx = self.ctx
        cfg = ctx.profile.training
        now = ctx.now()
        if self.start is None:
            self.start = now
            self.start_skills = dict(ctx.snap.skills.value or {}) if ctx.snap.skills.known else {}
            if cfg.consumes:
                self.start_supply = ctx.snap.supply(cfg.consumes)
        if (now - self.start) / 60 >= cfg.max_minutes:
            return "done", None
        if cfg.stop_on_creature and ctx.snap.monsters():
            return "stop:criatura por perto", None
        if cfg.stop_on_player and ctx.snap.players():
            return "stop:jogador por perto", None
        hp = ctx.hp_pct()
        if hp is not None and hp < cfg.min_hp_pct:
            return "stop:vida abaixo do mínimo de treino", None
        if cfg.consumes and not ctx.snap.supply(cfg.consumes):
            return f"stop:sem {cfg.consumes}", None
        if cfg.mode == "offline":
            return "stop:treino offline é tratado como encerramento", None
        if not cfg.hotkey:
            return "stop:hotkey de treino não configurada", None
        mana = ctx.mana_pct()
        if cfg.mode == "mana" and (mana is None or mana < cfg.min_mana_pct):
            return "running", None
        if ctx.arbiter.group_ready_in(cfg.cooldown_group) > 0:
            return "running", None

        def verify(base, cur):
            if base.mana.known and cur.mana.known and cur.mana.value < base.mana.value:
                return True
            return None

        def cb(cmd, outcome):
            if outcome.value == "enviado":
                self.uses += 1
        return "running", Command(Kind.PRESS_KEY, Priority.TRADE, self.SOURCE, f"treino ({cfg.mode})",
                                  payload={"key": cfg.hotkey}, cooldown_group=cfg.cooldown_group,
                                  verify=verify if cfg.mode == "mana" else None, key="treino",
                                  on_result=cb)

    def offline_proc(self) -> Proc:
        ctx = self.ctx
        if not ctx.server.offline_training.available:
            raise ProcFail("treino offline não confirmado como disponível no servidor")
        task = self.advanced.task if ctx.profile.training.tasks else None
        from ..core.types import Position
        pos = Position.of(task.target_tiles[0]) if task and task.target_tiles else ctx.profile.locations.pos("training")
        if pos is None:
            raise ProcFail("locations.training não configurado")
        yield from travel_to(ctx, pos, tolerance=1, source=self.SOURCE)
        def offline_sent(_cmd, outcome):
            if outcome == Outcome.SENT:
                ctx.bb.flags["expected_offline"] = True
        yield from send(ctx, Command(Kind.USE_AT, Priority.TRADE, self.SOURCE,
                                     "iniciar treino offline", payload={"pos": pos},
                                     on_result=offline_sent))
        yield from wait_until(ctx, lambda: ctx.snap.connection.known and
                              ctx.snap.connection.value == Connection.OFFLINE, 10,
                              "treino offline não iniciou (personagem continua online)")
        return "offline"


# ===========================================================================
# Métricas
# ===========================================================================
class Metrics:
    def __init__(self, ctx):
        self.ctx = ctx
        self.start_t: Optional[float] = None
        self.start_exp: Optional[int] = None
        self.start_wealth: Optional[float] = None
        self.consumed: dict = {}
        self.hunt_seconds = 0.0
        self.state_seconds: dict = {}
        self.emergencies = 0
        self.returns: dict = {}
        self._prev_supplies: Optional[dict] = None
        self._last_t: Optional[float] = None
        self.last_exp: Optional[int] = None
        self.last_wealth: Optional[float] = None
        self.deposited_value = 0

    def wealth(self) -> Optional[float]:
        s = self.ctx.snap
        if not (s.money.known and s.supplies.known):
            return None
        total = s.money.value + (s.bank.value or 0 if s.bank.known else 0)
        for item, n in s.supplies.value.items():
            total += n * self.ctx.item_value(item)
        if s.equipment.known:
            total += sum(self.ctx.item_value(item) for item in s.equipment.value.values() if item)
        return total + self.deposited_value

    def update(self, state: str) -> None:
        ctx = self.ctx
        s = ctx.snap
        now = ctx.now()
        if self.start_t is None and s.experience.known and s.money.known:
            self.start_t = now
            self.start_exp = s.experience.value
            self.start_wealth = self.wealth()
        dt = 0.0 if self._last_t is None else now - self._last_t
        self._last_t = now
        self.state_seconds[state] = self.state_seconds.get(state, 0.0) + dt
        if state in ("CACAR", "COLETAR", "EMERGENCIA"):
            self.hunt_seconds += dt
        if s.experience.known:
            self.last_exp = s.experience.value
        w = self.wealth()
        if w is not None:
            self.last_wealth = w
        if s.supplies.known:
            cur = s.supplies.value
            if self._prev_supplies is not None and state in ("CACAR", "COLETAR", "EMERGENCIA",
                                                              "IR_PARA_CACA", "TREINAR"):
                for item in ctx.profile.supplies:
                    d = self._prev_supplies.get(item, 0) - cur.get(item, 0)
                    if d > 0:
                        self.consumed[item] = self.consumed.get(item, 0) + d
            self._prev_supplies = dict(cur)

    def per_hour(self) -> dict:
        ctx = self.ctx
        s = ctx.snap
        if self.start_t is None or s is None:
            return {}
        hours = max(1e-6, (ctx.now() - self.start_t) / 3600)
        hunt_h = max(1e-6, self.hunt_seconds / 3600)
        exp = (self.last_exp - self.start_exp) if self.last_exp is not None else None
        w = self.last_wealth
        profit = (w - self.start_wealth) if (w is not None and self.start_wealth is not None) else None
        return {
            "horas": round(hours, 3),
            "exp_total": exp,
            "exp_por_hora": round(exp / hours) if exp is not None else None,
            "lucro_liquido": round(profit) if profit is not None else None,
            "lucro_por_hora": round(profit / hours) if profit is not None else None,
            "consumo_por_hora_caca": {k: round(v / hunt_h, 1) for k, v in self.consumed.items()},
            "emergencias": self.emergencies,
            "retornos": dict(self.returns),
            "tempo_por_estado_min": {k: round(v / 60, 1) for k, v in self.state_seconds.items()},
        }

    def projected_need(self, hunt_minutes: float) -> dict:
        """Consumo projetado por item para uma caçada de `hunt_minutes`."""
        if self.hunt_seconds < 120:
            return {}
        rate = {k: v / self.hunt_seconds for k, v in self.consumed.items()}
        return {k: r * hunt_minutes * 60 * 1.2 for k, r in rate.items()}

    def suggestions(self) -> list:
        """Sugestões baseadas em dados. NUNCA são aplicadas automaticamente."""
        out = []
        ph = self.per_hour()
        p = self.ctx.profile
        if not ph:
            return out
        for item, rate in ph["consumo_por_hora_caca"].items():
            rule = p.supplies.get(item)
            if rule and rate > 0:
                minutes = 60 * (rule.desired - rule.return_below) / rate
                if minutes < 20:
                    out.append(f"Estoque de {item} dura ~{minutes:.0f} min de caça ({rate}/h). "
                               f"Considere aumentar 'desired' ou revisar a cura.")
        if ph["horas"] > 0.2 and self.emergencies / ph["horas"] > 6:
            out.append(f"{self.emergencies} emergências em {ph['horas']:.1f}h: considere uma área "
                       f"mais fácil ou revisar limites de vida/quantidade de inimigos (não alterados "
                       f"automaticamente).")
        if ph["lucro_por_hora"] is not None and ph["lucro_por_hora"] < 0 and ph["horas"] > 0.3:
            out.append("Lucro por hora negativo: revise lista de loot, preços e consumo.")
        cap_ret = self.returns.get("capacidade", 0)
        if cap_ret >= 3:
            out.append("Retornos frequentes por capacidade: revise itens pesados de baixo valor.")
        return out
