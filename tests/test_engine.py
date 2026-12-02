import io
import json
import threading
import time
import zipfile
from unittest.mock import Mock
import pytest
from autobot.engine import Agent
from autobot.settings import Settings
from autobot.simulator import SimulatedDesktop,SimulatedModel
from .test_policy import decision


def agent(tmp_path,knowledge,client=None,settings=None):
    desktop=SimulatedDesktop();client=client or SimulatedModel()
    cfg=(settings or Settings(activity='explore')).model_copy(update={'startup_delay_s':0})
    a=Agent(tmp_path,knowledge,cfg,lambda:desktop,lambda m:client)
    return a,desktop,client

def finish(a,timeout=12):
    a.thread.join(timeout);assert not a.thread.is_alive(),a.status();assert a.report and a.report.exists()
    with zipfile.ZipFile(a.report) as z:return json.loads(z.read('report.json')),z.namelist()

def test_capture_diagnostic_never_calls_model_or_sends_input(tmp_path,knowledge):
    client=Mock();a,d,_=agent(tmp_path,knowledge,client)
    try:
        a.start('capture');r,names=finish(a)
        assert r['status']['state']=='capture_ready' and r['status']['actions_sent']==0 and not r['status']['active']
        client.check.assert_not_called();assert any(x.endswith('.png') for x in names) and d.count==0
    finally:a.close()

def test_continuous_session_can_execute_more_than_three_actions_and_replaces_current_png(tmp_path,knowledge):
    client=SimulatedModel();counter=[0]
    def decide(*args):
        counter[0]+=1;x=400+counter[0]%3*100
        return decision(x=x,target_box={'x':x-50,'y':450,'w':100,'h':100},operation_done=counter[0]>1)
    client.decide=decide;cfg=Settings(activity='explore',max_actions=5);a,d,_=agent(tmp_path,knowledge,client,cfg)
    try:
        a.start();r,names=finish(a)
        assert r['status']['state']=='finished' and r['status']['actions_sent']==5 and d.count==5
        assert len(list((tmp_path/'frames').glob('*.png')))==1 and sum(n.endswith('.png') for n in names)<=3
    finally:a.close()

def test_cancelling_inflight_inference_prevents_late_clicks_and_concurrent_restart(tmp_path,knowledge):
    entered=threading.Event();release=threading.Event();client=SimulatedModel()
    def decide(*args):entered.set();assert release.wait(4);return decision()
    client.decide=decide;a,d,_=agent(tmp_path,knowledge,client)
    try:
        a.start();assert entered.wait(2);a.stop()
        with pytest.raises(ValueError):a.start()
        release.set();r,_=finish(a);assert r['status']['actions_sent']==0 and d.count==0 and r['status']['state']=='stopped'
    finally:release.set();a.close()

def test_repeated_invalid_proposals_stop_without_guessing_target(tmp_path,knowledge):
    client=SimulatedModel();client.decide=Mock(side_effect=lambda *a:decision(target='none'))
    a,d,_=agent(tmp_path,knowledge,client)
    try:
        a.start();r,_=finish(a);assert client.decide.call_count==2 and d.count==0
        assert sum(e['kind']=='model_response_rejected' for e in r['events'])==2
    finally:a.close()

def test_observe_only_and_planning_activity_cannot_send_inputs(tmp_path,knowledge):
    cfg=Settings(activity='fishing');a,d,_=agent(tmp_path,knowledge,settings=cfg)
    try:
        with pytest.raises(ValueError):a.start()
        a.settings=a.settings.model_copy(update={'observe_only':True});a.start();time.sleep(.35);a.stop();r,_=finish(a)
        assert d.count==0 and r['status']['actions_sent']==0
    finally:a.close()

def test_uncertain_inventory_operation_blocks_new_session_across_restart(tmp_path,knowledge):
    a,d,_=agent(tmp_path,knowledge)
    try:
        a.journal.pending={'action':'deposit','item_id':'T3_WOOD'};a.journal._save()
        with pytest.raises(ValueError,match='pendente'):a.start()
        a.start('capture');finish(a);assert d.count==0
    finally:a.close()

