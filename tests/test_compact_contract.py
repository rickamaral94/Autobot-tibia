import io
import json
import threading
import numpy as np
import pytest
from pydantic import ValidationError
from autobot.contracts import SceneRead,GameplayFacts,GameplayRead,NavigationPlan,GameplayPlan,InventoryPlan,MountPlan,GroundCheck,TargetCheck,MountControlCheck,ResourceCheck,compose
from autobot.llm import OllamaClient
from autobot.errors import InputCancelled
from autobot.policy import Policy
from autobot.settings import Settings
from .test_policy import frame


def scene_data(**extra):
    return {**dict(scene='playing',player_alive=True,confidence=.99,zone_name='Swamp Cross',zone_color='blue',hp_current=1000,hp_max=1000,vitals_confidence=.99,hostile_players=False),**extra}


def plan_data(**extra):
    return {**dict(action='move',click_x=600,click_y=500,box_left=550,box_top=450,box_width=100,box_height=100,confidence=.99,reason='Empty ground to the right.'),**extra}

@pytest.mark.parametrize('schema',[SceneRead,GameplayFacts,GameplayRead,NavigationPlan,GameplayPlan,InventoryPlan,MountPlan,GroundCheck,TargetCheck,MountControlCheck,ResourceCheck])
def test_every_model_field_is_explicitly_required(schema):
    contract=schema.model_json_schema()
    assert set(contract['required'])==set(contract['properties']) and '$defs' not in contract
    assert contract['additionalProperties'] is False

def test_old_missing_liveness_and_box_payloads_cannot_be_silently_completed():
    observed=scene_data();del observed['player_alive']
    with pytest.raises(ValidationError):SceneRead.model_validate(observed)
    plan=plan_data();del plan['box_width']
    with pytest.raises(ValidationError):NavigationPlan.model_validate(plan)
    with pytest.raises(ValidationError):NavigationPlan.model_validate(plan_data(reason='Narrative '*100))

def test_compact_reading_maps_crop_geometry_and_supplies_explicit_liveness(knowledge):
    d=compose(SceneRead.model_validate(scene_data()),NavigationPlan.model_validate(plan_data()))
    assert d.dead is False and d.hp_percent==100
    assert d.hp_bar is None  # região física exige leitura de pixels, não um retângulo inventado
    assert d.target=='terrain' and d.target_box.x==550
    assert 'separadamente' in Policy(Settings(activity='explore'),knowledge).check(d,frame(),frame())
    d.target_verified=True
    assert Policy(Settings(activity='explore'),knowledge).check(d,frame(),frame()) is None

def test_unknown_liveness_remains_unknown_and_is_still_blocked(knowledge):
    d=compose(SceneRead.model_validate(scene_data(player_alive=None,hp_current=None,hp_max=None)),NavigationPlan.model_validate(plan_data()))
    assert d.dead is None
    assert 'vivo' in Policy(Settings(activity='explore'),knowledge).check(d,frame(),frame())

def test_inconsistent_hp_and_target_geometry_are_rejected():
    with pytest.raises(ValidationError):SceneRead.model_validate(scene_data(player_alive=True,hp_current=0))
    with pytest.raises(ValidationError):SceneRead.model_validate(scene_data(hp_current=1001))
    with pytest.raises(ValidationError):NavigationPlan.model_validate(plan_data(click_x=900))

def test_model_uses_three_short_contracts_and_explicit_hud_crops():
    c=OllamaClient();calls=[];responses=[scene_data(),plan_data(),dict(kind='ground',clear_ground=True,confidence=.99)]
    def request(path,body,timeout):
        calls.append(body)
        return io.BytesIO(json.dumps({'done':True,'done_reason':'stop','response':json.dumps(responses.pop(0))}).encode())
    c.request=request
    from autobot.llm import image_payload
    original=frame().image
    d=c.decide(image_payload(original),Settings(activity='explore'),{},[],original)
    assert len(calls)==3 and len(calls[0]['images'])==3 and len(calls[1]['images'])==1 and len(calls[2]['images'])==2
    assert set(calls[0]['format']['required'])==set(calls[0]['format']['properties'])
    assert set(calls[1]['format']['properties'])==set(NavigationPlan.model_fields)
    assert calls[0]['options']['num_predict']<1600 and 'JSON SCHEMA' in calls[0]['prompt']
    assert d.dead is False and [x['stage'] for x in c.last_trace]==['scene','action','verify_ground']

def test_cancel_after_scene_read_does_not_request_action():
    c=OllamaClient();cancel=threading.Event();calls=[]
    def request(*args,**kwargs):
        calls.append(args);cancel.set()
        return io.BytesIO(json.dumps({'done':True,'response':json.dumps(scene_data())}).encode())
    c.request=request
    from autobot.llm import image_payload
    with pytest.raises(InputCancelled):c.decide(image_payload(frame().image),Settings(activity='explore'),{},[],cancel=cancel)
    assert len(calls)==1

