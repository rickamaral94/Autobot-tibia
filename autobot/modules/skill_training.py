"""Skill-specific training queue with observed equipment/mode and finite limits."""
from __future__ import annotations

from ..core.commands import Command, Kind, Outcome, Priority
from ..core.proc import ProcFail, send, wait_until
from .equipment import apply_loadout
from .trade import travel_to


class SkillTrainer:
    def __init__(self, ctx):
        self.ctx = ctx
        self.index = 0
        self.started_at = None
        self.last_action = -1e9
        self.last_progress = None
        self.last_signal = None
        self.initial_skills = None
        self.original_equipment = None
        self.original_mode = None
        self.original_movement = None
        self.finishing = False
        self.finished = False
        self.exercise_started = False
        self.fatal = None
        self.uses = 0
        self.completed = []
        self.tile_index = 0

    @property
    def task(self):
        tasks = self.ctx.profile.training.tasks
        return tasks[self.index] if not self.finished and self.index < len(tasks) else None

    def remember(self):
        s = self.ctx.snap
        if self.original_equipment is None and self.ctx.usable(s.equipment):
            self.original_equipment = dict(s.equipment.value)
        if self.original_mode is None and self.ctx.usable(s.fight_mode):
            self.original_mode = s.fight_mode.value
        if self.original_movement is None and self.ctx.usable(s.movement_mode):
            self.original_movement=s.movement_mode.value

    def signal(self):
        s, t = self.ctx.snap, self.task
        level = s.skills.value.get(t.skill) if self.ctx.usable(s.skills) else None
        pct = s.skill_progress.value.get(t.skill) if self.ctx.usable(s.skill_progress) else None
        return level, pct

    def _result(self, cmd, outcome):
        if outcome == Outcome.SENT:
            self.last_action = self.ctx.now()
            self.uses += 1
        elif outcome == Outcome.CONFIRMED:
            if self.task and self.task.method == "exercise":
                self.exercise_started = True
            # When fine-grained skill progress is unavailable, report activity rather
            # than inventing skill gain; duration limits still bound the session.
            if self.signal()[1] is None:
                self.last_progress = self.ctx.now()
        elif outcome in (Outcome.ERROR, Outcome.FAILED) and cmd.non_idempotent:
            self.fatal = "uso de ferramenta sem confirmação; não será repetido automaticamente"

    def _mode_command(self, mode):
        return Command(Kind.SET_FIGHT_MODE, Priority.TRADE, "treino", f"modo de combate {mode}",
            payload={"mode": mode}, key="treino:modo",
            verify=lambda b,c: True if self.ctx.usable(c.fight_mode) and c.fight_mode.value == mode else None,
            verify_timeout=3)

    def tick(self):
        ctx, t, now = self.ctx, self.task, self.ctx.now()
        if t is None:
            return "done", None
        self.remember()
        if self.started_at is None:
            self.started_at, self.last_progress = now, now
            self.initial_skills = dict(ctx.snap.skills.value or {})
            self.last_signal = self.signal()
        if self.fatal:
            return "stop:"+self.fatal, None
        signal = self.signal()
        if signal != self.last_signal and any(v is not None for v in signal):
            self.last_signal, self.last_progress = signal, now
        if (now-self.started_at)/60 >= t.max_minutes or \
                (t.target_level is not None and signal[0] is not None and signal[0] >= t.target_level):
            self.finishing = True
            return "task_done", None
        if now-self.last_progress > t.no_progress_seconds:
            return "stop:nenhum progresso/atividade confirmado no prazo", None
        hp = ctx.hp_pct()
        if hp is None or hp < ctx.profile.training.min_hp_pct:
            return "stop:vida abaixo do mínimo de treino", None
        if ctx.snap.players() and ctx.profile.training.stop_on_player:
            return "stop:jogador por perto", None
        monsters = ctx.snap.monsters()
        permitted = t.target_names if t.method == "combat" else []
        if len(monsters) > t.max_enemies or any(c.name not in permitted for c in monsters):
            return "stop:criatura não permitida ou limite de treino excedido", None
        if t.consumes:
            count = ctx.snap.supply(t.consumes)
            if count is None or count <= t.reserve:
                self.finishing = True
                return "task_done", None
        if not ctx.usable(ctx.snap.fight_mode):
            return "stop:modo de combate desconhecido; configure a leitura", None
        if ctx.snap.fight_mode.value != t.fight_mode:
            return "running", self._mode_command(t.fight_mode)
        if now-self.last_action < t.interval_s:
            return "running", None
        if t.method == "combat":
            return self._combat(t)
        if t.method == "magic":
            if not ctx.usable(ctx.snap.mana) or ctx.snap.mana.value < t.mana_cost+ctx.profile.autonomy.emergency_mana_reserve:
                return "running", None
            cmd = Command(Kind.PRESS_KEY, Priority.TRADE, "treino", "treinar magic com gasto de mana confirmado",
                payload={"key": t.hotkey}, cooldown_group=ctx.profile.training.cooldown_group,
                verify=lambda b,c: True if b.mana.known and c.mana.known and
                    b.mana.value-c.mana.value >= t.mana_cost else None, key="treino:magic",
                on_result=self._result)
            return "running", cmd
        if t.method in ("fishing", "exercise"):
            if ctx.arbiter.is_pending("treino:ferramenta"):
                return "running", None
            if not ctx.health.is_ok("inventory") or not ctx.snap.supply(t.tool_item):
                return "stop:ferramenta de treino não está no inventário", None
            if t.method == "exercise":
                if not ctx.usable(ctx.snap.item_charges) or t.tool_item not in ctx.snap.item_charges.value:
                    return "stop:cargas da ferramenta desconhecidas", None
                if ctx.snap.item_charges.value[t.tool_item] <= t.reserve:
                    self.finishing = True
                    return "task_done", None
                if self.exercise_started:
                    return "running", None
            target = t.target_tiles[self.tile_index % len(t.target_tiles)]
            self.tile_index += 1
            from ..core.types import Position
            def verify(b,c):
                if b.skill_progress.known and c.skill_progress.known and \
                        c.skill_progress.value.get(t.skill) != b.skill_progress.value.get(t.skill):
                    return True
                if t.method == "exercise" and b.item_charges.known and c.item_charges.known and \
                        c.item_charges.value.get(t.tool_item, 0) < b.item_charges.value.get(t.tool_item, 0):
                    return True
                if t.consumes and b.supply(t.consumes) is not None and c.supply(t.consumes) is not None \
                        and c.supply(t.consumes) < b.supply(t.consumes):
                    return True
                return None
            return "running", Command(Kind.USE_TOOL, Priority.TRADE, "treino", f"treinar {t.skill}: usar ferramenta no alvo",
                payload={"item": t.tool_item, "hotkey": t.hotkey, "pos": Position.of(target)},
                verify=verify, verify_timeout=max(3, t.interval_s*2), key="treino:ferramenta",
                non_idempotent=t.method == "exercise", on_result=self._result)
        return "running", None

    def _combat(self, task):
        ctx, s = self.ctx, self.ctx.snap
        if task.stand_still:
            if not ctx.usable(s.movement_mode):
                return "stop:modo de perseguição desconhecido para treino parado",None
            if s.movement_mode.value!="stand":
                return "running",Command(Kind.SET_MOVEMENT_MODE,Priority.TRADE,"treino","treinar sem perseguir o alvo",
                    payload={"mode":"stand"},key="treino:movimento",verify=lambda b,c:True if ctx.usable(c.movement_mode)
                    and c.movement_mode.value=="stand" else None)
        if not ctx.usable(s.equipment):
            return "stop:equipamento desconhecido para treino de combate", None
        weapon = s.equipment.value.get("weapon")
        item = ctx.server.items.get(weapon)
        if task.skill in ("axe","sword","club","distance") and (
                not item or not item.verified or not item.gear or item.gear.weapon_skill != task.skill):
            return "stop:arma equipada não corresponde ao skill selecionado", None
        if task.skill == "fist" and weapon:
            return "stop:treino de fist exige mão sem arma", None
        if task.skill == "shielding":
            shield = ctx.server.items.get(s.equipment.value.get("shield"))
            if not shield or not shield.verified or not shield.gear or "shield" not in shield.gear.slots:
                return "stop:treino de shielding exige escudo confirmado", None
        candidates = [c for c in s.monsters() if c.name in task.target_names and c.pos is not None
                      and ctx.pos().dist(c.pos) <= (7 if task.skill == "distance" else 1)
                      and c.hp_pct is not None and c.hp_pct > task.min_target_hp_pct]
        if not candidates:
            if s.target.known and s.target.value:
                return "running", Command(Kind.STOP_ATTACK, Priority.TRADE, "treino", "alvo fora da faixa de treino",
                    verify=lambda b,c: True if c.target.known and not c.target.value else None, key="treino:parar")
            return "running", None
        target = min(candidates, key=lambda c:ctx.pos().dist(c.pos))
        if s.target.known and s.target.value == target.ref:
            return "running", None  # keep ordinary auto-attacks; never cast hunting attacks
        return "running", Command(Kind.ATTACK, Priority.TRADE, "treino", f"treinar {task.skill} em {target.name}",
            payload={"ref": target.ref}, verify=lambda b,c: True if c.target.known and c.target.value==target.ref else None,
            key="treino:alvo", on_result=self._result)

    def finish_proc(self):
        ctx, cfg = self.ctx, self.ctx.profile.training
        if (ctx.snap.target.known and ctx.snap.target.value) or self.exercise_started:
            def stopped(b,c):
                return True if c.target.known and not c.target.value and c.conditions.known \
                    and "training" not in c.conditions.value else None
            result = yield from send(ctx, Command(Kind.STOP_ATTACK, Priority.TRADE, "treino", "encerrar treino ativo",
                verify=stopped, verify_timeout=5, key="treino:encerrar"))
            if result != Outcome.CONFIRMED:
                raise ProcFail("parada do treino não confirmada", critical=True)
        yield from travel_to(ctx, ctx.profile.locations.pos("rest"), source="treino")
        if ctx.snap.combat_lock.known and ctx.snap.combat_lock.value:
            yield from wait_until(ctx, lambda:ctx.snap.combat_lock.known and not ctx.snap.combat_lock.value,
                                  120, "trava de combate não terminou após o treino", critical=True)
        if cfg.restore_equipment and self.original_equipment is not None:
            desired = {slot:self.original_equipment.get(slot) for slot in (
                "weapon","shield","helmet","armor","legs","boots","amulet","ring","backpack","ammo")}
            yield from apply_loadout(ctx, desired)
        if cfg.restore_fight_mode and self.original_mode is not None and ctx.snap.fight_mode.value != self.original_mode:
            result = yield from send(ctx, self._mode_command(self.original_mode))
            if result != Outcome.CONFIRMED:
                raise ProcFail("restauração do modo de combate não confirmada", critical=True)
        if cfg.restore_fight_mode and self.original_movement is not None and ctx.snap.movement_mode.value!=self.original_movement:
            mode=self.original_movement
            result = yield from send(ctx,Command(Kind.SET_MOVEMENT_MODE,Priority.TRADE,"treino","restaurar modo de movimento",
                payload={"mode":mode},key="treino:restaurar_movimento",
                verify=lambda b,c:True if ctx.usable(c.movement_mode) and c.movement_mode.value==mode else None))
            if result != Outcome.CONFIRMED:
                raise ProcFail("restauração do modo de movimento não confirmada", critical=True)

    def advance(self):
        self.completed.append({"skill":self.task.skill,"seconds":self.ctx.now()-self.started_at if self.started_at is not None else 0})
        self.index += 1
        if self.index >= len(self.ctx.profile.training.tasks):
            if self.ctx.profile.training.repeat_tasks:
                self.index = 0
            else:
                self.finished = True
        self.started_at, self.last_progress, self.last_signal = None, None, None
        self.finishing, self.exercise_started, self.fatal = False, False, None
        self.last_action = -1e9

    def progress(self):
        t = self.task
        return {"skill":t.skill if t else None,"method":t.method if t else None,"task_index":self.index,
                "elapsed_minutes":round((self.ctx.now()-self.started_at)/60,1) if self.started_at is not None else 0,
                "levels":dict(self.ctx.snap.skills.value or {}),"progress_pct":dict(self.ctx.snap.skill_progress.value or {}),
                "uses":self.uses,"completed":list(self.completed),"finishing":self.finishing}
