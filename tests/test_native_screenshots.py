import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from PIL import Image
import pytest

from autobot.core.commands import InputCancelled,InputFocusLost
from autobot.visual.native_screenshots import NativeScreenshots,CaptureOptions
from autobot.visual.desktop import WindowDesktop
from .test_visual import window


def png(path,size=(800,600),color=(90,100,110)):
    Image.new('RGB',size,color).save(path)


def source(tmp_path,trigger,**kwargs):
    return NativeScreenshots(tmp_path,trigger,min_interval_s=0,timeout_s=kwargs.pop('timeout_s',.5),
                             disk_usage=lambda p:SimpleNamespace(free=2**31),**kwargs)


def test_new_native_png_is_fresh_and_old_file_is_never_reused(tmp_path):
    png(tmp_path/'old.png',color='black')
    calls=[]
    def trigger(w,valid):calls.append(w['handle']);png(tmp_path/'new.png')
    s=source(tmp_path,trigger);began=time.monotonic()
    image,ts=s.grab(window(),lambda:True)
    assert image.shape==(600,800,3) and image[0,0].tolist()==[90,100,110]
    assert began<=ts<=time.monotonic() and calls==[42]
    assert s.status()['native_capture_requests']==1 and s.last_file=='new.png'
    s.trigger=lambda *a:None
    with pytest.raises(ValueError,match='nenhum PNG novo'):s.grab(window(),lambda:True)


def test_incomplete_png_is_retried_until_writer_finishes(tmp_path):
    writers=[]
    def trigger(*args):
        p=tmp_path/'new.png';p.write_bytes(b'\x89PNG\r\n\x1a\n')
        def write():time.sleep(.07);png(p)
        t=threading.Thread(target=write);writers.append(t);t.start()
    s=source(tmp_path,trigger,timeout_s=1)
    try:
        image,_=s.grab(window(),lambda:True);assert image.shape==(600,800,3)
    finally:
        for t in writers:t.join(1)


def test_cancel_during_file_wait_sends_no_second_request(tmp_path):
    cancel=threading.Event()
    def trigger(*a):cancel.set()
    s=source(tmp_path,trigger)
    with pytest.raises(InputCancelled):s.grab(window(),lambda:not cancel.is_set())
    assert s.requests==1 and s.frames==0


def test_wrong_size_is_rejected_without_guessing_coordinates(tmp_path):
    s=source(tmp_path,lambda *a:png(tmp_path/'small.png',size=(640,480)))
    with pytest.raises(ValueError,match='Only Capture Game Window'):s.grab(window(),lambda:True)
    assert s.frames==0


def test_low_disk_and_session_budget_block_insert_before_trigger(tmp_path):
    trigger=Mock();s=source(tmp_path,trigger)
    s.disk_usage=lambda p:SimpleNamespace(free=10)
    with pytest.raises(ValueError,match='livres'):s.grab(window(),lambda:True)
    trigger.assert_not_called()
    s.disk_usage=lambda p:SimpleNamespace(free=2**31);s.new_bytes=s.MAX_SESSION_BYTES
    with pytest.raises(ValueError,match='limite'):s.grab(window(),lambda:True)
    trigger.assert_not_called()


def test_native_mode_only_sends_insert_and_preserves_existing_files(tmp_path):
    old=tmp_path/'old.png';png(old,color='red');old_bytes=old.read_bytes()
    kb=Mock();mouse=Mock()
    def pressed(key):
        assert key=='Key.insert';png(tmp_path/'fresh.png')
    kb.press.side_effect=pressed
    d=WindowDesktop('^Tibia',info_fn=window,native_folder=tmp_path,
        input_factory=lambda:(kb,mouse),capture_factory=Mock(side_effect=AssertionError('não usa MSS')))
    frame=d.capture()
    assert frame.image.shape==(600,800,3) and d.last_capture['selected']=='tibia_screenshots'
    assert d.last_capture['native_capture_requests']==1
    kb.press.assert_called_once_with('Key.insert');kb.release.assert_called_once_with('Key.insert')
    mouse.click.assert_not_called();assert old.read_bytes()==old_bytes


