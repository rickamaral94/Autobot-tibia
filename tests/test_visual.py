"""Contratos do modelo local, enquadramento e cancelamento antes de entradas físicas."""
import io
import json
import threading
import time
import urllib.request
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from pydantic import ValidationError

from autobot.app import BotApp
from autobot.core.commands import InputCancelled, InputFocusLost
from autobot.runtime import RuntimeBusy
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.server import PanelServer
from autobot.visual.desktop import Frame, WaitingForGame, WindowDesktop
from autobot.visual.ollama import Decision, Verification, OllamaClient, DEFAULT_MODEL
from autobot.visual.service import VisualService
from .test_panel import call


def plan(**values):
    return Decision.model_validate(dict(scene='playing',action='click',target='terrain',x=500,y=500,
                                       confidence=.95,reason='Chão livre no cenário',**values))


class FakeDesktop:
    def __init__(self):self.clicks=[];self.changed=False
    def capture(self):
        image=np.full((600,800,3),90,np.uint8)
        if self.changed:image[200:220,350:370]=180
        return Frame(image,{'handle':7,'title':'Tibia - Test','x':10,'y':20,'w':800,'h':600},time.monotonic())
    def click(self,frame,x,y,cancel):
        if cancel.is_set():raise InputCancelled('cancelado')
        self.clicks.append((x,y));self.changed=True


class FakeClient:
    model=DEFAULT_MODEL
    def __init__(self,*args):pass
    def check(self):return {'available':True,'model_ready':True,'model':self.model}
    def decide(self,*args):return plan()
    def verify(self,*args):return Verification(effect='character_moved',confidence=.95,reason='O mapa mudou em relação ao personagem.')
    def pull(self,progress,cancel):progress({'status':'success'})


def service(tmp_path,client=None,desktop=None,**kwargs):
    desktop=desktop or FakeDesktop();client=client or FakeClient()
    s=VisualService(lambda:desktop,tmp_path,lambda:{'token':'private-value'},lambda name:client,
                    delay_s=kwargs.pop('delay_s',0),settle_s=0,**kwargs)
    return s,desktop,client


def finish(s):
    s._thread.join(3)
    assert not s._thread.is_alive(),s.status()
    raw=s.read_report(s.status()['id'])
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        return json.loads(z.read('report.json')),z.namelist()


def test_local_visual_test_sends_one_click_then_verifies_and_packages_evidence(tmp_path):
    s,d,_=service(tmp_path)
    try:
        s.start('Ande um pouco')
        report,names=finish(s)
        assert d.clicks==[(400,300)] and report['result']=='movement_reported'
        assert [e['kind'] for e in report['events']].count('click_sent')==1
        assert report['metadata']['token']=='***' and 'private-value' not in json.dumps(report)
        assert 1<=len([n for n in names if n.endswith('.png')])<=3
        assert all('/' not in n and '..' not in n for n in names)
    finally:s.close()


def test_cancelling_grace_prevents_capture_model_and_click(tmp_path):
    c=FakeClient();c.decide=Mock(side_effect=AssertionError('não deve inferir'))
    s,d,_=service(tmp_path,c,delay_s=60)
    s.start('Mover');s.stop();report,names=finish(s)
    assert report['result']=='cancelled' and not d.clicks and not any(n.endswith('.png') for n in names)
    c.decide.assert_not_called()
    s.close()


def test_late_model_response_after_cancel_cannot_click_or_start_concurrent_worker(tmp_path):
    entered,release=threading.Event(),threading.Event()
    c=FakeClient()
    def decide(*args):entered.set();assert release.wait(3);return plan()
    c.decide=decide
    s,d,_=service(tmp_path,c)
    try:
        s.start('Mover');assert entered.wait(2)
        s.stop()
        with pytest.raises(RuntimeBusy):s.start('Outro teste')
        release.set();report,_=finish(s)
        assert report['result']=='cancelled' and not d.clicks
    finally:release.set();s.close()


def test_stale_model_output_is_discarded_without_click(tmp_path):
    class OldFrame(FakeDesktop):
        def capture(self):
            frame=super().capture();frame.captured_at-=5;return frame
    s,d,_=service(tmp_path,desktop=OldFrame(),max_age_s=1)
    s.start('Mover');report,_=finish(s)
    assert not d.clicks and report['result']=='not_confirmed'
    assert sum(e['kind']=='discarded' for e in report['events'])==6
    s.close()


def test_unconfirmed_movement_stops_after_two_attempts(tmp_path):
    c=FakeClient();c.verify=lambda *a:Verification(effect='uncertain',confidence=.3,reason='Não comprovado.')
    s,d,_=service(tmp_path,c)
    s.start('Mover');report,_=finish(s)
    assert len(d.clicks)==2 and report['result']=='not_confirmed'
    s.close()


def test_large_scene_changes_before_click_invalidate_the_model_decision(tmp_path):
    class Changed(FakeDesktop):
        count=0
        def capture(self):
            self.count+=1;f=super().capture();f.image[:]=60 if self.count%2 else 240;return f
    s,d,_=service(tmp_path,desktop=Changed())
    s.start('Mover');report,_=finish(s)
    assert not d.clicks and any(e.get('reason')=='scene_changed_before_click' for e in report['events'])
    s.close()


@pytest.mark.parametrize('update',[{'x':1001},{'x':True},{'x':2.5},{'scene':'menu'}, {'target':'none'}, {'action':'shell'}, {'confidence':1.2}])
def test_invalid_or_non_game_actions_are_rejected(update):
    data=plan().model_dump();data.update(update)
    with pytest.raises(ValidationError):Decision.model_validate(data)


