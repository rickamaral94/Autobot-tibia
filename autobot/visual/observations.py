"""Observações visuais para o mesmo contrato usado pelo controlador Autobot."""
from __future__ import annotations

from typing import Literal
from pydantic import ConfigDict, Field, model_validator

from ..perception.state import StateFrame
from ..core.types import (Snapshot, Obs, Position, Creature, Corpse, ContainerView,
                          ItemSlot, NpcWindow, Connection)


class VisualObservation(StateFrame):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    wall_ts: float = 0  # Ignorado: o relógio pertence à captura, nunca ao modelo.
    scene: Literal['playing', 'menu', 'unreadable']
    confidence: float = Field(ge=0, le=1)
    field_confidence: dict[str, float] = Field(default_factory=dict)
    hp_percent: float | None = Field(default=None, ge=0, le=100)
    mana_percent: float | None = Field(default=None, ge=0, le=100)
    reason: str = Field(default='', max_length=600)

    @model_validator(mode='after')
    def explicit_classification(self):
        if any('is_player' not in c.model_fields_set for c in self.creatures or []):
            raise ValueError('classificação jogador/monstro precisa ser explícita')
        if any(not 0 <= confidence <= 1 for confidence in self.field_confidence.values()):
            raise ValueError('confiança por campo fora de [0,1]')
        return self

    def snapshot(self, captured_at, min_confidence=.85):
        s = Snapshot.empty(captured_at, 'ia_visual_local')
        def obs(field, value):
            confidence = min(self.confidence, self.field_confidence.get(field, 0))
            stop_fact = (field == 'online' and value == Connection.OFFLINE) or (field == 'dead' and value is True)
            if (self.scene != 'playing' and not stop_fact) or value is None or not min_confidence <= confidence <= 1:
                return Obs.unknown(captured_at, 'ia_visual_local', 'campo não confirmado na imagem')
            return Obs(value, confidence, captured_at, 'ia_visual_local')
        for name in ('hp', 'hp_max', 'mana', 'mana_max', 'hp_percent', 'mana_percent',
                     'money', 'bank', 'level', 'experience', 'skills', 'stamina_min', 'target',
                     'combat_lock', 'cooldowns', 'dead', 'fight_mode', 'skill_progress',
                     'item_charges', 'movement_mode'):
            setattr(s, name, obs(name, getattr(self, name)))
        s.position = obs('pos', Position.of(self.pos) if self.pos is not None else None)
        s.capacity = obs('cap', self.cap)
        # Inventário/equipamento parcial nunca permitem inferir ausência ou saldo total.
        s.supplies = obs('supplies', self.supplies if self.inventory_complete is True and self.field_confidence.get('inventory_complete',0)>=min_confidence else None)
        s.equipment = obs('equipment', self.equipment if self.equipment_complete is True and self.field_confidence.get('equipment_complete',0)>=min_confidence else None)
        s.conditions = obs('conditions', frozenset(self.conditions) if self.conditions is not None else None)
        s.in_protection_zone = obs('pz', self.pz)
        s.connection = obs('online', None if self.online is None else
                           Connection.ONLINE if self.online else Connection.OFFLINE)
        s.ui_ok = obs('ui_ok', self.ui_ok)
        s.creatures = obs('creatures', None if self.creatures is None else [Creature(
            str(c.id), c.name, c.is_player, c.hp_pct,
            Position.of(c.pos) if c.pos is not None else None, c.attacking_me, c.battle_row)
            for c in self.creatures])
        s.corpses = obs('corpses', None if self.corpses is None else [Corpse(
            c.ref, Position.of(c.pos), captured_at) for c in self.corpses])
        s.open_containers = obs('open_containers', None if self.open_containers is None else [
            ContainerView(c.ref, c.kind, tuple(c.items), c.capacity_slots,
                          tuple(ItemSlot(sl.index, sl.item, sl.count) for sl in c.slots))
            for c in self.open_containers])
        w = self.npc_window
        s.npc_window = obs('npc_window', NpcWindow(w) if isinstance(w, str) else
                           NpcWindow(w.kind, w.npc, tuple(w.offers)) if w else None)
        s.messages = obs('messages', self.messages)
        s.extra.update(inventory_complete=self.inventory_complete,
                       equipment_complete=self.equipment_complete,
                       players_detectable=self.players_detectable and self.field_confidence.get('players_detectable',0)>=min_confidence and s.creatures.known,
                       visual_reason=self.reason)
        for name in ('walkable_tiles', 'blocked_tiles'):
            if getattr(self, name) is not None and self.field_confidence.get(name, 0) >= min_confidence:
                s.extra[name] = getattr(self, name)
        return s


class SnapshotSource:
    """A captura conserva o timestamp original mesmo após inferência demorada."""
    def __init__(self):
        self.latest = Snapshot.empty(0, 'ia_visual_local')
        self._corpses = {}
        self._messages = []

    def publish(self, snapshot):
        if snapshot.corpses.known and snapshot.corpses.source == 'ia_visual_local':
            o = snapshot.corpses
            self._corpses = {ref: born for ref, born in self._corpses.items() if snapshot.ts-born < 120}
            values = []
            for c in o.value[:500]:
                born = self._corpses.setdefault(c.ref, o.ts)
                values.append(Corpse(c.ref, c.pos, born))
            snapshot.corpses = Obs(values, o.confidence, o.ts, o.source)
        if snapshot.messages.known and snapshot.messages.source == 'ia_visual_local':
            o = snapshot.messages
            current = o.value[-100:]
            overlap = next((n for n in range(min(len(current),len(self._messages)),0,-1)
                            if self._messages[-n:] == current[:n]), 0)
            snapshot.messages = Obs(current[overlap:], o.confidence, o.ts, o.source)
            self._messages = current
        self.latest = snapshot
        return snapshot

    def read(self): return self.latest
