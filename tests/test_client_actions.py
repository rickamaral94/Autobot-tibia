"""Calibrated desktop actions using synthetic frames and fake input only."""
import threading

import numpy as np
import pytest
from PIL import Image

from autobot.core.arbiter import Arbiter
from autobot.core.commands import Command, Kind, Outcome, Priority
from autobot.core.eventlog import EventLog
from autobot.core.types import ContainerView, ItemSlot, ManualClock, NpcWindow, Obs, Snapshot
from autobot.io.desktop import DesktopInput, FocusGuard
from autobot.perception.calibration import (Calibration, ColorSpec, ContainerGridCfg, NumericCfg,
    Point, QuantityDialogCfg, Region, TemplateCfg, TradeActionCfg, TradeItemCfg, ncc)
from autobot.perception.vision_state import read_container, read_number
from autobot.perception.screen import ScreenPerception

from .test_perception_io import FakeKb, FakeMouse


DIGITS = {"0": ["111", "101", "101", "101", "111"],
          "1": ["010", "110", "010", "010", "111"],
          "2": ["111", "001", "111", "100", "111"],
          "3": ["111", "001", "111", "001", "111"],
          "4": ["101", "101", "111", "001", "001"],
          "5": ["111", "100", "111", "001", "111"],
          "6": ["111", "100", "111", "101", "111"],
          "7": ["111", "001", "001", "001", "001"],
          "8": ["111", "101", "111", "101", "111"],
          "9": ["111", "101", "111", "001", "111"]}


def test_official_use_at_holds_ctrl_during_left_click_and_releases(setup):
    from autobot.config.client_presets import official_calibration
    from autobot.core.types import Position
    from autobot.perception.calibration import GameViewCfg
    backend,s,image,kb,mouse,_=setup
    backend.calib.input=official_calibration().input
    backend.calib.game_view=GameViewCfg(region=Region(x=0,y=0,w=150,h=90),tiles_x=15,tiles_y=9,bar_colors=[])
    s.position=Obs(Position(10,10,7),1,1)
    during=[]
    click=mouse.click
    def observe_click(button):
        during.extend(kb.events)
        click(button)
    mouse.click=observe_click
    backend.send(Command(Kind.USE_AT,Priority.TRADE,"test","use",payload={"pos":Position(11,10,7)}),s)
    assert during==[("down","Key.ctrl")]
    assert mouse.clicks[-1][1]=="left"
    assert kb.events[-1]==("up","Key.ctrl")


def test_official_use_at_releases_ctrl_if_focus_is_lost(setup):
    from autobot.core.commands import InputFocusLost
    backend,_,_,kb,mouse,_=setup
    backend.calib.input.use_at_button="left"
    backend.calib.input.use_at_modifier="ctrl"
    original=kb.press
    def lose_focus(key):
        original(key)
        backend.focus.title_fn=lambda:"Browser"
    kb.press=lose_focus
    with pytest.raises(InputFocusLost):backend._use_click(10,10)
    assert mouse.clicks==[]
    assert kb.events[-1]==("up","Key.ctrl")


class Mouse(FakeMouse):
    def __init__(self): super().__init__(); self.drags = []; self.on_press = None
    def press(self, button):
        self.drags.append(("press", self.position))
        if self.on_press: self.on_press()
    def release(self, button): self.drags.append(("release", self.position))


def put_number(image, text, x, y):
    image[y:y+5, x:x+12] = 0
    for i, char in enumerate(text):
        mask = np.array([[int(c) for c in row] for row in DIGITS[char]], dtype=np.uint8)*255
        image[y:y+5, x+i*4:x+i*4+3] = mask[..., None]


