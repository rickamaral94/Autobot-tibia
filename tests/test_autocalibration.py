"""Regressões de resolução, barras incompletas, captura preta e origem da imagem."""
import base64
import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from autobot.config.client_presets import official_calibration
from autobot.core.types import ManualClock
from autobot.perception.autocalibration import AutoScreenPerception, detect, read_fraction
from autobot.perception.calibration import Region, read_bar
from autobot.perception.screen import ScreenPerception
from .test_panel import panel, call


def frame(width=1000, height=700, hp=.6, mana=.8, vertical=False):
    im = Image.new('RGB',(width,height),(90,90,90))
    draw = ImageDraw.Draw(im)
    bw = width//3 if not vertical else 180
    bars = [(24,32,(0,190,0),hp),(24 if vertical else 24+bw+10,52 if vertical else 32,(0,70,190),mana)]
    for x,y,color,pct in bars:
        draw.rectangle((x-2,y-2,x+bw+1,y+11),fill=(130,130,130),outline=(30,30,30))
        draw.rectangle((x,y,x+bw-1,y+9),fill=(24,24,24))
        draw.rectangle((x,y,x+int(bw*pct)-1,y+9),fill=color)
    return np.asarray(im)


@pytest.mark.parametrize('width,height,vertical',[(1000,700,False),(1920,1080,False),(800,600,True)])
def test_detect_partial_bars_uses_full_frame_width(width,height,vertical):
    im=frame(width,height,vertical=vertical)
    d=detect(im)
    assert d.calibration.resolution == [width,height]
    assert abs(d.percentages['hp']-60)<1
    assert abs(d.percentages['mana']-80)<1
    assert read_bar(im,d.calibration.hp_bar)[1]>.95
    assert d.calibration.death_dialog is None
    assert d.calibration.capture_region is None


def test_missing_ambiguous_or_black_image_is_rejected():
    for im in [np.zeros((700,1000,3),dtype=np.uint8),np.full((700,1000,3),90,dtype=np.uint8)]:
        with pytest.raises(ValueError):detect(im)
    im=frame().copy()
    im[300:360]=frame()[20:80]
    with pytest.raises(ValueError,match='mais de um'):detect(im)


def test_runtime_calibrates_only_with_focus_and_retries_without_inputs():
    clock=ManualClock(0)
    allowed=[False]
    c=official_calibration()
    c.resolution=[1536,793]
    c.death_dialog={'file':'incorrect-chat.png'}
    reader=AutoScreenPerception(c,lambda:frame(1920,1080),clock,200,100,focus_check=lambda:allowed[0])
    s=reader.read()
    assert s.ui_ok.value is None and c.resolution==[1536,793]
    allowed[0]=True
    clock.t=3
    s=reader.read()
    assert c.resolution==[1920,1080] and c.death_dialog is None
    assert s.ui_ok.value is True and s.hp.value==120 and s.mana.value==80
    clock.t=6
    s=reader.read_image(frame(1000,700))
    assert c.resolution==[1000,700] and s.ui_ok.value is True


def test_manual_calibration_does_not_auto_adapt_or_treat_black_as_online():
    c=official_calibration();c.auto_detect=False
    reader=AutoScreenPerception(c,lambda:frame(),ManualClock(0),focus_check=lambda:True)
    assert reader.read().ui_ok.value is False and c.resolution==[0,0]
    assert ScreenPerception(c,lambda:np.zeros((700,1000,3),np.uint8),ManualClock(0)).read().connection.value is None


def test_fraction_ocr_requires_complete_unambiguous_current_maximum():
    im=Image.new('RGB',(500,80),(25,25,25));draw=ImageDraw.Draw(im)
    draw.text((130,25),'155/155',fill='white',font=ImageFont.load_default(size=12))
    assert read_fraction(np.asarray(im),Region(x=10,y=25,w=450,h=2)) == (155,155)
    assert read_fraction(frame(),Region(x=24,y=32,w=333,h=2)) is None


def test_auto_api_requires_token_and_import_stays_reference(panel,tmp_path):
    app,srv,url=panel
    app.calibration_path=str(tmp_path/'calibration.yaml')
    buf=io.BytesIO();Image.fromarray(frame()).save(buf,'PNG')
    assert call(url+'/api/calibration/auto',{})[0]==403
    assert call(url+'/api/calibration/upload',{'png_base64':base64.b64encode(buf.getvalue()).decode()},token=srv.token)[0]==200
    code,result=call(url+'/api/calibration/auto',{},token=srv.token)
    assert code==200,result
    assert result['reference_only'] and result['source']=='imported'
    assert (tmp_path/result['data']['ui_anchor']['file']).is_file()
    assert not (tmp_path/'calibration.yaml').exists()
    assert app.ctrl.arbiter.sent_count==0


def test_factory_window_title_accepts_character_and_rejects_browser_title():
    import re
    from autobot.config.client_presets import OFFICIAL_WINDOW_TITLE
    assert re.search(OFFICIAL_WINDOW_TITLE,'Tibia - Kher Cyrus')
    assert re.search(OFFICIAL_WINDOW_TITLE,'Tibia')
    assert not re.search(OFFICIAL_WINDOW_TITLE,'Tibia - Kher Cyrus - Google Chrome')


def test_focus_change_during_capture_cannot_calibrate():
    focused=[True]
    def capture():
        focused[0]=False
        return frame()
    c=official_calibration()
    reader=AutoScreenPerception(c,capture,ManualClock(0),focus_check=lambda:focused[0])
    assert reader.read().ui_ok.value is None and c.resolution==[0,0]


def test_numeric_maxima_need_two_matching_live_readings(monkeypatch):
    import autobot.perception.autocalibration as auto
    original=auto.detect
    def detected(im,previous=None):
        result=original(im,previous)
        result.maxima={'hp_max':200,'mana_max':100}
        return result
    monkeypatch.setattr(auto,'detect',detected)
    clock=ManualClock(0)
    reader=AutoScreenPerception(official_calibration(),lambda:frame(),clock,focus_check=lambda:True)
    assert not reader.read().hp.known
    clock.t=3
    assert reader.read().hp.value==120
    assert reader.hp_max==200 and reader.mana_max==100


def test_auto_api_rejects_known_wrong_window(panel):
    _,srv,url=panel
    buf=io.BytesIO();Image.fromarray(frame()).save(buf,'PNG')
    with srv.capture.lock:
        srv.capture.image=buf.getvalue()
        srv.capture._metadata={'source':'live','focus_matches':False,'window_title':'Browser'}
    code,result=call(url+'/api/calibration/auto',{},token=srv.token)
    assert code==400 and 'foco' in result['erro']