def test_cloud_models_and_external_model_addresses_are_rejected():
    for name in ['qwen3-vl:cloud','https://remote/model','hf.co/x','name@host']:
        with pytest.raises(ValueError):OllamaClient(name)


def test_ollama_contract_uses_local_images_and_schema_without_executing_model_text():
    client=OllamaClient()
    response={'done':True,'response':plan().model_dump_json()}
    client._opener=Mock()
    client._opener.open.side_effect=lambda request,timeout:io.BytesIO(json.dumps(response).encode())
    result=client.decide(b'png','Mover',[])
    request=client._opener.open.call_args.args[0]
    body=json.loads(request.data)
    assert request.full_url=='http://127.0.0.1:11434/api/generate'
    assert body['images']==['cG5n'] and body['stream'] is False and isinstance(body['format'],dict)
    assert result.x==500


def test_ollama_does_not_accept_a_cloud_alias_from_a_local_server():
    client=OllamaClient()
    replies=[{'version':'test'},{'models':[{'name':DEFAULT_MODEL}]},
             {'capabilities':['vision'],'remote_host':'external'}]
    client._opener=Mock()
    client._opener.open.side_effect=lambda request,timeout:io.BytesIO(json.dumps(replies.pop(0)).encode())
    with pytest.raises(ValueError,match='remoto'):client.check()


def window():return {'handle':42,'title':'Tibia - Test','x':-1000,'y':30,'w':800,'h':600}


def test_window_capture_uses_client_bounds_on_negative_coordinate_monitor_and_clicks_inside():
    rects=[];mouse=SimpleNamespace(position=None,click=Mock())
    def capture(region):
        rects.append(region);return lambda:np.full((600,800,3),90,np.uint8)
    d=WindowDesktop('^Tibia - Test$',info_fn=window,capture_factory=capture,
                    input_factory=lambda:(object(),mouse),point_checker=lambda *args:True)
    f=d.capture();d.click(f,400,300,threading.Event())
    assert rects[0].x==-1000 and rects[0].w==800
    assert mouse.position==(-600,330)
    mouse.click.assert_called_once_with('left')
    with pytest.raises(ValueError):d.click(f,799,300,threading.Event())


def test_no_capture_of_other_app_or_login_screen():
    capture=Mock()
    d=WindowDesktop('^Tibia.*$',info_fn=lambda:{**window(),'title':'Tibia'},capture_factory=capture,require_character_title=True)
    with pytest.raises(WaitingForGame,match='personagem'):d.capture()
    capture.assert_not_called()
    d=WindowDesktop('^Tibia.*$',info_fn=lambda:{**window(),'title':'Personal document'},capture_factory=capture)
    with pytest.raises(WaitingForGame):d.capture()
    capture.assert_not_called()


def test_focus_change_after_capture_or_cancel_prevents_input():
    current=[window()];mouse=SimpleNamespace(position=None,click=Mock())
    d=WindowDesktop('^Tibia - Test$',info_fn=lambda:dict(current[0]),
        capture_factory=lambda r:lambda:np.full((600,800,3),90,np.uint8),input_factory=lambda:(object(),mouse),point_checker=lambda *args:True)
    f=d.capture();current[0]['handle']=99
    with pytest.raises(InputFocusLost):d.click(f,400,300,threading.Event())
    cancel=threading.Event();cancel.set()
    with pytest.raises(InputCancelled):d.click(f,400,300,cancel)
    mouse.click.assert_not_called()


def test_visual_http_requires_real_mode_and_authenticates_report_download(tmp_path):
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs')
    visual,desktop,_=service(tmp_path/'reports',delay_s=.01)
    srv=PanelServer(app,port=0,visual_service=visual)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{srv.httpd.server_address[1]}'
    try:
        assert call(url+'/api/visual/start',{'goal':'Mover'})[0]==403
        assert call(url+'/api/visual/start',{'goal':'Mover'},token=srv.token)[0]==400
        app.mode='real'
        code,result=call(url+'/api/visual/start',{'goal':'Mover'},token=srv.token)
        assert code==202,result
        finish(visual)
        assert app.ctrl.state.value=='PAUSADO' and len(desktop.clicks)==1
        endpoint=url+'/api/visual/report?id='+result['id']
        assert call(endpoint)[0]==403
        request=urllib.request.Request(endpoint,headers={'X-Token':srv.token})
        with urllib.request.urlopen(request) as r:
            assert r.headers['Content-Type']=='application/zip'
            with zipfile.ZipFile(io.BytesIO(r.read())) as z:assert 'report.json' in z.namelist()
    finally:srv.shutdown();srv.httpd.server_close();app.shutdown()


def test_overlay_at_target_point_blocks_click_even_when_tibia_has_focus():
    mouse=SimpleNamespace(position=None,click=Mock())
    d=WindowDesktop('^Tibia - Test$',info_fn=window,
        capture_factory=lambda r:lambda:np.full((600,800,3),90,np.uint8),
        input_factory=lambda:(object(),mouse),point_checker=lambda *args:False)
    frame=d.capture()
    with pytest.raises(InputFocusLost):d.click(frame,400,300,threading.Event())
    mouse.click.assert_not_called()


def test_main_emergency_cancels_pending_visual_decision(tmp_path):
    entered,release=threading.Event(),threading.Event();c=FakeClient()
    def decide(*args):entered.set();assert release.wait(3);return plan()
    c.decide=decide
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs')
    v,d,_=service(tmp_path/'visual',c)
    app.visual_agent=v
    try:
        v.start('Mover');assert entered.wait(2)
        app.control('emergency')
        release.set();report,_=finish(v)
        assert report['result']=='cancelled' and not d.clicks and not app.ctrl.arbiter.enabled
    finally:release.set();v.close();app.shutdown()
