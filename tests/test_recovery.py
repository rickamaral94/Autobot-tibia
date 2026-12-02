import io,json
from unittest.mock import Mock
import numpy as np
import pytest
from pydantic import ValidationError
from autobot.contracts import ResourceCheck,MountPlan
from autobot.llm import OllamaClient,image_payload
from autobot.recovery import Recovery,world_distance
from autobot.settings import Settings
from autobot.simulator import SimulatedDesktop,SimulatedModel
from .test_compact_contract import scene_data,plan_data
from .test_policy import decision,frame
from .test_engine import agent,finish


def facts(**extra):
    return dict(energy_current=241,energy_max=241,load_percent=None,in_combat=False,gathering=False,mounted=False,panel='none',ready_keys=[],**extra)


def gather(x=500,y=400):
    return {**plan_data(action='gather',click_x=x,click_y=y,box_left=x-20,box_top=y-20,box_width=40,box_height=40),
        'target':'resource','target_label':'wood','target_is_player':False,'target_rank':'unknown','resource_type':'wood','resource_tier':1,'key':None,'key_is_heal':None}


def mock_replies(c,replies):
    calls=[]
    def request(path,body,timeout):
        calls.append(body)
        return io.BytesIO(json.dumps({'done':True,'response':json.dumps(replies.pop(0))}).encode())
    c.request=request;return calls


def test_reported_mount_misclassified_as_wood_is_rejected_then_ground_is_chosen():
    c=OllamaClient();c.inspect_target=Mock()
    calls=mock_replies(c,[scene_data(),facts(),gather(),{'kind':'mount','confidence':.99},gather(500,500),{'kind':'player','confidence':.99},plan_data(click_x=700,box_left=650),{'kind':'ground','clear_ground':True,'confidence':.99}])
    d=c.decide(image_payload(frame().image),Settings(activity='mixed'),{},[])
    assert d.action=='move' and d.x==700 and d.target_verified
    assert sum(x['format']['title']=='TargetCheck' for x in calls)==2
    c.inspect_target.assert_not_called()


def test_mounted_worker_locates_and_verifies_dismount_control_before_gathering():
    c=OllamaClient();state=facts();state['mounted']=True
    calls=mock_replies(c,[scene_data(),state,plan_data(action='mount',click_x=87,click_y=680,box_left=60,box_top=500,box_width=90,box_height=250),{'icon':'mount','key_label':'A','confidence':.99}])
    d=c.decide(image_payload(frame().image),Settings(activity='mixed'),{},[])
    assert d.action=='mount' and d.target=='ui' and d.target_verified and d.mounted is True
    assert calls[2]['format']['title']=='MountPlan' and abs(d.x-278)<=2 and abs(d.y-949)<=2


def test_verified_resource_requires_hover_readback_of_tier_and_profile():
    c=OllamaClient();c.inspect_target=Mock(return_value=frame())
    mock_replies(c,[scene_data(),facts(),gather(750,500),{'kind':'resource','confidence':.99},{'resource_type':'wood','tier':3,'tier_text':'III','confidence':.99}])
    d=c.decide(image_payload(frame().image),Settings(activity='gather',allowed_resources=['wood']),{},[])
    assert d.action=='gather' and d.resource_tier==3 and d.target_verified
    c.inspect_target.assert_called_once()


def test_unknown_resource_tier_is_not_completed_from_the_proposed_tier():
    c=OllamaClient();c.inspect_target=Mock(return_value=frame())
    no_proof={'resource_type':None,'tier':None,'tier_text':None,'confidence':.2}
    mock_replies(c,[scene_data(),facts(),gather(750,500),{'kind':'resource','confidence':.99},no_proof,gather(250,500),{'kind':'resource','confidence':.99},no_proof,plan_data(),{'kind':'ground','clear_ground':True,'confidence':.99}])
    d=c.decide(image_payload(frame().image),Settings(activity='gather'),{},[])
    assert d.action=='move' and d.resource_tier is None
    with pytest.raises(ValidationError):ResourceCheck(resource_type='wood',tier=3,tier_text=None,confidence=.99)
    with pytest.raises(ValidationError):ResourceCheck(resource_type='wood',tier=3,tier_text='I',confidence=.99)


