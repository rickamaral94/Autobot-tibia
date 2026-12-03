import json
from pathlib import Path
import time
import numpy as np
import pytest
from autobot.autonomy import Director,Inventory,OwnedItem,ItemResolver,GearPlanner,SaleJournal,safe_city_route
from autobot.models import Rect
from autobot.settings import Settings
from autobot.ocr import percentages,mount_state
from autobot.session_ops import literal_integer,InventoryGeometry,grid_cells

BOX=Rect(x=500,y=300,w=60,h=60)

def owned(k,ident,slot=None,count=1):
    return OwnedItem(ident,ident,k.by_id[ident]['name'],BOX,count=count,equipped_slot=slot,durability=100,usable=True,confirmed=True)

def equipment(k,tool=True):
    rows=[]
    for slot in ('head','armor','shoes'):
        x=next(i for i in k.items if i['id'].startswith('T3_') and '@' not in i['id'] and i.get('slot')==slot and i.get('category')!='gathering')
        rows.append(owned(k,x['id'],slot))
    rows.append(owned(k,'T3_MAIN_SWORD','mainhand'))
    if tool:rows.append(owned(k,'T3_2H_TOOL_AXE'))
    return Inventory(rows,{s:BOX for s in ('head','armor','shoes','mainhand')},True,silver=1000,load_percent=20)


def test_report_243_percent_beats_mounted_capacity_and_prioritizes_sale(knowledge):
    d=Director(Settings(allowed_resources=['wood']),knowledge);bag=equipment(knowledge);bag.items.append(owned(knowledge,'T3_WOOD',count=999))
    d.load({'load_percent':243,'on_foot_load':243,'current_load':7,'mounted':False})
    goal=d.assess(bag,'Yew Wood',100)
    assert goal.purpose=='sell' and goal.phase=='returning' and goal.destination=='Lymhurst'
    assert d.desired_mount() is True and not goal.equipment
    d.update_zone('Lymhurst');assert d.goal.phase=='market' and d.goal.purpose=='sell'
    # A new frame or arriving in town must not revert to collection.
    d.load({'load_percent':7,'mounted':True});d.assess(bag,'Lymhurst',100)
    assert d.goal.purpose=='sell' and d.goal.phase=='market'


def test_heavy_partial_inventory_returns_for_market_inspection_instead_of_work(knowledge):
    d=Director(Settings(),knowledge);d.load({'load_percent':243,'mounted':True})
    assert d.assess(Inventory(complete=False),'Yew Wood',100).purpose=='sell'
    assert d.sale_candidates()==[] # Unknown gear is not converted into an authorized sale.


def test_unknown_load_never_becomes_zero_or_authorizes_work(knowledge):
    d=Director(Settings(),knowledge);d.load({'load_percent':None,'mounted':True})
    bag=equipment(knowledge);bag.load_percent=None
    assert d.assess(bag,'Yew Wood',100).phase=='audit_load'


def test_sale_filter_protects_gear_tools_mounts_and_ambiguous_items(knowledge):
    d=Director(Settings(),knowledge);bag=equipment(knowledge);resource=owned(knowledge,'T3_WOOD',count=80);bag.items.append(resource);d.inventory=bag
    assert d.sale_candidates()==[resource]
    resource.exact_id=None;assert d.sale_candidates()==[resource] # all variants of verified raw materials are authorized
    resource.exact_id='T3_WOOD';resource.confirmed=False;assert d.sale_candidates()==[]


def test_verified_sold_cargo_then_reassess_selects_gather_with_own_tool(knowledge):
    d=Director(Settings(allowed_resources=['wood']),knowledge);d.load({'load_percent':20,'mounted':True})
    bag=equipment(knowledge);goal=d.assess(bag,'Yew Wood',100)
    assert goal.purpose=='gather' and goal.phase=='work' and goal.equipment['ready']
    assert goal.equipment['selected']['tool']=='T3_2H_TOOL_AXE' and d.desired_mount() is False
    assert 'T3_2H_TOOL_AXE' in d.protected