def test_focus_loss_releases_insert_and_discards_frame(tmp_path):
    state=[window()];kb=Mock()
    def press(*a):state[0]={**state[0],'title':'Outro aplicativo'}
    kb.press.side_effect=press
    d=WindowDesktop('^Tibia',info_fn=lambda:state[0],native_folder=tmp_path,input_factory=lambda:(kb,Mock()))
    with pytest.raises((InputCancelled,InputFocusLost,ValueError)):d.capture()
    kb.release.assert_called_once_with('Key.insert')
    assert d.native_source.frames==0


def test_capture_options_reject_remote_or_missing_folder(tmp_path):
    assert CaptureOptions(source='tibia_screenshots',directory=str(tmp_path)).checked_folder()==tmp_path.resolve()
    for folder in ('','relative/path','\\\\server\\share',str(tmp_path/'missing')):
        with pytest.raises(ValueError):CaptureOptions(source='tibia_screenshots',directory=folder).checked_folder()


def test_native_source_options_authentication_validation_and_persistence(tmp_path):
    from autobot.app import BotApp
    from autobot.sim.harness import DEFAULT_PROFILE
    from autobot.ui.server import PanelServer
    from .test_panel import call
    app=BotApp(DEFAULT_PROFILE,log_dir=tmp_path/'logs')
    srv=PanelServer(app,port=0)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url=f'http://127.0.0.1:{srv.httpd.server_address[1]}'
    options={'source':'tibia_screenshots','directory':str(tmp_path)}
    try:
        assert call(url+'/api/visual/options')[0]==403
        assert call(url+'/api/visual/options',options)[0]==403
        assert call(url+'/api/visual/options',options,token=srv.token)[0]==200
        assert call(url+'/api/visual/options',token=srv.token)[1]['data']==options
        bad={**options,'directory':str(tmp_path/'missing')}
        assert call(url+'/api/visual/options',bad,token=srv.token)[0]==400
        assert srv.capture_options.directory==str(tmp_path)
        other=PanelServer(app,port=0)
        try:assert other.capture_options.model_dump()==options
        finally:other.visual.close();other.httpd.server_close()
    finally:srv.shutdown();srv.httpd.server_close();app.shutdown()


def test_native_source_ignores_jpg_files_and_does_not_trigger_without_focus(tmp_path):
    trigger=Mock()
    s=source(tmp_path,trigger)
    with pytest.raises(InputCancelled):s.grab(window(),lambda:False)
    trigger.assert_not_called()
    s.trigger=lambda *a:Image.new('RGB',(800,600)).save(tmp_path/'new.jpg')
    with pytest.raises(ValueError,match='nenhum PNG novo'):s.grab(window(),lambda:True)
    assert s.frames==0


def test_overwritten_filename_is_accepted_only_after_metadata_changes(tmp_path):
    import os
    p=tmp_path/'same.png';png(p,color='red');previous=p.stat().st_mtime_ns
    def trigger(*a):
        png(p,color='green')
        os.utime(p,ns=(previous+10_000_000,previous+10_000_000))
    s=source(tmp_path,trigger)
    image,_=s.grab(window(),lambda:True)
    assert image[0,0].tolist()==[0,128,0] and s.last_file=='same.png'


def test_cancel_during_rate_limit_prevents_insert(tmp_path):
    trigger=Mock();s=source(tmp_path,trigger);s.min_interval_s=5;s.last_request=time.monotonic()
    count=[0]
    def valid():count[0]+=1;return count[0]<3
    with pytest.raises(InputCancelled):s.grab(window(),valid)
    trigger.assert_not_called()


def test_backlog_or_concurrent_screenshots_are_not_mistaken_for_current_frame(tmp_path):
    def trigger(*a):
        png(tmp_path/'current.png')
        png(tmp_path/'backlog.png',color='red')
    s=source(tmp_path,trigger)
    with pytest.raises(ValueError,match='Mais de um PNG'):s.grab(window(),lambda:True)
    assert s.frames==0 and s.recent_files==['backlog.png','current.png']
