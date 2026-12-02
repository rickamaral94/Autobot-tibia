import io
import gzip
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock
import urllib.error
import urllib.request
import numpy as np
import pytest
from autobot.app import Application
from autobot.ui.server import PanelServer
from autobot.visual.desktop import WindowDesktop
from autobot.visual.wgc import crop_client,WgcCapture
from autobot.errors import InputCancelled,InputFocusLost,WaitingForGame
from autobot.economy import MarketClient
from autobot.llm import OllamaClient
from .test_policy import frame,decision


def test_desktop_accepts_only_game_window_and_blocks_covering_window():
    f=frame();w=dict(f.window);kb=Mock();mouse=Mock()
    d=WindowDesktop(info_fn=lambda:w,capture_fn=lambda _:f.image,input_factory=lambda:(kb,mouse),point_checker=lambda *a:True)
    got=d.capture();assert d.last_capture['selected']=='mss'
    d.click(got,400,300,'right',threading.Event());mouse.click.assert_called_once_with('right');assert mouse.position==(400,330)
    d.point_checker=lambda *a:False
    with pytest.raises(InputFocusLost):d.click(got,400,300,'left',threading.Event())
    for title in ['Browser - Albion Online','Albion Online - browser','Other Game']:
        w['title']=title
        with pytest.raises(WaitingForGame):d.capture()


def test_cancelled_key_is_always_released_and_resize_blocks_old_frame():
    f=frame();w=dict(f.window);cancel=threading.Event();kb=Mock();kb.press.side_effect=lambda *a:cancel.set()
    d=WindowDesktop(info_fn=lambda:w,input_factory=lambda:(kb,Mock()));d.press(f,'q',cancel)
    kb.release.assert_called_once_with('q')
    cancel.clear();w['w']+=1
    with pytest.raises(InputFocusLost):d.press(f,'q',cancel)
    with pytest.raises(ValueError):d.press(f,'enter',cancel)


def test_wgc_uses_exact_crop_and_releases_slot_after_completion():
    w={'handle':1,'title':'Albion Online','x':10,'y':20,'w':320,'h':240}
    raw=np.full((300,400,4),[10,20,30,255],np.uint8)
    assert crop_client(raw,w,(0,0,400,300)).shape==(240,320,3)
    assert crop_client(raw,w,(0,0,400,300))[0,0].tolist()==[30,20,10]
    with pytest.raises(ValueError):crop_client(raw,w,(0,0,500,300))
    control=SimpleNamespace(stop=lambda:None,is_finished=lambda:True)
    class Engine:
        def __init__(self,**kwargs):assert kwargs['window_hwnd']==1;self.callbacks={}
        def event(self,func):self.callbacks[func.__name__]=func;return func
        def start_free_threaded(self):self.callbacks['on_frame_arrived'](SimpleNamespace(frame_buffer=raw),control);return control
    reader=WgcCapture(Engine,bounds_fn=lambda _: (0,0,400,300))
    for _ in range(2):assert reader.grab(w)[0].shape==(240,320,3)
    with pytest.raises(InputCancelled):reader.grab(w,lambda:False)


def test_market_compression_server_isolation_cache_and_missing_prices():
    calls=[]
    def opener(req,timeout):
        calls.append(req)
        rows=[{'item_id':'T4_BAG','city':'Lymhurst','quality':1,'sell_price_min':0,'buy_price_max':100,'buy_price_max_date':'2026-12-02T00:00:00'}]
        data=io.BytesIO(gzip.compress(json.dumps(rows).encode()));data.headers={'Content-Encoding':'gzip'};return data
    m=MarketClient(opener,clock=lambda:1000)
    a=m.prices(['T4_BAG'],'americas',['Lymhurst']);b=m.prices(['T4_BAG'],'americas',['Lymhurst'])
    assert a==b and len(calls)==1 and a['rows'][0]['sell_price_min'] is None
    assert 'west.albion-online-data.com' in calls[0].full_url and calls[0].get_header('Accept-encoding')=='gzip'
    with pytest.raises(ValueError,match='limite'):m.prices(['T4_BAG'],'europe',['Lymhurst'])


def test_ollama_is_local_schema_bound_and_rejects_cloud_alias():
    from .test_compact_contract import scene_data,plan_data
    from autobot.llm import image_payload
    c=OllamaClient();payloads=[];responses=[scene_data(),plan_data(),dict(kind='ground',clear_ground=True,confidence=.99)]
    def request(path,body,timeout):
        payloads.append(body);return io.BytesIO(json.dumps({'done':True,'response':json.dumps(responses.pop(0))}).encode())
    c.request=request
    from autobot.settings import Settings
    assert c.decide(image_payload(frame().image),Settings(activity='explore'),{},[]).action=='move'
    assert isinstance(payloads[0]['format'],dict) and len(payloads[0]['images'])==3
    assert 'Albion' in payloads[0]['system']
    with pytest.raises(ValueError):OllamaClient('name:cloud')


def call(server,path,body=None,token=True):
    req=urllib.request.Request(server.url+path.lstrip('/'),data=json.dumps(body).encode() if body is not None else None,headers={'X-Token':server.token} if token else {})
    try:
        with urllib.request.urlopen(req,timeout=10) as r:return r.status,json.load(r)
    except urllib.error.HTTPError as exc:return exc.code,json.load(exc)


def test_http_authentication_settings_persistence_and_no_arbitrary_commands(tmp_path):
    app=Application(tmp_path,'sim');server=PanelServer(app);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        assert call(server,'api/status',token=False)[0]==403
        assert call(server,'api/control',{'action':'start'},False)[0]==403
        assert call(server,'api/control',{'action':'arbitrary_command'})[0]==400
        cfg=app.settings.model_dump();cfg['home']='Swamp Cross';cfg['activity']='explore'
        assert call(server,'api/settings',cfg)[0]==200
        cfg['unknown']=True;assert call(server,'api/settings',cfg)[0]==400
        assert call(server,'api/status')[1]['server']=='americas'
        assert call(server,'api/knowledge?kind=items&q=T4_MAIN_SWORD')[1]['total']>0
        assert call(server,'api/route',{'start':'Swamp Cross','end':'Swamp Cross'})[0]==200
        assert call(server,'api/recipe',{'item_id':'T4_MAIN_SWORD'})[1]['execution'] is False
        assert call(server,'api/report')[0]==404
        app.agent.event('probe','<script>malicious()</script>');assert call(server,'api/logs')[1]['events'][0]['note'].startswith('<script>')
        from autobot.settings import Settings
        assert Settings.load(tmp_path/'settings.json').home=='Swamp Cross'
    finally:server.shutdown()


def test_hover_checks_focus_and_cancel_and_never_presses_mouse():
    f=frame();mouse=Mock();kb=Mock()
    d=WindowDesktop(info_fn=lambda:dict(f.window),input_factory=lambda:(kb,mouse),point_checker=lambda *a:True)
    d.hover(f,400,300,threading.Event());assert mouse.position==(400,330)
    mouse.click.assert_not_called();mouse.press.assert_not_called();kb.press.assert_not_called()
    cancel=threading.Event();cancel.set()
    with pytest.raises(InputCancelled):d.hover(f,410,310,cancel)
    d.point_checker=lambda *a:False
    with pytest.raises(InputFocusLost):d.hover(f,410,310,threading.Event())
