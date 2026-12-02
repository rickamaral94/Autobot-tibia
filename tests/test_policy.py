import time
from unittest.mock import Mock
import numpy as np
import pytest
from pydantic import ValidationError
from autobot.models import Decision,Rect
from autobot.policy import Policy,MutationJournal
from autobot.settings import Settings
from autobot.visual.desktop import Frame
from autobot.vision import HealthGuard


def frame():
    image=np.full((600,800,3),70,np.uint8);image[6:18,8:168]=[200,20,20]
    return Frame(image,{'handle':1,'title':'Albion Online','x':0,'y':30,'w':800,'h':600,'monitor_scale_percent':100},time.monotonic())
def decision(**kwargs):
    fields=dict(scene='playing',action='move',target='terrain',x=500,y=500,confidence=.99,reason='Chão livre visível.',zone='Swamp Cross',zone_color='blue',hp_percent=100,vitals_confidence=.99,hp_bar=Rect(x=10,y=10,w=200,h=20),dead=False,hostile_players=False,target_is_player=False,target_label='Recurso',target_rank='normal',target_verified=True,target_box=Rect(x=450,y=450,w=100,h=100),resource_type='wood',resource_tier=2,gathering=False,in_combat=False,mounted=False)
    return Decision.model_validate({**fields,**kwargs})

@pytest.mark.parametrize('extra',[{'action':'attack','target':'none'},{'action':'move','target':'ui'},{'scene':'login'},{'x':900},{'target_box':None},{'x':True},{'confidence':float('nan')}])
def test_malformed_decision_never_becomes_an_action(extra):
    with pytest.raises(ValidationError):decision(**extra)

@pytest.mark.parametrize('extra',[{'model':'name:cloud'},{'model':'https://remote/model'},{'critical_hp':40,'retreat_hp':30},{'allowed_keys':['enter']},{'activity':'unknown'},{'heal_key':'1','allowed_keys':['q']}])
def test_invalid_settings_rejected(extra):
    with pytest.raises(ValidationError):Settings(**extra)

def test_target_scene_window_and_age_are_revalidated(knowledge):
    p=Policy(Settings(activity='explore'),knowledge);a=frame();b=frame();d=decision()
    assert p.check(d,a,b) is None
    b.window={**b.window,'x':1};assert 'janela' in p.check(d,a,b)
    b=frame();b.image[270:330,360:440]=250;assert 'destino' in p.check(d,a,b)
    b=frame();a.captured_at-=50;assert '45' in p.check(d,a,b)

def test_unknown_zone_never_authorizes_combat_or_gathering(knowledge):
    p=Policy(Settings(),knowledge);d=decision(action='attack',target='mob',zone=None,zone_color='unknown')
    assert 'zona' in p.check(d,frame(),frame(),100)
    d=decision(action='gather',target='resource',zone=None,zone_color='unknown');assert 'zona' in p.check(d,frame(),frame(),100)

def test_combat_requires_fast_health_and_normal_nonplayer_target(knowledge):
    p=Policy(Settings(activity='pve'),knowledge);d=decision(action='attack',target='mob')
    assert 'vida' in p.check(d,frame(),frame())
    assert p.check(d,frame(),frame(),100) is None
    for extra in ({'target_is_player':True},{'target_is_player':None},{'target_rank':'boss'},{'hostile_players':True}):
        bad=decision(action='attack',target='mob',**extra);assert p.check(bad,frame(),frame(),100)

def test_gathering_tier_channel_and_load_limits(knowledge):
    p=Policy(Settings(activity='gather'),knowledge)
    d=decision(action='gather',target='resource');assert p.check(d,frame(),frame(),100) is None
    for extra in ({'resource_tier':8},{'gathering':True},{'load_percent':95},{'in_combat':True}):assert p.check(decision(action='gather',target='resource',**extra),frame(),frame(),100)

