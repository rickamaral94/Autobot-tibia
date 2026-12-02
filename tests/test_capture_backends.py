import json
import time
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from autobot.core.commands import InputCancelled
from autobot.visual.desktop import WindowDesktop,WaitingForGame
from autobot.visual.wgc import WgcCapture,crop_client
from autobot.visual.service import VisualService
from .test_visual import window, FakeDesktop, finish


def black(region):return lambda:np.zeros((region.h,region.w,3),np.uint8)


def test_black_mss_uses_wgc_and_records_both_attempts():
    wgc=Mock();wgc.grab.return_value=(np.full((600,800,3),90,np.uint8),time.monotonic())
    d=WindowDesktop('^Tibia',info_fn=window,capture_factory=black,wgc_factory=lambda:wgc)
    frame=d.capture()
    assert frame.image.mean()==90 and d.last_capture['selected']=='windows_graphics_capture'
    assert d.last_capture['attempts'][0]['black_fraction']==1
    assert d.last_capture['attempts'][1]['ok']


def test_both_black_are_rejected_with_diagnostics_not_clamped_or_ignored():
    wgc=Mock();wgc.grab.return_value=(np.zeros((600,800,3),np.uint8),time.monotonic())
    d=WindowDesktop('^Tibia',info_fn=window,capture_factory=black,wgc_factory=lambda:wgc)
    with pytest.raises(ValueError,match='Captura indisponível'):d.capture()
    assert d.last_capture['selected'] is None
    assert all(not row['ok'] for row in d.last_capture['attempts'])


def test_mss_success_does_not_start_another_capture_and_focus_change_blocks_fallback():
    wgc=Mock();state=[window()]
    d=WindowDesktop('^Tibia',info_fn=lambda:dict(state[0]),
        capture_factory=lambda r:lambda:np.full((600,800,3),90,np.uint8),wgc_factory=wgc)
    d.capture();wgc.assert_not_called()
    def switched(region):
        def capture():state[0]['title']='Navegador';return np.zeros((600,800,3),np.uint8)
        return capture
    d=WindowDesktop('^Tibia',info_fn=lambda:dict(state[0]),capture_factory=switched,wgc_factory=wgc)
    with pytest.raises(WaitingForGame):d.capture()
    wgc.assert_not_called()


def test_wgc_crops_client_from_dwm_geometry_without_guessing_scale():
    w={'handle':1,'x':-990,'y':60,'w':800,'h':600}
    bgra=np.zeros((640,820,4),np.uint8);bgra[30:630,10:810]=[10,60,110,255]
    image=crop_client(bgra,w,(-1000,30,820,640))
    assert image.shape==(600,800,3) and (image[0,0]==[110,60,10]).all()
    bgra[:]=0;assert image.mean()>0
    with pytest.raises(ValueError):crop_client(np.zeros((600,800,4),np.uint8),w,(-1000,30,820,640))
    with pytest.raises(ValueError):crop_client(bgra,{**w,'x':-2000},(-1000,30,820,640))


class FakeEngine:
    def __init__(self,**kwargs):self.kwargs=kwargs;self.handlers={};self.control=Mock()
    def event(self,fn):self.handlers[fn.__name__]=fn;return fn
    def start_free_threaded(self):
        self.handlers['on_frame_arrived'](SimpleNamespace(frame_buffer=np.full((640,820,4),50,np.uint8)),Mock())
        return self.control


def test_wgc_uses_exact_hwnd_and_copies_before_releasing_native_buffer():
    made=[]
    def engine(**kwargs):obj=FakeEngine(**kwargs);made.append(obj);return obj
    w={'handle':123,'x':10,'y':30,'w':800,'h':600}
    capture=WgcCapture(engine,bounds_fn=lambda hwnd:(0,0,820,640))
    image,ts=capture.grab(w)
    assert image.shape==(600,800,3) and made[0].kwargs['window_hwnd']==123
    assert made[0].kwargs['monitor_index'] is None and made[0].kwargs['window_name'] is None
    assert ts<=time.monotonic() and made[0].control.stop.called


def test_wgc_timeout_stops_session_and_can_be_retried():
    made=[]
    class Silent(FakeEngine):
        def start_free_threaded(self):return self.control
    def engine(**kwargs):obj=Silent(**kwargs);made.append(obj);return obj
    w={'handle':123,'x':10,'y':30,'w':800,'h':600}
    capture=WgcCapture(engine,bounds_fn=lambda hwnd:(0,0,820,640),timeout_s=.01)
    with pytest.raises(ValueError,match='não entregou'):capture.grab(w)
    assert made[0].control.stop.called
    with pytest.raises(ValueError,match='não entregou'):capture.grab(w)


def test_capture_diagnostic_never_loads_model_or_clicks(tmp_path):
    d=FakeDesktop();client=Mock(side_effect=AssertionError('diagnóstico não usa IA'))
    v=VisualService(lambda:d,tmp_path,client_factory=client)
    v.start_capture(delay_s=0);report,names=finish(v)
    assert report['result']=='capture_ready' and report['clicks_sent']==0
    assert any(n.endswith('.png') for n in names) and not d.clicks
    client.assert_not_called();v.close()


def test_black_capture_report_keeps_backend_failure_details(tmp_path):
    d=Mock();d.last_capture={'attempts':[{'backend':'mss','ok':False,'black_fraction':1.0}]}
    d.capture.side_effect=ValueError('Captura preta')
    v=VisualService(lambda:d,tmp_path,client_factory=Mock())
    v.start_capture(delay_s=0);report,names=finish(v)
    assert report['result']=='failed' and report['capture_diagnostics']['attempts'][0]['black_fraction']==1
    assert not any(n.endswith('.png') for n in names)
    v.close()


def test_http_capture_diagnostic_is_authenticated_and_preserves_observation(tmp_path):
    from autobot.app import BotApp
    from autobot.sim.harness import DEFAULT_PROFILE
    from autobot.ui.server import PanelServer
    from .test_panel import call
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs')
    app.mode='real';app.bundle.profile.safety.startup_delay_s=0
    app.ctrl.set_observe(True)
    v=VisualService(FakeDesktop,tmp_path/'reports',client_factory=Mock(side_effect=AssertionError('sem modelo')))
    srv=PanelServer(app,port=0,visual_service=v)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{srv.httpd.server_address[1]}'
    try:
        assert call(url+'/api/visual/capture',{})[0]==403
        code,result=call(url+'/api/visual/capture',{},token=srv.token)
        assert code==202,result
        report,_=finish(v)
        assert report['result']=='capture_ready' and app.ctrl.observe
        assert app.ctrl.arbiter.sent_count==0
    finally:srv.shutdown();srv.httpd.server_close();app.shutdown()
