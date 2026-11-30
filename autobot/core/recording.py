"""Bounded snapshot recording and offline replay without OS input."""
from __future__ import annotations

import json
from pathlib import Path

from .commands import InputBackend
from .types import (Connection, ContainerView, Corpse, Creature, ItemSlot, ManualClock,
                    NpcWindow, Obs, Position, Snapshot)


class FrameRecorder:
    def __init__(self, directory, limit=10000):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "frames.jsonl"
        self.limit, self.count, self.last_t = limit, 0, -1e9
        self._incident_t = -1e9

    def record(self, controller):
        s = controller.ctx.snap
        if s is None or self.count >= self.limit or s.ts-self.last_t < .5:
            return
        row = {"schema_version": 1, "snapshot": s.to_dict(), "state": controller.state.value,
               "observe": controller.observe,
               "commands": [(c.to_dict(), o.value) for c, o in controller.arbiter.last_results]}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.count += 1
        self.last_t = s.ts
        recent = controller.diagnostics.recent
        if recent and recent[-1]["t"] > self._incident_t:
            self._incident_t = recent[-1]["t"]
            perception = controller.perception
            sources = getattr(perception, "sources", [perception])
            image = next((src.last_image for src in sources if getattr(src, "last_image", None) is not None), None)
            if image is not None:
                from PIL import Image
                Image.fromarray(image).save(self.directory / f"incident_{self.count:06d}.png")


def snapshot_from_dict(data):
    s = Snapshot.empty(data["ts"], "replay")
    for f in Snapshot.FIELDS:
        d = data.get(f)
        if d is None:
            continue
        value = d["value"]
        if value is not None:
            if f == "position": value = Position.of(value)
            elif f == "connection": value = Connection(value)
            elif f == "conditions": value = frozenset(value)
            elif f == "creatures":
                value = [Creature(c["ref"], c["name"], c["is_player"], c["hp_pct"],
                    Position.of(c["pos"]) if c["pos"] is not None else None, c.get("attacking_me"),
                    c.get("battle_row")) for c in value]
            elif f == "corpses": value = [Corpse(c["ref"], Position.of(c["pos"]), c["created"]) for c in value]
            elif f == "open_containers":
                value = [ContainerView(c["ref"], c["kind"], tuple(tuple(i) for i in c["items"]),
                    c.get("capacity_slots"), tuple(ItemSlot(**sl) for sl in c.get("slots", []))) for c in value]
            elif f == "npc_window": value = NpcWindow(value["kind"], value["npc"], tuple(tuple(o) for o in value["offers"]))
        setattr(s, f, Obs(value, d["confidence"], d["ts"], "replay", d.get("note", "")))
    s.extra = data.get("extra", {})
    return s


class ReplayInput(InputBackend):
    name = "replay_sem_entrada_fisica"
    def __init__(self): self.commands = []
    def supports(self, kind): return True
    def is_target_focused(self): return True
    def send(self, cmd, snapshot): self.commands.append(cmd.to_dict())


def replay(path, bundle, limit=100000):
    from .controller import Controller
    from .eventlog import EventLog
    clock, backend = ManualClock(), ReplayInput()
    class RecordedPerception:
        snapshot = None
        def read(self): return self.snapshot
    source, controller, frames = RecordedPerception(), None, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if frames >= limit:
                raise ValueError("limite de frames do replay excedido")
            row = json.loads(line)
            if row.get("schema_version") != 1:
                raise ValueError("versão de gravação desconhecida")
            source.snapshot = snapshot_from_dict(row["snapshot"])
            if frames and source.snapshot.ts < clock.now():
                raise ValueError("gravação fora de ordem temporal")
            clock.t = source.snapshot.ts
            if controller is None:
                controller = Controller(bundle, source, backend, clock, EventLog())
                controller.start()
            controller.set_observe(bool(row.get("observe", False)))
            controller.tick()
            frames += 1
    result = {"frames": frames, "physical_input": False, "proposed_actions": backend.commands,
              "state": controller.state.value if controller else None}
    if controller:
        controller.memory.close()
    return result
