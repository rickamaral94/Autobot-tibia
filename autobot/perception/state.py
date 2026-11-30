"""Validated, versioned state contract for external client adapters."""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

Count = Annotated[int, Field(ge=0)]
Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Tile = tuple[int, int, int]


class Record(BaseModel):
    # Allow adapter-specific metadata without letting invalid core values through.
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class CreatureState(Record):
    id: str | int
    name: Optional[str] = None
    is_player: StrictBool = False
    hp_pct: Optional[Annotated[float, Field(ge=0, le=100)]] = None
    pos: Optional[Tile] = None
    attacking_me: Optional[StrictBool] = None
    battle_row: Optional[Count] = None


class CorpseState(Record):
    ref: str
    pos: Tile
    created: float = 0.0   # age is tracked locally when the corpse first appears


class ContainerState(Record):
    ref: str
    kind: Literal["backpack", "corpse", "depot"]
    items: list[tuple[str, Count]] = Field(default_factory=list)
    capacity_slots: Optional[Count] = None
    slots: list["SlotState"] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_slots(self):
        if len({item for item, _ in self.items}) != len(self.items):
            raise ValueError("item agregado duplicado no recipiente")
        if self.slots or "slots" in self.model_fields_set:
            from collections import Counter
            if len({s.index for s in self.slots}) != len(self.slots):
                raise ValueError("índice de slot duplicado")
            if self.capacity_slots is not None and any(s.index >= self.capacity_slots for s in self.slots):
                raise ValueError("slot fora da capacidade do recipiente")
            totals = Counter()
            for s in self.slots:
                totals[s.item] += s.count
            if "items" in self.model_fields_set and dict(self.items) != dict(totals):
                raise ValueError("quantidade agregada diverge dos slots")
            self.items = list(totals.items())
        return self


class SlotState(Record):
    index: Count
    item: str
    count: Annotated[int, Field(gt=0)]


class NpcState(Record):
    kind: Literal["none", "dialogue", "trade", "depot"] = "none"
    npc: Optional[str] = None
    offers: list[tuple[str, Optional[Count], Optional[Count]]] = Field(default_factory=list)


class StateFrame(Record):
    schema_version: Literal[1] = 1
    wall_ts: float
    hp: Optional[Count] = None
    hp_max: Optional[Annotated[int, Field(gt=0)]] = None
    mana: Optional[Count] = None
    mana_max: Optional[Annotated[int, Field(gt=0)]] = None
    pos: Optional[Tile] = None
    cap: Optional[Amount] = None
    money: Optional[Count] = None
    bank: Optional[Count] = None
    level: Optional[Count] = None
    experience: Optional[Count] = None
    supplies: Optional[dict[str, Count]] = None
    inventory_complete: Optional[StrictBool] = None  # false = partial inventory; never infer absence
    skills: Optional[dict[str, Count]] = None
    skill_progress: Optional[dict[str, Annotated[float, Field(ge=0, le=100)]]] = None
    equipment: Optional[dict[str, str]] = None
    equipment_complete: Optional[StrictBool] = None
    fight_mode: Optional[Literal["defensive", "balanced", "offensive"]] = None
    item_charges: Optional[dict[str, Count]] = None
    movement_mode: Optional[Literal["stand", "chase"]] = None
    stamina_min: Optional[Count] = None
    target: Optional[str] = None
    conditions: Optional[list[str]] = None
    pz: Optional[StrictBool] = None
    combat_lock: Optional[StrictBool] = None
    cooldowns: Optional[dict[str, Amount]] = None
    online: Optional[StrictBool] = None
    dead: Optional[StrictBool] = None
    ui_ok: Optional[StrictBool] = None
    creatures: Optional[list[CreatureState]] = None
    corpses: Optional[list[CorpseState]] = None
    open_containers: Optional[list[ContainerState]] = None
    npc_window: Optional[NpcState | Literal["none", "dialogue", "trade", "depot"]] = None
    players_detectable: StrictBool = False
    messages: Optional[list[str]] = None
    walkable_tiles: Optional[list[Tile]] = None
    blocked_tiles: Optional[list[Tile]] = None

    @model_validator(mode="after")
    def unique_entities(self):
        for entries, attribute, label in (
                (self.open_containers, "ref", "recipiente"),
                (self.corpses, "ref", "corpo"),
                (self.creatures, "id", "criatura")):
            identities = [str(getattr(entry, attribute)) for entry in entries or []]
            if len(identities) != len(set(identities)):
                raise ValueError(f"identificador duplicado de {label}")
        rows = [c.battle_row for c in self.creatures or [] if c.battle_row is not None]
        if len(rows) != len(set(rows)):
            raise ValueError("linha da battle list associada a mais de uma criatura")
        return self
