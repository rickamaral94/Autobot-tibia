"""Detecta regressão de XP/nível usando observações novas e confiáveis.

Não evita perdas: uma queda já ocorreu quando fica visível. O primeiro indício
suspende entradas; dois frames distintos exigem retomada manual.
"""
import math


class ProgressGuard:
    def __init__(self, ctx):
        self.ctx = ctx
        self.peaks = {}
        self.timestamps = {}
        self.drops = {}
        self.reason = None
        self.confirmed = False

    def check(self):
        if self.confirmed:
            return self.reason
        for field in ("experience", "level"):
            obs = getattr(self.ctx.snap, field)
            if not self.ctx.usable(obs) or obs.ts > self.ctx.now() or isinstance(obs.value, bool) or \
                    not isinstance(obs.value, (float, int)) or not math.isfinite(obs.value) or obs.value < 0:
                continue
            if obs.ts <= self.timestamps.get(field, -float("inf")):
                continue
            self.timestamps[field] = obs.ts
            peak = self.peaks.get(field, obs.value)
            if obs.value < peak:
                self.drops[field] = self.drops.get(field, 0) + 1
            else:
                self.drops.pop(field, None)
                self.peaks[field] = obs.value
            if field not in self.peaks:
                self.peaks[field] = peak
        self.confirmed = any(n >= 2 for n in self.drops.values())
        labels = {"experience": "XP", "level": "nível"}
        self.reason = ("queda de " + ", ".join(labels[f] for f in self.drops)
                       + (" confirmada em leituras distintas" if self.confirmed else "sob verificação")) \
            if self.drops else None
        return self.reason

    def status(self):
        return {"ativa": self.ctx.profile.session.stop_on_progress_loss,
                "maximos_observados": dict(self.peaks), "motivo": self.reason,
                "confirmada": self.confirmed,
                "leituras_disponiveis": {f: self.ctx.usable(getattr(self.ctx.snap, f))
                                         for f in ("experience", "level")} if self.ctx.snap else {}}
