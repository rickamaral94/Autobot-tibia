"""Preparação antes do primeiro comando; avança no laço normal, sem timers paralelos."""
from dataclasses import dataclass
import math


@dataclass
class StartSequence:
    requested_at: float
    delay_s: float
    timeout_s: float
    execute: bool = True
    phase: str = 'countdown'
    good_frames: int = 0
    note: str = ''
    last_snapshot_ts: float | None = None

    def status(self, now):
        return {'active':True, 'phase':self.phase,
                'remaining_s':max(0,math.ceil(self.requested_at+self.delay_s-now)),
                'good_frames':self.good_frames, 'execute':self.execute, 'note':self.note}