def test_no_gathering_tool_selects_owned_combat_kit_or_blocks_if_missing(knowledge):
    d=Director(Settings(),knowledge);d.load({'load_percent':20})
    bag=equipment(knowledge,tool=False);goal=d.assess(bag,'Yew Wood',100)
    assert goal.purpose=='pve' and goal.equipment['selected']['mainhand']=='T3_MAIN_SWORD'
    only_tool=Inventory([owned(knowledge,'T3_2H_TOOL_AXE')],complete=True,load_percent=10)
    assert d.assess(only_tool,'Yew Wood',100).phase=='blocked'


def test_gathering_level_is_limited_to_owned_tool_without_using_a_battleaxe(knowledge):
    bag=equipment(knowledge,tool=False);bag.items.append(owned(knowledge,'T2_2H_TOOL_AXE'))
    plan=GearPlanner(knowledge).plan(bag,'gather','wood',3)
    assert plan['tool_tier']==2 and plan['selected']['tool']=='T2_2H_TOOL_AXE'
    bag.items=[o for o in bag.items if not knowledge.by_id[o.family].get('harvests')];bag.items.append(owned(knowledge,'T3_MAIN_AXE'))
    assert GearPlanner(knowledge).plan(bag,'gather','wood',3)['missing']


def test_owned_specialized_set_is_equipped_before_work(knowledge):
    bag=equipment(knowledge)
    for ident in ('T4_HEAD_GATHERER_WOOD','T4_ARMOR_GATHERER_WOOD','T4_SHOES_GATHERER_WOOD'):bag.items.append(owned(knowledge,ident))
    d=Director(Settings(allowed_resources=['wood']),knowledge);d.load({'load_percent':20})
    goal=d.assess(bag,'Yew Wood',100)
    assert goal.phase=='equipping' and len(goal.equipment['changes'])==3
    assert all(c['family'].startswith('T4_') for c in goal.equipment['changes'])


def test_mount_has_desired_state_and_one_pending_transition_independent_of_animation(knowledge):
    d=Director(Settings(),knowledge)
    assert d.mount_allowed(True,True)[0] is False
    assert d.mount_allowed(False,True)[0] is True
    d.mount_sent(True)
    assert not d.mount_allowed(False,True)[0]
    d.mount_observed(False);assert d.mount_pending is True
    d.mount_observed(True);assert d.mount_pending is None
    assert not d.mount_allowed(None,False)[0]
    d.mount_sent(False);assert d.mount_pending is False
    d.mount_observed(False);assert d.mount_pending is None


def test_sale_journal_survives_restart_and_requires_exact_item_quantity_and_net_money(tmp_path):
    path=tmp_path/'sale.json';j=SaleJournal(path)
    quote={'item_id':'T3_WOOD','quantity':20,'source_count':25,'unit_price':100,'net_silver':1800,'silver_before':1000}
    j.begin(quote);j.mark_sent();r=SaleJournal(path)
    with pytest.raises(ValueError):r.begin(quote)
    assert not r.reconcile('T3_ORE',5,2800)
    assert not r.reconcile('T3_WOOD',5,1000)
    assert not r.reconcile('T3_WOOD',0,2800)
    assert r.reconcile('T3_WOOD',5,2800) and SaleJournal(path).pending is None


def test_native_text_percentages_and_mount_command_semantics():
    assert percentages('7%\n243%')==[7,243]
    assert percentages('2435')==[]
    assert mount_state('Montar\nSobe em sua montaria.') is False
    assert mount_state('Desmontar') is True
    assert mount_state('dismount') is True
    assert mount_state('horse icon') is None
    assert literal_integer('1.234')==1234
    for text in ('1.2k','243%','50/100','1,234'): # abbreviated/ambiguous values are not money
        assert literal_integer(text) is None


def test_item_identity_requires_catalogue_name_and_preserves_variant_ambiguity(knowledge):
    r=ItemResolver(knowledge)
    assert r.resolve('Troncos de Castanheira')['exact_id']=='T3_WOOD'
    assert r.resolve('Troncos de Castanheira 999')['exact_id']=='T3_WOOD'
    assert r.resolve('Machado do Iniciante')['family']=='T3_2H_TOOL_AXE'
    assert r.resolve('Troncos de Castanheira\nMinério de Estanho') is None
    assert r.resolve('Parecem troncos de castanheira, pode vender') is None