def test_ready_key_and_heal_priority_are_enforced(knowledge):
    p=Policy(Settings(activity='pve'),knowledge)
    d=decision(action='cast',target='mob',key='q');assert 'pronto' in p.check(d,frame(),frame(),100)
    d=decision(action='cast',target='mob',key='q',ready_keys=['q']);assert p.check(d,frame(),frame(),100) is None
    assert 'cura' in p.check(d,frame(),frame(),30)
    d=decision(action='cast',target='ui',key='1',ready_keys=['1'],key_is_heal=True);assert p.check(d,frame(),frame(),30) is None

def test_pixel_health_guard_requires_two_readings_and_resets_on_geometry_change():
    g=HealthGuard();f=frame();d=decision();assert g.calibrate(d,f)
    assert g.read(f) is None and g.read(f)==100 and g.armed
    f.window={**f.window,'w':1000};assert g.read(f) is None and not g.armed
    g=HealthGuard();assert not g.calibrate(decision(hp_percent=50),frame())

def test_pending_mutation_survives_restart_and_requires_matching_readback(tmp_path):
    p=tmp_path/'operation.json';j=MutationJournal(p)
    d=decision(action='deposit',target='ui',panel='bank',item_id='T3_WOOD',item_count=20,destination_item_count=10,destination_box=Rect(x=650,y=450,w=100,h=100))
    j.begin(d);other=MutationJournal(p);assert other.pending['item_id']=='T3_WOOD'
    assert not other.reconcile(decision(panel='bank',item_id='T3_WOOD',item_count=0,destination_item_count=25,operation_done=True))
    assert other.reconcile(decision(panel='bank',item_id='T3_WOOD',item_count=0,destination_item_count=30,operation_done=True));assert MutationJournal(p).pending is None

def test_corrupted_mutation_record_never_resumes_silently(tmp_path):
    p=tmp_path/'operation.json';p.write_text('bad',encoding='utf-8');j=MutationJournal(p)
    assert j.pending and j.pending['action']=='unknown'
    with pytest.raises(ValueError):j.begin(decision())

def test_default_bank_policy_uses_real_raw_material_classification_and_protects_gear(knowledge):
    p=Policy(Settings(activity='bank'),knowledge)
    common=dict(action='deposit',target='ui',panel='bank',item_count=20,destination_item_count=10,destination_box=Rect(x=650,y=450,w=100,h=100))
    assert knowledge.by_id['T3_WOOD']['category']=='crafting'
    for ident in ['T3_WOOD','T3_ORE','T3_HIDE','T3_FIBER','T3_ROCK']:
        assert p.check(decision(item_id=ident,**common),frame(),frame(),100) is None
    for ident in ['T4_WOOD','T3_BAG','T3_MAIN_SWORD']:
        assert p.check(decision(item_id=ident,**common),frame(),frame(),100)


@pytest.mark.parametrize("mounted",[True,None])
def test_combat_cannot_use_model_ready_keys_while_mounted_or_uncertain(knowledge,mounted):
    p=Policy(Settings(activity="pve"),knowledge)
    for action in ("attack","cast"):
        d=decision(action=action,target="mob",key="q",ready_keys=["q"],mounted=mounted)
        assert "montaria" in p.check(d,frame(),frame(),100)


@pytest.mark.parametrize("action,target",[("move","terrain"),("gather","resource"),("attack","mob"),("loot","loot"),("mount","ui")])
def test_a_proposal_alone_cannot_authorize_world_input(knowledge,action,target):
    d=decision(action=action,target=target,target_verified=False)
    assert "separadamente" in Policy(Settings(),knowledge).check(d,frame(),frame(),100)


def test_heavy_return_can_cross_verified_city_exit_without_restarting_work(knowledge):
    d=decision(action='travel',target='terrain',zone='Yew Wood',zone_color='yellow',next_zone='Lymhurst',load_percent=243,mounted=True)
    assert Policy(Settings(activity='return'),knowledge).check(d,frame(),frame()) is None
    bad=d.model_copy(update={'next_zone':'unknown'})
    assert 'saída' in Policy(Settings(activity='return'),knowledge).check(bad,frame(),frame())
