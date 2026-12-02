import threading,time
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
import pytest
from PIL import Image,ImageDraw
from autobot.anchors import ability_controls
from autobot.autonomy import Director,SaleJournal
from autobot.tasks import TaskRuntime,RecoverableTask
from autobot.session_ops import SessionOps
from autobot.paging import BagPages,PageOverlapError
from autobot.navigation import ZoneTracker,zone_from_text
from autobot.ocr import Text
from autobot.settings import Settings
from autobot.visual.desktop import Frame,WindowDesktop
from autobot.errors import InputCancelled


def controls():
    im=Image.new('RGB',(960,540),(35,55,40));d=ImageDraw.Draw(im)
    for x in range(270,703,48):d.ellipse((x-18,492,x+18,528),fill=(40,40,40),outline=(215,215,215),width=3)
    return np.asarray(im)


def test_mount_uses_observed_ring_then_dynamic_tooltip_and_one_input(knowledge):
    image=controls();position=[0,0];mounted=[False];clicks=[];events=[];window={'w':960,'h':540,'title':'Albion Online'}
    class Desktop:
        def hover(self,f,x,y,cancel):position[:]=[x,y]
        def click(self,f,x,y,button,cancel):
            assert abs(x-270)<18 and abs(y-510)<18
            clicks.append((x,y));mounted[0]=not mounted[0]
    class Source:
        def get(self,**kw):return Frame(image,window,time.monotonic()),1
    class Reader:
        backend='test_text_sensor'
        def read(self,im):
            # O texto aparece longe do recorte fixo usado na 1.1.0. Só o hover no botão o revela.
            on=abs(position[0]-270)<18 and abs(position[1]-510)<18
            return Text(('Desmontar' if mounted[0] else 'Montar') if on else '',[],self.backend)
    agent=SimpleNamespace(knowledge=knowledge,tasks=TaskRuntime(),critical={'load_percent':243},input_lock=threading.Lock(),business_deadline=time.monotonic()+120,
        settings=Settings(),actions=0,_state=lambda *a:None,_keep_frame=lambda f:None,event=lambda *a,**kw:events.append(a))
    client=SimpleNamespace(_generate=Mock(side_effect=AssertionError('mount control must not require a model action')))
    ops=SessionOps(agent,client,Desktop(),Source(),threading.Event(),Reader());ops.pause=lambda s:None
    director=Director(Settings(),knowledge)
    assert ops.ensure_mount(True,director)
    assert mounted[0] and len(clicks)==1 and director.mount_pending is None
    assert ops.ensure_mount(True,director) and len(clicks)==1
    assert ops.ensure_mount(False,director) and not mounted[0] and len(clicks)==2
    assert any(e[0]=='mount_state_confirmed' for e in events)
    client._generate.assert_not_called()
    ops.cancel.set()
    with pytest.raises(InputCancelled):ops.ensure_mount(True,director)
    assert len(clicks)==2


def test_anchor_candidates_require_a_row_and_do_not_authorize_actions():
    c=ability_controls(controls());assert c
    assert any(abs((x.region.x+x.region.w/2)*.96-270)<18 for x in c)
    assert ability_controls(np.zeros((540,960,3),np.uint8))==[]


def test_paging_overlaps_preserve_duplicate_material_stacks_at_distinct_slots():
    p=BagPages();a=(('T3_WOOD',20),None);b=(('T3_WOOD',30),None);c=(('T3_ORE',10),None)
    assert p.append([a,b,c])==0
    assert p.append([b,c,a])==1
    assert p.rows==[a,b,c,a] # repeated family at another slot is real inventory, not collapsed by family
    with pytest.raises(PageOverlapError):p.append([(None,('T4_WOOD',10))])
    p=BagPages();p.append([a,a,a])
    with pytest.raises(PageOverlapError):p.append([a,a,a])


def test_sale_prepared_restart_is_recoverable_but_sent_and_legacy_are_never_retried(tmp_path):
    quote=dict(item_id='T3_WOOD',quantity=2,source_count=3,unit_price=100,net_silver=180,silver_before=1000)
    j=SaleJournal(tmp_path/'sale.json');j.begin(quote)
    assert SaleJournal(j.path).pending is None
    j=SaleJournal(j.path);j.begin(quote);j.mark_sent()
    loaded=SaleJournal(j.path);assert loaded.pending['phase']=='sent_pending'
    assert not loaded.cancel_prepared()
    with pytest.raises(ValueError):loaded.mark_sent()
    with pytest.raises(ValueError):loaded.begin(quote)


def test_region_changes_need_native_text_or_consistent_second_observation(knowledge):
    tracker=ZoneTracker(knowledge)
    assert tracker.observe('Yew Wood')=='Yew Wood'
    assert tracker.observe('Lymhurst')=='Yew Wood'
    assert tracker.observe('Yew Wood')=='Yew Wood'
    assert tracker.observe('Lymhurst')=='Yew Wood'
    assert tracker.observe('Lymhurst')=='Lymhurst'
    assert tracker.observe('Yew Wood',native=True)=='Yew Wood'
    assert zone_from_text('Yew Wood 23:08',knowledge)=='Yew Wood'
    assert zone_from_text('Yew Wood\nLymhurst',knowledge) is None


def test_retry_budget_does_not_clear_a_pending_input():
    t=TaskRuntime();t.sent('mount','pending',desired=True)
    assert t.retry('mount','unknown') and t.retry('mount','unknown')
    assert not t.retry('mount','unknown')
    assert t.dump()['stage']=='blocked' and t.dump()['sent']==1
    t.confirmed('mount','read back',mounted=True)
    assert t.dump()['last_confirmed']['evidence']['mounted'] is True


def test_scroll_is_cancelable_and_checked_before_input():
    from .test_policy import frame
    f=frame();mouse=Mock();kb=Mock()
    d=WindowDesktop(info_fn=lambda:f.window,input_factory=lambda:(kb,mouse),point_checker=lambda *a:True)
    d.scroll(f,400,300,-1,threading.Event());mouse.scroll.assert_called_once_with(0,-1)
    cancel=threading.Event();cancel.set()
    with pytest.raises(InputCancelled):d.scroll(f,400,300,-1,cancel)
    assert mouse.scroll.call_count==1