def test_strategy_chooses_reference_area_and_switches_to_return_bank_recovery(tmp_path,knowledge):
    cfg=Settings(activity='mixed');a,_,_=agent(tmp_path,knowledge,settings=cfg)
    try:
        a._update_phase(cfg,decision(), 'Swamp Cross')
        assert a.auto_home and a.work_area
        area=knowledge.resolve_zone(a.work_area);assert area
        a._update_phase(cfg,decision(zone=area['name'],hp_percent=30),area['name'])
        assert a.phase=='returning' and a._effective_settings(cfg,area['name'],[]).activity=='return'
        a._update_phase(cfg,decision(load_percent=95),'Swamp Cross');assert a.phase=='banking'
        assert a._effective_settings(cfg,'Swamp Cross',[]).activity=='bank'
        a._update_phase(cfg,decision(load_percent=20,hp_percent=100),'Swamp Cross');assert a.phase=='work'
    finally:a.close()

def test_transient_capture_failure_recovers_without_reusing_old_frame():
    from autobot.engine import FrameSource
    d=SimulatedDesktop();capture=d.capture;count=[0]
    def get():
        count[0]+=1
        if count[0]<=2:raise ValueError('transição de tela')
        return capture()
    d.capture=get;cancel=threading.Event();s=FrameSource(d,cancel,interval=.03).start()
    try:
        f,_=s.get(timeout=1);assert count[0]>=3 and f.window['title']=='Albion Online'
    finally:cancel.set();s.close()

def test_fast_heal_respects_cooldown_even_before_next_model_response(tmp_path,knowledge):
    from .test_policy import frame
    cfg=Settings(activity='pve',heal_key='1');a,d,_=agent(tmp_path,knowledge,settings=cfg)
    try:
        original=frame();assert a.guard.calibrate(decision(),original);a.guard.read(original);a.guard.read(original);a.heal_armed=True
        low=frame();low.image[6:18,8:168]=[70,70,70];low.image[6:18,8:24]=[200,20,20]
        a._monitor_frame(low,d,cfg,a.cancel);a._monitor_frame(low,d,cfg,a.cancel)
        assert d.count==1 and a.interventions==1 and not a.cancel.is_set()
    finally:a.close()


def test_real_managed_start_with_heavy_load_and_partial_bag_chooses_return_before_gameplay(tmp_path,knowledge,monkeypatch):
    from autobot import engine
    from autobot.llm import OllamaClient
    from autobot.settings import Settings
    from autobot.errors import InputCancelled
    from .test_policy import frame
    captured={}
    class Desktop:
        last_capture={}
        def capture(self):return frame()
    class Client(OllamaClient):
        def check(self):return {'ready':True}
        def decide(self,png,cfg,context,*args):
            captured.update(activity=cfg.activity,context=context,destination=cfg.destination)
            raise InputCancelled('end integration fixture')
    class Ops:
        def __init__(self,agent,*args):self.agent=agent
        def survey(self):
            self.agent.critical={'load_percent':243,'on_foot_load':243,'current_load':7,'mounted':False}
            return {'zone':'Yew Wood','hp':100,'critical':self.agent.critical}
        def ensure_mount(self,target,director):captured['mount_target']=target
        def audit(self):raise ValueError('inventory layout is not completely readable')
        def close_inventory(self):captured['inventory_closed']=True
        def read_zone(self,image):return None
    monkeypatch.setattr(engine,'SessionOps',Ops);monkeypatch.setattr(engine,'minimap_hint',lambda *a:None)
    cfg=Settings(activity='mixed',allowed_resources=['wood'])
    a=engine.Agent(tmp_path,knowledge,cfg,desktop_factory=Desktop,client_factory=Client)
    a.session='a'*24;a._run('continuous',cfg,a.cancel)
    assert captured['mount_target'] is True and 'inventory_closed' not in captured
    assert captured['activity']=='return' and captured['destination']=='Lymhurst'
    assert captured['context']['director']['goal']['purpose']=='sell'
    assert captured['context']['director']['desired_mount'] is True
    assert captured['context']['next_exit']['zone']=='Lymhurst'
    assert a.actions==0 and a.state=='stopped'