def test_recovery_preserves_channel_observation_and_never_interrupts_gathering():
    c=OllamaClient();state=facts();state['gathering']=True
    calls=mock_replies(c,[scene_data(),state])
    d=c.decide(image_payload(frame().image),Settings(activity='mixed'),{'recovery':{'navigation_only':True,'avoid_targets':[{'x':500,'y':400}]}},[])
    assert d.action=='wait' and d.gathering is True and len(calls)==2


def test_recovery_ignores_hud_animation_and_does_not_forget_alternating_points():
    r=Recovery();f=frame();r.sent(decision(x=500,y=400,target_box={'x':450,'y':350,'w':100,'h':100}),f)
    hud=frame();hud.image[:100]=180;hud.image[500:,600:]=190
    assert r.observe(hud)['result']=='unconfirmed' and r.rejects(decision(x=500,y=450))
    r.sent(decision(x=700,target_box={'x':650,'y':450,'w':100,'h':100}),f);r.observe(f)
    assert r.rejects(decision(x=500,y=400,target_box={'x':450,'y':350,'w':100,'h':100})) and r.rejects(decision(x=700,target_box={'x':650,'y':450,'w':100,'h':100}))
    r.sent(decision(),f);moved=frame();moved.image[200:450,100:550]=180
    assert r.observe(moved)['result']=='world_changed' and not r.avoided and r.failures==0


def test_continuous_recovers_after_failed_interaction_and_exceeds_three_inputs(tmp_path,knowledge):
    a,desktop,c=agent(tmp_path,knowledge,settings=Settings(activity='mixed',destination='Swamp Cross',max_actions=5))
    capture=desktop.capture;count=[0];contexts=[]
    def screen():
        f=capture()
        # First click has no effect; later inputs visibly change the world.
        f.image[180:440,100:600]=[50+max(0,desktop.count-1)*20,80,60]
        return f
    desktop.capture=screen
    def decide(png,cfg,context,*args):
        contexts.append(context);count[0]+=1
        if count[0]==1:return decision(action='gather',target='resource',x=500,y=400,target_box={'x':450,'y':350,'w':100,'h':100})
        return decision(x=700,y=600,target_box={'x':650,'y':550,'w':100,'h':100})
    c.decide=decide
    try:
        a.start();report,_=finish(a)
        assert report['status']['state']=='finished' and desktop.count==5
        assert contexts[1]['recovery']['navigation_only'] and contexts[1]['recovery']['avoid_targets'][0]['x']==500
        assert any(e['kind']=='action_unconfirmed' for e in report['events'])
    finally:a.close()


def test_recovery_remains_bounded_when_every_different_destination_has_no_effect(tmp_path,knowledge):
    a,desktop,c=agent(tmp_path,knowledge,settings=Settings(activity='explore',max_actions=50))
    f=frame();desktop.capture=lambda:f.__class__(f.image.copy(),dict(f.window),__import__('time').monotonic())
    points=iter([150,350,550,750,950])
    def decide(*args):
        x=next(points);return decision(x=x,y=700,target_box={'x':x-20,'y':680,'w':40,'h':40})
    c.decide=decide
    try:
        a.start();report,_=finish(a)
        assert report['status']['state']=='blocked' and desktop.count==5
        assert 'Cinco tentativas' in report['status']['note']
    finally:a.close()


def test_invalid_mount_crop_geometry_is_replanned_without_sending_an_input():
    c=OllamaClient();state=facts();state['mounted']=True
    invalid=plan_data(action='mount',click_x=950,click_y=950,box_left=950,box_top=950,box_width=100,box_height=100)
    valid=plan_data(action='mount',click_x=87,click_y=680,box_left=60,box_top=500,box_width=90,box_height=250)
    calls=mock_replies(c,[scene_data(),state,invalid,valid,{'icon':'mount','key_label':'A','confidence':.99}])
    d=c.decide(image_payload(frame().image),Settings(activity='mixed'),{},[])
    assert d.action=='mount' and len(calls)==5
    assert c.last_trace[2]['rejection'] and d.target_verified