@pytest.fixture
def setup(tmp_path):
    image = np.zeros((100, 160, 3), dtype=np.uint8)
    anchor = np.array([[255, 0, 255], [0, 255, 0], [255, 0, 0]], dtype=np.uint8)
    image[0:3, 0:3] = anchor[..., None]
    Image.fromarray(image[:3, :3]).save(tmp_path / "anchor.png")
    files = {}
    for digit, rows in DIGITS.items():
        mask = np.array([[int(c) for c in row] for row in rows], dtype=np.uint8)*255
        rgb = np.repeat(mask[..., None], 3, axis=2)
        file = f"{digit}.png"; files[digit] = file
        Image.fromarray(rgb).save(tmp_path / file)
    numeric = lambda x, y: NumericCfg(region=Region(x=x,y=y,w=12,h=5),
                                     colors=[ColorSpec(rgb=[255,255,255],tol=5)], digits=files)
    guard = TemplateCfg(file="anchor.png", region=Region(x=0,y=0,w=3,h=3))
    c = Calibration(name="synthetic", resolution=[160,100])
    c._base = tmp_path
    c.input.ui_settle_s = c.input.key_hold_s = 0
    c.trade_buy = TradeActionCfg(anchor=guard, quantity=Point(x=40,y=20),
        quantity_readback=numeric(40,10), confirm=Point(x=100,y=20),
        items={"potion": TradeItemCfg(select=Point(x=15,y=20),selected=guard,price=numeric(10,10))})
    c.trade_sell = c.trade_buy.model_copy(deep=True)
    c.trade_close = Point(x=150,y=5)
    icon = np.zeros((8,8,3),dtype=np.uint8); icon[::2] = [40,220,50]
    Image.fromarray(icon).save(tmp_path / "gold.png")
    Image.fromarray(np.zeros_like(icon)).save(tmp_path / "empty.png")
    for name,x in (("corpse",0),("backpack",60)):
        c.container_grids[name] = ContainerGridCfg(region=Region(x=x,y=40,w=40,h=20),
            anchor=guard,columns=2,rows=1,icon=Region(x=0,y=0,w=8,h=8),
            empty_template="empty.png",item_templates={"gold":"gold.png"},close=Point(x=x+35,y=35))
    kb, mouse = FakeKb(), Mouse()
    backend = DesktopInput(c, FocusGuard("^Client$",title_fn=lambda:"Client"),
        controller_factory=lambda:(kb,mouse),capture=lambda:image)
    s = Snapshot.empty(1)
    s.npc_window = Obs(NpcWindow("trade","NPC",(("potion",50,10),)),1,1)
    s.open_containers = Obs([
        ContainerView("corpse:c1","corpse",(("gold",5),),2,(ItemSlot(0,"gold",5),)),
        ContainerView("backpack","backpack",(),2,())],1,1)
    put_number(image,"50",10,10); put_number(image,"5",40,10)
    return backend, s, image, kb, mouse, numeric


def trade(count=5, price=50, budget=250):
    return Command(Kind.TRADE_BUY,Priority.TRADE,"trade","test",
                   payload={"item":"potion","count":count,"unit_price":price,"max_total":budget})


def test_digits_read_actual_quantity_and_reject_unknown_glyph(setup):
    backend, _, image, _, _, numeric = setup
    value, confidence = read_number(image,numeric(10,10),backend._tpl)
    assert value == 50 and confidence == 1
    image[10:15,10:22] = 255
    assert read_number(image,numeric(10,10),backend._tpl)[0] is None


def test_trade_clicks_confirm_only_after_price_quantity_and_selection_match(setup):
    backend, s, _, kb, mouse, _ = setup
    backend.send(trade(),s)
    assert mouse.clicks[-1][0] == (100,20)
    assert ("type","5") in kb.events


@pytest.mark.parametrize("condition", ["price", "quantity", "budget", "window", "anchor"])
def test_trade_refuses_uncertain_or_out_of_budget_confirmation(setup, condition):
    backend,s,image,_,mouse,_ = setup
    cmd = trade()
    if condition == "price": put_number(image,"49",10,10)
    if condition == "quantity": put_number(image,"4",40,10)
    if condition == "budget": cmd.payload["max_total"] = 249
    if condition == "window": s.npc_window = Obs.unknown(1)
    if condition == "anchor": image[:3,:3] = 0
    with pytest.raises(ValueError): backend.send(cmd,s)
    assert not any(pos == (100,20) for pos,_ in mouse.clicks)


def test_whole_stack_drag_requires_source_and_destination_confirmation(setup):
    backend,s,_,_,mouse,_ = setup
    cmd = Command(Kind.MOVE_ITEM,Priority.LOOT,"loot","test",
                  payload={"item":"gold","count":5,"src":"corpse:c1","dst":"backpack"})
    backend.send(cmd,s)
    assert mouse.drags == [("press",(10,50)),("release",(70,50))]