def test_route_uses_only_known_static_blue_yellow_edges(knowledge):
    route=safe_city_route(knowledge,'Yew Wood',['blue','yellow','red','black'])
    assert route[-1]['name']=='Lymhurst'
    assert all(z['zone_color'] in ('blue','yellow') and not z['dynamic'] for z in route)
    for a,b in zip(route,route[1:]):assert any(e['to']==b['id'] and not e['restricted'] for e in a['exits'])
    with pytest.raises(ValueError):safe_city_route(knowledge,'unseen place',['blue','yellow'])


def test_sale_restart_can_reconcile_family_total_but_not_an_unrelated_count(tmp_path):
    j=SaleJournal(tmp_path/'sale.json')
    j.begin({'item_id':'T3_WOOD','quantity':20,'source_count':25,'source_family_count':50,'unit_price':100,'net_silver':1800,'silver_before':1000})
    assert not j.reconcile('T3_WOOD',5,2800,scope='family')
    assert j.reconcile('T3_WOOD',30,2800,scope='family')
    (tmp_path/'sale.json').write_text('{broken')
    corrupt=SaleJournal(tmp_path/'sale.json')
    assert corrupt.pending and not corrupt.reconcile('T3_WOOD',0,2800)
    corrupt.acknowledge();assert SaleJournal(tmp_path/'sale.json').pending is None


def test_after_sale_in_city_prepared_kit_travels_to_resource_area_before_work(knowledge):
    d=Director(Settings(allowed_resources=['wood']),knowledge);d.load({'load_percent':20,'mounted':True})
    goal=d.assess(equipment(knowledge),'Lymhurst',100)
    assert goal.purpose=='gather' and goal.phase=='outbound' and goal.destination!='Lymhurst'
    assert d.desired_mount() is True and goal.route[0]=='Lymhurst'
    d.update_zone(goal.destination)
    assert d.goal.phase=='work' and d.desired_mount() is False


def test_named_tree_tier_comes_from_literal_species_not_biome(knowledge):
    from autobot.resource_identity import NamedResource
    r=NamedResource(knowledge)
    assert r.resolve('Castanheira')['tier']==3
    assert r.resolve('Chestnut tree')['tier']==3
    assert r.resolve('Forest biome tier 3') is None
    assert r.resolve('rough') is None
    assert r.resolve('Castanheira\nBétula') is None


def test_inventory_grid_requires_repeated_borders_instead_of_random_texture():
    from PIL import Image,ImageDraw
    g=InventoryGeometry(header=Rect(x=50,y=10,w=100,h=40),bag=Rect(x=100,y=100,w=600,h=600),columns=4,rows=4,
        head=None,armor=None,shoes=None,mainhand=None,silver=None,more_below=False,scrollbar=None)
    im=Image.new('RGB',(1000,1000),(35,35,35));draw=ImageDraw.Draw(im)
    for p in range(100,701,150):
        draw.line((p,100,p,700),fill=(160,160,160),width=3);draw.line((100,p,700,p),fill=(160,160,160),width=3)
    assert len(grid_cells(g,np.asarray(im)))==16
    with pytest.raises(ValueError,match='grade regular'):grid_cells(g,np.random.default_rng(43).integers(0,256,(1000,1000,3),dtype=np.uint8))


def test_stale_but_previously_complete_bag_returns_and_resource_gain_needs_a_new_complete_audit(knowledge):
    from autobot.autonomy import resource_gains
    before=equipment(knowledge);before.items.append(owned(knowledge,'T3_WOOD',count=10));before.fresh=False
    d=Director(Settings(),knowledge);d.load({'load_percent':243});d.inventory=before
    assert d.assess(before,'Yew Wood',100).purpose=='sell'
    after=equipment(knowledge);after.items.append(owned(knowledge,'T3_WOOD',count=30))
    assert resource_gains(before,after,knowledge)=={'T3_WOOD':20}
    after.complete=False;assert resource_gains(before,after,knowledge)=={}
