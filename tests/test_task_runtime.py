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


def test_full_audit_scrolls_from_top_and_merges_real_slot_addresses(knowledge):
    from autobot.session_ops import InventoryGeometry,grid_cells
    from autobot.models import Rect
    from autobot.autonomy import Inventory,OwnedItem
    im=Image.new('RGB',(1000,1000),(35,35,35));draw=ImageDraw.Draw(im)
    for p in range(100,701,200):draw.line((p,100,p,700),fill='white',width=3);draw.line((100,p,700,p),fill='white',width=3)
    f=Frame(np.asarray(im),{'w':1000,'h':1000},time.monotonic())
    g=InventoryGeometry(header=Rect(x=100,y=30,w=200,h=40),bag=Rect(x=100,y=100,w=600,h=600),columns=3,rows=3,
        head=None,armor=None,shoes=None,mainhand=None,silver=None,more_below=True,scrollbar=Rect(x=710,y=100,w=15,h=600))
    cells=grid_cells(g,f.image);page=[1];scrolls=[]
    class Desktop:
        def scroll(self,frame,x,y,ticks,cancel):scrolls.append(ticks);page[0]=0 if ticks>0 else 1
    source=SimpleNamespace(get=lambda **kw:(Frame(f.image,f.window,time.monotonic()),1))
    agent=SimpleNamespace(knowledge=knowledge,tasks=TaskRuntime(),critical={'load_percent':20},input_lock=threading.Lock(),business_deadline=time.monotonic()+60,
        settings=Settings(),actions=0,_state=lambda *a:None,_keep_frame=lambda f:None,event=lambda *a,**kw:None)
    client=SimpleNamespace(_generate=lambda *a:g)
    ops=SessionOps(agent,client,Desktop(),source,threading.Event(),SimpleNamespace())
    ops.pause=lambda s:None;ops.ui_text=lambda frame:'Inventário';ops.hover=lambda *a:source.get()[0]
    ops.scroll_state=lambda:SimpleNamespace(fraction=float(page[0]))
    data=[[('T3_WOOD',10),('T3_ORE',20),('T3_FIBER',30)],[('T3_ORE',20),('T3_FIBER',30),('T3_WOOD',40)]]
    def inspect(*args):
        items=[OwnedItem(ident,ident,knowledge.by_id[ident]['name'],cells[row*3],count=count,confirmed=True) for row,(ident,count) in enumerate(data[page[0]])]
        return Inventory(items,complete=True,silver=1000,load_percent=20)
    ops._audit_page=inspect
    bag=ops.audit()
    assert bag.complete and len(bag.items)==4 and scrolls==[12,-1]
    assert sum(o.count for o in bag.items if o.family=='T3_WOOD')==50
    assert sorted(o.bag_index for o in bag.items)==[0,3,6,9]
    last=next(o for o in bag.items if o.count==40)
    assert last.page==1 and last.bag_index==9 and ops.page_positions==[0,1]


def test_terrain_progress_ignores_actor_animation_and_confirms_translation():
    from autobot.vision import terrain_translation
    from autobot.recovery import Recovery
    from .test_policy import decision
    image=np.random.default_rng(9).integers(20,200,(600,800,3),dtype=np.uint8)
    animated=image.copy();animated[220:390,320:480]=255
    assert terrain_translation(image,animated) is None
    moved=np.roll(image,(6,12),axis=(0,1));proof=terrain_translation(image,moved)
    assert proof and proof['patches']>=2 and abs(proof['dx']-12)<4
    window={'w':800,'h':600};f=Frame(image,window,time.monotonic())
    r=Recovery(require_motion=True);r.sent(decision(),f)
    r.feed(Frame(moved,window,time.monotonic()))
    # O evento de deslocamento já capturado não se perde durante a inferência seguinte.
    assert r.observe(Frame(moved,window,time.monotonic()))['evidence']['source']=='terrain_translation'


def test_hover_rejects_inflight_capture_even_if_its_sequence_is_new(knowledge):
    from .test_policy import frame
    old=frame();old.captured_at-=.5;old.image[:]=10
    calls=[]
    class Source:
        def get(self,**kw):
            calls.append(kw)
            if len(calls)<3:return old,len(calls)
            fresh=frame();fresh.image[:]=200
            return fresh,len(calls)
    agent=SimpleNamespace(knowledge=knowledge,input_lock=threading.Lock(),business_deadline=time.monotonic()+20,settings=Settings(),actions=0,_keep_frame=lambda f:None)
    desktop=SimpleNamespace(hover=lambda *a:None)
    ops=SessionOps(agent,SimpleNamespace(),desktop,Source(),threading.Event(),SimpleNamespace())
    ops.pause=lambda s:None
    result=ops.hover(__import__('autobot.models',fromlist=['Rect']).Rect(x=300,y=300,w=40,h=40))
    assert result.image[0,0,0]==200 and len(calls)==3
    assert calls[1]['after']==1 and calls[2]['after']==2