def test_partial_stack_without_dialog_is_rejected_before_drag(setup):
    backend,s,_,_,mouse,_ = setup
    cmd = Command(Kind.MOVE_ITEM,Priority.LOOT,"loot","test",
                  payload={"item":"gold","count":3,"src":"corpse:c1","dst":"backpack"})
    with pytest.raises(ValueError,match="diálogo"): backend.send(cmd,s)
    assert mouse.drags == []


def test_partial_stack_reads_quantity_before_confirming(setup):
    backend,s,image,_,mouse,numeric = setup
    guard = backend.calib.trade_buy.anchor
    backend.calib.quantity_dialog = QuantityDialogCfg(anchor=guard,field=Point(x=40,y=80),
        confirm=Point(x=100,y=80),readback=numeric(40,10))
    put_number(image,"3",40,10)
    cmd = Command(Kind.MOVE_ITEM,Priority.LOOT,"loot","test",
                  payload={"item":"gold","count":3,"src":"corpse:c1","dst":"backpack"})
    backend.send(cmd,s)
    assert mouse.clicks[-1][0] == (100,80)


def test_cancel_during_drag_releases_mouse_and_does_not_complete_transfer(setup):
    backend,s,_,_,mouse,_ = setup
    arb = Arbiter(backend,ManualClock(1),EventLog(),{})
    mouse.on_press = lambda: arb.disable("emergency")
    arb.propose(Command(Kind.MOVE_ITEM,Priority.LOOT,"loot","test",
                  payload={"item":"gold","count":5,"src":"corpse:c1","dst":"backpack"}))
    arb.step(s)
    assert mouse.drags == [("press",(10,50)),("release",(10,50))]
    assert arb.last_results[-1][1] == Outcome.BLOCKED_DISABLED


def test_grid_recognizes_items_and_invalidates_unrecognized_slots(setup):
    backend,_,image,_,_,_ = setup
    c = backend.calib.container_grids["corpse"]
    image[40:48,:8] = backend._tpl("gold.png")
    view = read_container(image,"corpse:c1",c,backend._tpl,lambda *args:True)
    assert view.items == (("gold",1),) and view.slots[0].index == 0
    image[40:48,20:28] = 180
    assert read_container(image,"corpse:c1",c,backend._tpl,lambda *args:True) is None


def test_flat_templates_with_different_colors_do_not_match():
    assert ncc(np.zeros((3,3,3)),np.ones((3,3,3))*255) == 0


def test_partial_inventory_does_not_invent_absence_of_items(setup):
    backend,_,image,_,_,_ = setup
    c=backend.calib
    c.container_grids={"backpack": c.container_grids["backpack"]}
    c.ui_anchor=c.trade_buy.anchor
    reader=ScreenPerception(c,lambda:image,ManualClock(1))
    assert not reader.read().supplies.known
    c.inventory_complete=True
    assert reader.read().supplies.value == {}


def test_full_destination_refuses_drag_before_mouse_down(setup):
    backend,s,_,_,mouse,_=setup
    s.open_containers=Obs([s.open_containers.value[0],
        ContainerView("backpack","backpack",(("gold",2),),2,(ItemSlot(0,"gold",1),ItemSlot(1,"gold",1)))],1,1)
    cmd=Command(Kind.MOVE_ITEM,Priority.LOOT,"loot","test",payload={
        "item":"gold","count":5,"src":"corpse:c1","dst":"backpack"})
    with pytest.raises(ValueError,match="slot livre"): backend.send(cmd,s)
    assert mouse.drags==[]


