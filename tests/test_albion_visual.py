"""Game isolation, actual navigation-button mapping and rejected-response regression."""
import io
import json
import threading
from unittest.mock import Mock

import numpy as np
import pytest
from pydantic import ValidationError

from autobot.app import BotApp
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.server import PanelServer
from autobot.visual.desktop import WindowDesktop
from autobot.visual.native_screenshots import CaptureOptions
from autobot.visual.ollama import Decision, OllamaClient
from autobot.visual.service import VisualService
from .test_panel import call
from .test_visual import FakeClient, FakeDesktop, finish, plan, service, window


def bad_decision():
    return Decision.model_validate({**plan().model_dump(),'target':'none'})


def test_reported_invalid_model_click_retries_once_then_finishes_without_input(tmp_path):
    client=FakeClient();client.decide=Mock(side_effect=lambda *a:bad_decision())
    s,d,_=service(tmp_path,client)
    try:
        s.start('Mover');r,names=finish(s)
        assert r['result']=='invalid_model_response' and r['clicks_sent']==0 and not d.clicks
        assert client.decide.call_count==2
        assert len([e for e in r['events'] if e['kind']=='model_response_rejected'])==2
        assert any(n.endswith('.png') for n in names)
    finally:s.close()


def test_invalid_response_can_recover_only_with_new_valid_decision_and_frame(tmp_path):
    client=FakeClient();calls=[]
    def decide(png,goal,history):
        calls.append(list(history))
        if len(calls)==1:return bad_decision()
        assert 'Resposta inválida' in history[-1]['result']
        return plan()
    client.decide=decide;s,d,_=service(tmp_path,client)
    try:
        s.start('Mover');r,_=finish(s)
        assert r['result']=='movement_reported' and len(d.clicks)==1
        assert len([e for e in r['events'] if e['kind']=='capture'])==4
    finally:s.close()


def test_albion_adapter_uses_its_window_prompt_and_configured_physical_button(tmp_path):
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs');srv=PanelServer(app,port=0)
    try:
        srv.capture_options=CaptureOptions(game='albion')
        d=srv._visual_desktop();assert d.native_source is None and not d.require_character_title
        assert d.rx.fullmatch('Albion Online') and d.rx.fullmatch('Albion Online Client')
        assert not d.rx.search('Tibia - Test') and not d.rx.search('Albion Online - Google Chrome')
        d.parent_ok=lambda:True;d.info_fn=lambda:{**window(),'title':'Albion Online'}
        d.capture_factory=lambda r:lambda:np.full((600,800,3),90,np.uint8)
        kb=Mock();mouse=Mock();d.input_factory=lambda:(kb,mouse);d.point_checker=lambda *a:True
        frame=d.capture();d.click(frame,*frame.client_point(500,500),threading.Event())
        mouse.click.assert_called_once_with('right');kb.press.assert_not_called()
        client=srv._visual_client('qwen3-vl:2b-instruct')
        client._request=Mock(return_value=io.BytesIO(json.dumps({'done':True,'response':plan().model_dump_json()}).encode()))
        client.decide(b'png','Mover',[])
        payload=client._request.call_args.args[1]
        assert 'Albion Online' in payload['system'] and 'Botão de movimento: right' in payload['prompt']
        assert srv._visual_metadata()['scope']=='navigation_test_only'
    finally:srv.visual.close();srv.httpd.server_close();app.shutdown()


def test_albion_cannot_send_tibia_insert_or_click_minimap(tmp_path):
    with pytest.raises(ValidationError):CaptureOptions(game='albion',source='tibia_screenshots',directory=str(tmp_path))
    d=FakeDesktop();client=FakeClient()
    client.decide=lambda *a:Decision.model_validate({**plan().model_dump(),'target':'minimap'})
    s=VisualService(lambda:d,tmp_path,lambda:{'game':'albion'},lambda m:client,delay_s=0,settle_s=0)
    try:
        s.start('Mover');r,_=finish(s)
        assert not d.clicks and r['result']=='not_confirmed'
        assert any(e.get('reason')=='albion_requires_terrain' for e in r['events'])
    finally:s.close()


def test_albion_session_http_runs_navigation_without_tibia_controller(tmp_path):
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs');v,d,_=service(tmp_path/'reports')
    v.start_session=Mock(side_effect=AssertionError('Tibia controller must not run'))
    srv=PanelServer(app,port=0,visual_service=v)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{srv.httpd.server_address[1]}'
    try:
        options=CaptureOptions(game='albion',movement_button='left').model_dump()
        assert call(url+'/api/visual/options',options,token=srv.token)[0]==200
        app.mode='real'
        code,r=call(url+'/api/visual/session',{'goal':'Mover'},token=srv.token)
        assert code==202,r
        report,_=finish(v);assert len(d.clicks)==1 and report['mode']=='local_navigation_test'
        v.start_session.assert_not_called()
        assert call(url+'/api/control',{'action':'start'},token=srv.token)[0]==400
        other=PanelServer(app,port=0)
        try:assert other.capture_options.game=='albion' and other.capture_options.movement_button=='left'
        finally:other.visual.close();other.httpd.server_close()
    finally:srv.shutdown();srv.httpd.server_close();app.shutdown()


def test_cancelled_invalid_response_never_retries_or_clicks(tmp_path):
    entered=threading.Event();release=threading.Event();client=FakeClient()
    def decide(*a):
        entered.set();assert release.wait(3);return bad_decision()
    client.decide=Mock(side_effect=decide);s,d,_=service(tmp_path,client)
    try:
        s.start('Mover');assert entered.wait(2);s.stop();release.set()
        r,names=finish(s)
        assert r['result']=='cancelled' and not d.clicks and client.decide.call_count==1
        assert not any(n.endswith('.png') for n in names)
    finally:release.set();s.close()