def test_mount_or_player_target_is_replanned_before_any_action_is_returned():
    from autobot.llm import image_payload
    c=OllamaClient();calls=[]
    replies=[scene_data(),plan_data(),dict(kind='mount',clear_ground=True,confidence=.99),plan_data(click_x=750,box_left=700),dict(kind='ground',clear_ground=True,confidence=.99)]
    def request(path,body,timeout):
        calls.append(body);return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request
    d=c.decide(image_payload(frame().image),Settings(activity='explore'),{},[])
    assert d.x==750 and d.target_verified and len(calls)==5
    assert 'REJECTED POINT' in calls[3]['prompt']

def test_pixel_bar_location_uses_red_health_with_blue_energy_and_requires_full_health():
    from autobot.vision import HealthGuard,locate_full_player_bar
    image=np.full((600,800,3),[40,55,45],np.uint8)
    image[30:38,55:155]=[200,20,20];image[43:49,55:155]=[20,35,200]
    f=frame();f.image=image
    d=compose(SceneRead.model_validate(scene_data()),NavigationPlan.model_validate(plan_data()))
    g=HealthGuard();assert g.calibrate(d,f) and g.source=='pixel_header'
    assert g.box.w<200 and g.box.h<30
    assert g.read(f) is None and g.read(f)==100
    half=compose(SceneRead.model_validate(scene_data(hp_current=500)),NavigationPlan.model_validate(plan_data()))
    assert not HealthGuard().calibrate(half,f)


def test_uncertain_ground_checks_and_failed_alternative_return_no_action():
    from autobot.contracts import GroundingRejected
    from autobot.llm import image_payload
    c=OllamaClient()
    replies=[scene_data(),plan_data(),dict(kind='unknown',clear_ground=True,confidence=.99),plan_data(click_x=750,box_left=700),dict(kind='player',clear_ground=True,confidence=.99),plan_data(click_x=350,box_left=300),dict(kind='unknown',clear_ground=False,confidence=.99)]
    def request(*args,**kwargs):
        return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request
    with pytest.raises(GroundingRejected):c.decide(image_payload(frame().image),Settings(activity='explore'),{},[])
    assert len(c.last_trace)==7


def test_gameplay_read_preserves_unknown_load_and_explicit_combat_facts():
    state=GameplayRead.model_validate({**scene_data(), 'energy_current':241,'energy_max':241,'load_percent':None,
        'in_combat':False,'gathering':False,'mounted':True,'panel':'none','ready_keys':[]})
    plan=GameplayPlan.model_validate({**plan_data(),'target':'terrain','target_label':None,'target_is_player':None,
        'target_rank':'unknown','resource_type':None,'resource_tier':None,'key':None,'key_is_heal':None})
    d=compose(state,plan)
    assert d.energy_percent==100 and d.load_percent is None and d.dead is False
    assert d.mounted is True and d.in_combat is False and d.gathering is False


def test_continuous_mode_reads_status_separately_from_minimap():
    from autobot.llm import image_payload
    c=OllamaClient();calls=[]
    facts=dict(energy_current=241,energy_max=241,load_percent=None,in_combat=False,gathering=False,mounted=False,panel='none',ready_keys=[])
    plan={**plan_data(),'target':'terrain','target_label':None,'target_is_player':None,'target_rank':'unknown',
          'resource_type':None,'resource_tier':None,'key':None,'key_is_heal':None}
    replies=[scene_data(),facts,plan,dict(kind='ground',clear_ground=True,confidence=.99)]
    def request(path,body,timeout):
        calls.append(body);return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request
    d=c.decide(image_payload(frame().image),Settings(activity='mixed'),{},[])
    assert d.mounted is False and d.energy_percent==100 and d.panel=='none'
    assert set(calls[0]['format']['properties'])==set(SceneRead.model_fields)
    assert set(calls[1]['format']['properties'])==set(GameplayFacts.model_fields)
    assert [t['stage'] for t in c.last_trace]==['scene','status','action','verify_ground']


def test_director_native_load_overrides_wrong_model_zero_and_pending_mount_never_replans():
    from autobot.llm import image_payload
    c=OllamaClient();calls=[]
    facts=dict(energy_current=2435,energy_max=2435,load_percent=0,in_combat=False,gathering=False,mounted=True,panel='none',ready_keys=[])
    replies=[scene_data(),facts]
    def request(path,body,timeout):
        calls.append(body);return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request
    c.critical_probe=lambda image:dict(load_percent=243,mounted=False,mount_pending=True)
    d=c.decide(image_payload(frame().image),Settings(),{'director':{'desired_mount':True}},[],frame().image)
    assert d.load_percent==243 and d.mounted is False and d.action=='wait'
    assert len(calls)==2 and 'montaria' in d.reason


def test_return_movement_with_native_mounted_state_does_not_request_another_mount():
    from autobot.llm import image_payload
    c=OllamaClient();calls=[]
    replies=[scene_data(),plan_data(),dict(kind='ground',clear_ground=True,confidence=.99)]
    def request(path,body,timeout):
        calls.append(body);return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request;c.critical_probe=lambda image:dict(load_percent=243,mounted=True,mount_pending=None)
    d=c.decide(image_payload(frame().image),Settings(activity='return'),{'director':{'desired_mount':True}},[],frame().image)
    assert d.action=='move' and d.mounted is True and d.load_percent==243
    assert calls[1]['format']['properties']['action']['enum']==['wait','move','retreat']
