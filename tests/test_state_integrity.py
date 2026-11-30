"""State contract regressions; no real-client access."""
import json
import time

import pytest

from autobot.core.types import ManualClock
from autobot.perception.screen import FileStatePerception
from autobot.perception.state import ContainerState, StateFrame


@pytest.mark.parametrize("field,entries",[
    ("open_containers",[{"ref":"bag","kind":"backpack"},{"ref":"bag","kind":"backpack"}]),
    ("corpses",[{"ref":"c1","pos":[1,1,7]},{"ref":"c1","pos":[2,1,7]}]),
    ("creatures",[{"id":1},{"id":"1"}]),
    ("creatures",[{"id":"a","battle_row":0},{"id":"b","battle_row":0}]),
])
def test_frame_rejects_ambiguous_entity_references(field,entries):
    with pytest.raises(ValueError,match="duplicad|mais de uma"):
        StateFrame.model_validate({"wall_ts":0,field:entries})


@pytest.mark.parametrize("data",[
    {"items":[["gold",1]],"slots":[]},
    {"items":[],"slots":[{"index":0,"item":"gold","count":1}]},
    {"items":[["gold",1],["gold",2]]},
])
def test_container_rejects_inconsistent_or_duplicate_aggregates(data):
    with pytest.raises(ValueError):
        ContainerState.model_validate({"ref":"bag","kind":"backpack",**data})


def test_omitted_slot_details_keep_legacy_aggregate_support():
    view=ContainerState.model_validate({"ref":"bag","kind":"backpack","items":[["gold",3]]})
    assert view.items==[("gold",3)] and view.slots==[]


@pytest.mark.parametrize("complete",[False,True,None])
def test_external_partial_flags_preserve_unknown_totals(tmp_path,complete):
    payload={"wall_ts":time.time(),"supplies":{"gold":3},"equipment":{"weapon":"axe"}}
    if complete is not None:
        payload.update(inventory_complete=complete,equipment_complete=complete)
    path=tmp_path/"state.json"
    path.write_text(json.dumps(payload),encoding="utf-8")
    snap=FileStatePerception(path,ManualClock(1)).read()
    assert snap.supplies.known is (complete is not False)
    assert snap.equipment.known is (complete is not False)


def test_invalid_external_frame_is_not_published(tmp_path):
    path=tmp_path/"state.json"
    path.write_text(json.dumps({"wall_ts":time.time(),"supplies":{"gold":3},
        "open_containers":[{"ref":"bag","kind":"backpack"},{"ref":"bag","kind":"backpack"}]}),
        encoding="utf-8")
    snap=FileStatePerception(path,ManualClock(1)).read()
    assert not snap.supplies.known and "ilegível" in snap.ui_ok.note