def test_equipment_drag_requires_expected_previous_item_and_slot(setup):
    from autobot.perception.calibration import EquipmentSlotCfg
    backend,s,_,_,mouse,_=setup
    backend.calib.equipment_slots["weapon"]=EquipmentSlotCfg(point=Point(x=120,y=50),anchor=backend.calib.trade_buy.anchor)
    s.equipment=Obs({"weapon":"old"},1,1)
    s.open_containers=Obs([ContainerView("backpack","backpack",(("axe",1),),2,(ItemSlot(0,"axe",1),))],1,1)
    cmd=Command(Kind.EQUIP_ITEM,Priority.TRADE,"equipamentos","test",payload={"slot":"weapon","item":"axe","previous":"old"})
    backend.send(cmd,s)
    assert mouse.drags==[("press",(70,50)),("release",(120,50))]
    cmd.payload["previous"]="wrong"
    with pytest.raises(ValueError,match="anterior"):backend.send(cmd,s)
    assert len(mouse.drags)==2


def test_defensive_mode_binding_sends_configured_hotkey(setup):
    from autobot.perception.calibration import ModeBinding
    backend,s,_,kb,_,_=setup
    backend.calib.fight_modes["defensive"]=ModeBinding(hotkey="F10")
    backend.send(Command(Kind.SET_FIGHT_MODE,Priority.TRADE,"treino","test",payload={"mode":"defensive"}),s)
    assert ("down","Key.f10") in kb.events


def test_tool_uses_only_matching_hotkey_and_visible_tile(setup):
    from autobot.perception.calibration import GameViewCfg
    from autobot.core.types import Position
    backend,s,_,kb,mouse,_=setup
    backend.calib.game_view=GameViewCfg(region=Region(x=0,y=0,w=150,h=100),tiles_x=15,tiles_y=11,bar_colors=[])
    backend.calib.tool_hotkeys={"rod":"F9"}
    s.supplies=Obs({"rod":1},1,1);s.position=Obs(Position(10,10,7),1,1)
    cmd=Command(Kind.USE_TOOL,Priority.TRADE,"treino","test",payload={"item":"rod","hotkey":"F9","pos":Position(11,10,7)})
    backend.send(cmd,s)
    assert ("down","Key.f9") in kb.events and mouse.clicks[-1][0]==(85,50)
    cmd.payload["hotkey"]="F8"
    with pytest.raises(ValueError,match="calibrada"):backend.send(cmd,s)
    assert len(mouse.clicks)==1


def test_equipment_and_mode_can_be_read_from_calibrated_templates(setup):
    from autobot.perception.calibration import EquipmentReadCfg
    backend,_,image,_,_,_=setup
    c=backend.calib;c.ui_anchor=c.trade_buy.anchor
    c.equipment_complete=True
    c.equipment_reads={"weapon":EquipmentReadCfg(region=Region(x=0,y=0,w=3,h=3),empty_template="0.png",item_templates={"axe":"anchor.png"})}
    c.fight_mode_reads={"defensive":c.trade_buy.anchor}
    screen=ScreenPerception(c,lambda:image,ManualClock(1))
    snap=screen.read()
    assert snap.equipment.value=={"weapon":"axe"} and snap.fight_mode.value=="defensive"
    image[:3,:3]=128
    assert not screen.read().equipment.known


def test_numeric_reader_rejects_identical_templates_for_different_digits(setup):
    backend,_,image,_,_,numeric=setup
    cfg=numeric(10,10)
    cfg.digits["8"]=cfg.digits["0"]
    put_number(image,"0",10,10)
    assert read_number(image,cfg,backend._tpl)[0] is None


@pytest.mark.parametrize("ambiguous_empty", [False, True])
def test_grid_rejects_ambiguous_item_or_empty_template(setup,ambiguous_empty):
    backend,_,image,_,_,_=setup
    cfg=backend.calib.container_grids["corpse"]
    if ambiguous_empty:
        cfg.item_templates={"item":"empty.png"}
    else:
        cfg.item_templates["lookalike"]="gold.png"
        image[40:48,:8]=backend._tpl("gold.png")
    assert read_container(image,"corpse:c1",cfg,backend._tpl,lambda *args:True) is None


def test_equipment_reader_does_not_guess_between_identical_icons(setup):
    from autobot.perception.calibration import EquipmentReadCfg
    backend,_,image,_,_,_=setup
    c=backend.calib
    c.ui_anchor=c.trade_buy.anchor
    c.equipment_complete=True
    c.equipment_reads={"weapon":EquipmentReadCfg(region=Region(x=0,y=0,w=3,h=3),
        empty_template="0.png",item_templates={"axe":"anchor.png","sword":"anchor.png"})}
    assert not ScreenPerception(c,lambda:image,ManualClock(1)).read().equipment.known


