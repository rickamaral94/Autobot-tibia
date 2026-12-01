import io
import threading
import time
import urllib.request

from PIL import Image
import pytest

from autobot.app import BotApp
from autobot.core.types import Connection, Obs, Snapshot
from autobot.perception.validator import PerceptionValidator
from autobot.runtime import RuntimeBusy
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.capture import CalibrationCapture
from autobot.ui.server import PanelServer
from .test_panel import call


def png():
    out=io.BytesIO();Image.new('RGB',(80,60),'green').save(out,format='PNG');return out.getvalue()


def test_default_capture_delay_is_five_and_cancellation_preserves_image():
    called=threading.Event();c=CalibrationCapture(lambda:called.set() or {'png':png()})
    try:
        c.set_image(b'previous');status=c.start()
        assert status['delay_s']==5 and status['remaining_s']==5 and status['state']=='waiting'
        assert not called.is_set()
        with pytest.raises(RuntimeBusy):c.start()
        assert c.cancel(status['id'])['state']=='cancelled'
        c._thread.join(1)
        assert not called.is_set() and c.image==b'previous'
    finally:c.close()


def test_capture_waits_before_provider_and_publishes_once():
    called=threading.Event();times=[]
    def capture():
        times.append(time.perf_counter());called.set();return {'png':png(),'window_title':'Tibia - Test'}
    c=CalibrationCapture(capture,delay_s=.02);started=time.perf_counter()
    try:
        state=c.start();assert called.wait(2);c._thread.join(1)
        assert times[0]-started>=.02 and len(times)==1
        assert c.status(state['id'])['state']=='ready' and c.status()['window_title']=='Tibia - Test'
        assert c.image.startswith(b'\x89PNG')
        with pytest.raises(ValueError):c.status('old-id')
        c.set_image(b'uploaded')
        assert c.status()['state']=='cancelled' and c.image==b'uploaded'
        assert 'window_title' not in c.status()
        with pytest.raises(ValueError):c.read_image(state['id'])
    finally:c.close()


def test_cancelled_inflight_capture_cannot_replace_uploaded_image_or_spawn_workers():
    entered,release=threading.Event(),threading.Event()
    def capture():
        entered.set();release.wait(3);return {'png':b'late'}
    c=CalibrationCapture(capture,delay_s=0)
    try:
        c.start();assert entered.wait(1)
        c.set_image(b'uploaded')
        with pytest.raises(RuntimeBusy):c.start()
        release.set();c._thread.join(1)
        assert c.image==b'uploaded' and c.status()['state']=='cancelled'
    finally:release.set();c.close()


def test_capture_failure_and_shutdown_do_not_publish_late_results():
    def fail():raise RuntimeError('capture unavailable')
    c=CalibrationCapture(fail,delay_s=0)
    c.start();c._thread.join(1)
    assert c.status()['state']=='failed' and c.status()['error']=='capture unavailable'
    c.close()
    with pytest.raises(ValueError):c.start()


def test_capture_http_is_nonblocking_token_protected_and_keeps_status_available(tmp_path):
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path)
    called=threading.Event()
    srv=PanelServer(app,port=0,capture_provider=lambda:called.set() or {'png':png()})
    thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
    url=f'http://127.0.0.1:{srv.httpd.server_address[1]}'
    try:
        assert call(url+'/api/calibration/capture',{})[0]==403
        code,data=call(url+'/api/calibration/capture',{},token=srv.token)
        assert code==202 and data['remaining_s']==5
        assert call(url+'/api/status')[0]==200 and not called.is_set()
        assert call(url+'/api/calibration/capture',{},token=srv.token)[0]==503
        code,status=call(url+'/api/calibration/capture/status?id='+data['id'])
        assert code==200 and status['state']=='waiting'
        assert call(url+'/api/calibration/capture/cancel',{'id':data['id']},token=srv.token)[0]==200
        assert app.ctrl.arbiter.sent_count==0
    finally:srv.shutdown();srv.httpd.server_close();app.shutdown()


def test_unknown_connection_is_not_presented_as_offline_and_ui_note_is_preserved():
    s=Snapshot.empty(0,'test');s.ui_ok=Obs(False,1,0,'test','resolução 1920x1080 != calibrada 0x0')
    health=PerceptionValidator().check(s,0)
    assert 'resolução' in health.reasons['ui']
    assert all('offline' not in health.reasons[k] for k in ('vitals','position','creatures','inventory'))
    s.connection=Obs(Connection.OFFLINE,1,0,'test')
    assert 'offline confirmado' in PerceptionValidator().check(s,0).reasons['vitals']


@pytest.mark.parametrize('field', ['connection','ui_ok'])
def test_stale_or_low_confidence_connection_ui_does_not_authorize_reading(field):
    for confidence,ts in [(0.1,0),(1,-10)]:
        s=Snapshot.empty(0,'test');s.ui_ok=Obs(True,1,0,'test');s.connection=Obs(Connection.ONLINE,1,0,'test')
        setattr(s,field,Obs(getattr(s,field).value,confidence,ts,'test'))
        h=PerceptionValidator().check(s,0)
        assert not h.ok['ui' if field=='ui_ok' else 'connection']