@pytest.mark.parametrize("name",["corpse:c1","depot:personal"])
def test_only_corpse_or_depot_cannot_declare_complete_backpack_inventory(setup,name):
    backend,_,image,_,_,_=setup
    c=backend.calib
    c.ui_anchor=c.trade_buy.anchor
    c.container_grids={name:c.container_grids["corpse"]}
    c.inventory_complete=True
    snapshot=ScreenPerception(c,lambda:image,ManualClock(1)).read()
    assert not snapshot.supplies.known
    assert snapshot.open_containers.value[0].kind==("corpse" if name.startswith("corpse") else "depot")


def test_explicit_container_kind_is_used_for_custom_window_names(setup):
    backend,_,image,_,_,_=setup
    c=backend.calib
    cfg=c.container_grids["corpse"]
    cfg.kind="corpse"
    c.container_grids={"janela_customizada":cfg}
    c.ui_anchor=c.trade_buy.anchor
    c.inventory_complete=True
    snapshot=ScreenPerception(c,lambda:image,ManualClock(1)).read()
    assert not snapshot.supplies.known
    assert snapshot.open_containers.value[0].kind=="corpse"


def test_unreadable_corpse_does_not_invalidate_complete_backpack(setup):
    backend,_,image,_,_,_=setup
    c=backend.calib
    c.container_grids={"backpack":c.container_grids["backpack"],"corpse:c1":c.container_grids["corpse"]}
    c.ui_anchor=c.trade_buy.anchor
    c.inventory_complete=True
    image[40:48,:8]=180
    snapshot=ScreenPerception(c,lambda:image,ManualClock(1)).read()
    assert snapshot.supplies.value=={}
    assert [v.ref for v in snapshot.open_containers.value]==["backpack"]


@pytest.mark.parametrize("field,value,reason",[
    ("in_protection_zone",False,"zona segura"),
    ("combat_lock",True,"trava de combate"),
])
def test_equipment_backend_rechecks_current_swap_conditions_before_drag(setup,field,value,reason):
    backend,s,_,_,mouse,_=setup
    s.in_protection_zone=Obs(True,1,1)
    s.combat_lock=Obs(False,1,1)
    setattr(s,field,Obs(value,1,1))
    cmd=Command(Kind.EQUIP_ITEM,Priority.TRADE,"equipamentos","test",
        payload={"slot":"weapon","item":"axe","previous":None,"require_safe_zone":True})
    with pytest.raises(ValueError,match=reason):
        backend.send(cmd,s)
    assert mouse.drags==[]


def test_duplicate_container_reference_is_rejected_by_backend(setup):
    backend,s,_,_,mouse,_=setup
    s.open_containers=Obs([s.open_containers.value[0],s.open_containers.value[0]],1,1)
    cmd=Command(Kind.MOVE_ITEM,Priority.LOOT,"test","test",
        payload={"item":"gold","count":1,"src":"corpse:c1","dst":"backpack"})
    with pytest.raises(ValueError,match="duplicado"):
        backend.send(cmd,s)
    assert mouse.drags==[]


@pytest.mark.parametrize("field",["in_protection_zone","combat_lock","equipment","open_containers"])
@pytest.mark.parametrize("fault",["stale","low_confidence"])
def test_equipment_backend_rejects_stale_or_low_confidence_state(setup,field,fault):
    backend,s,_,_,mouse,_=setup
    s.in_protection_zone=Obs(True,1,1)
    s.combat_lock=Obs(False,1,1)
    s.equipment=Obs({},1,1)
    observed=getattr(s,field)
    setattr(s,field,Obs(observed.value,.1,observed.ts) if fault=="low_confidence" else
            Obs(observed.value,1,observed.ts-2))
    cmd=Command(Kind.EQUIP_ITEM,Priority.TRADE,"equipamentos","test",
        payload={"slot":"weapon","item":"axe","previous":None,"require_safe_zone":True})
    with pytest.raises(ValueError):
        backend.send(cmd,s)
    assert mouse.drags==[]
