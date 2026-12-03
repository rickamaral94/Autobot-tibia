from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from pydantic import ValidationError
from autobot.autonomy import Director,Inventory,OwnedItem
from autobot.market_ops import MarketRunner,MarketView,SaleFields
from autobot.models import Rect
from autobot.tasks import TaskRuntime
from autobot.settings import Settings
from .test_policy import frame


def fields():
    return SaleFields(dialog=Rect(x=100,y=100,w=800,h=700),name=Rect(x=200,y=150,w=200,h=40),owned_count=Rect(x=700,y=200,w=50,h=30),
        quantity=Rect(x=500,y=300,w=50,h=30),unit_price=Rect(x=500,y=400,w=50,h=30),net_silver=Rect(x=500,y=500,w=50,h=30),
        wallet=Rect(x=800,y=50,w=150,h=30),sell_button=Rect(x=500,y=600,w=150,h=40))


def setup_sale(tmp_path,k,changed=False,wrong_item=False,unconfirmed=False):
    box=Rect(x=100,y=300,w=100,h=50);o=OwnedItem('T3_WOOD','T3_WOOD',k.by_id['T3_WOOD']['name'],box,count=25,confirmed=True)
    director=Director(Settings(),k);director.inventory=Inventory([o],complete=True,silver=1000);director.goal.purpose='sell';director.goal.phase='market';director.goal.destination='Lymhurst'
    from autobot.autonomy import ItemResolver
    f=fields();texts={'name':k.by_id['T3_MAIN_SWORD']['name'] if wrong_item else o.name,'owned_count':'25','quantity':'20','unit_price':'100','net_silver':'1800','wallet':'1000','sell_button':'Vender'}
    by_x_y={(getattr(f,key).x,getattr(f,key).y):key for key in texts}
    state={'sold':False,'price_reads':0};events=[]
    agent=SimpleNamespace(tasks=TaskRuntime(),business_confirmed=0,event=lambda *a,**kw:events.append((a,kw)))
    def read_box(_,box):
        key=by_x_y[(box.x,box.y)]
        if key=='unit_price':
            state['price_reads']+=1
            if changed and state['price_reads']>=2:return '101'
        if state['sold']:
            if key=='owned_count':return '5'
            if key=='wallet':return '1000' if unconfirmed else '2800'
        return texts[key]
    def send(*a,**kw):
        if kw.get('before_input'):kw['before_input']()
        state.update(sold=True)
    click=Mock(side_effect=send)
    ops=SimpleNamespace(agent=agent,cancel=None,client=SimpleNamespace(_generate=lambda *a:f),frame=lambda:(frame(),0),read_box=read_box,
        resolver=ItemResolver(k),click=click,pause=lambda s:None,state=lambda *a:None)
    runner=MarketRunner(ops,director,tmp_path/'sale.json');runner.current=o;runner._view=lambda:MarketView(screen='sell_dialog',confidence=.99)
    return runner,ops,director,events


def test_confirmed_raw_resource_sale_uses_displayed_quote_and_exact_readback(tmp_path,knowledge):
    r,ops,d,events=setup_sale(tmp_path,knowledge)
    assert r.step('Lymhurst')
    ops.click.assert_called_once();assert r.journal.pending is None and d.goal.phase=='reaudit'
    assert ops.agent.business_confirmed==1 and len(d.sold)==1
    assert any(e[0][0]=='sale_confirmed' for e in events)


def test_changed_quote_cannot_send_a_sale_or_create_a_pending_transaction(tmp_path,knowledge):
    r,ops,_,_=setup_sale(tmp_path,knowledge,changed=True)
    with pytest.raises(ValueError,match='cotação mudou'):r.step('Lymhurst')
    ops.click.assert_not_called();assert r.journal.pending is None


def test_item_identity_mismatch_cannot_sell_equipment(tmp_path,knowledge):
    r,ops,_,_=setup_sale(tmp_path,knowledge,wrong_item=True)
    with pytest.raises(ValueError,match='identidade'):r.step('Lymhurst')
    ops.click.assert_not_called()


def test_unconfirmed_sale_is_not_sent_again_even_after_new_step(tmp_path,knowledge):
    r,ops,_,_=setup_sale(tmp_path,knowledge,unconfirmed=True)
    with pytest.raises(ValueError,match='Venda enviada'):r.step('Lymhurst')
    assert r.journal.pending and ops.click.call_count==1
    with pytest.raises(ValueError,match='não teve retorno'):r.step('Lymhurst')
    assert ops.click.call_count==1


def test_sale_requires_destination_city_and_authorized_raw_family(tmp_path,knowledge):
    r,ops,d,_=setup_sale(tmp_path,knowledge)
    with pytest.raises(ValueError,match='cidade'):r.step('Yew Wood')
    ops.click.assert_not_called()
    d.inventory.items[0].confirmed=False
    with pytest.raises(ValueError,match='autorização'):r.step('Lymhurst')
    ops.click.assert_not_called()


def test_duplicate_or_outside_dialog_fields_cannot_become_quote_evidence():
    f=fields().model_dump();f['unit_price']=f['quantity']
    with pytest.raises(ValidationError,match='sobrepostos'):SaleFields.model_validate(f)
    f=fields().model_dump();f['name']={'x':5,'y':5,'w':50,'h':50}
    with pytest.raises(ValidationError,match='fora da prévia'):SaleFields.model_validate(f)


def test_market_preview_selection_is_bounded_when_ui_never_advances(tmp_path,knowledge):
    r,ops,_,_=setup_sale(tmp_path,knowledge)
    r._view=lambda:MarketView(screen='market_tabs',confidence=.99)
    r._button=Mock(return_value=True)
    for _ in range(3):assert r.step('Lymhurst')
    with pytest.raises(ValueError,match='não avançou'):r.step('Lymhurst')
    assert r._button.call_count==3 and not r.journal.pending


def test_failure_before_input_clears_only_prepared_sale_for_safe_recovery(tmp_path,knowledge):
    r,ops,_,_=setup_sale(tmp_path,knowledge)
    ops.click.side_effect=ValueError('button changed before input')
    with pytest.raises(ValueError,match='button changed'):r.step('Lymhurst')
    assert r.journal.pending is None


def test_backend_error_after_submission_marker_remains_uncertain_across_restart(tmp_path,knowledge):
    from autobot.autonomy import SaleJournal
    r,ops,_,_=setup_sale(tmp_path,knowledge)
    def fail(*args,**kw):kw['before_input']();raise OSError('input backend interrupted')
    ops.click.side_effect=fail
    with pytest.raises(OSError):r.step('Lymhurst')
    assert SaleJournal(r.journal.path).pending['phase']=='sent_pending'
    with pytest.raises(ValueError,match='não teve retorno'):r.step('Lymhurst')
    assert ops.click.call_count==1


def test_sale_dialog_closed_after_partial_initial_bag_uses_exact_variant_readback(tmp_path,knowledge):
    r,ops,d,_=setup_sale(tmp_path,knowledge)
    d.inventory.complete=False # loaded start skips the full bag until the market
    before=ops.read_box
    def read(frame,box):
        if ops.click.called and box==fields().name:return ''
        return before(frame,box)
    ops.read_box=read
    left=OwnedItem('T3_WOOD','T3_WOOD',knowledge.by_id['T3_WOOD']['name'],fields().name,count=5,confirmed=True)
    ops.audit=lambda:Inventory([left],complete=True,silver=2800)
    assert r.step('Lymhurst')
    assert r.journal.pending is None and d.sold[0]['exact_variant']=='T3_WOOD'
    ops.click.assert_called_once()


def test_unknown_variant_after_closed_dialog_does_not_invent_a_matching_count(tmp_path,knowledge):
    r,ops,d,_=setup_sale(tmp_path,knowledge);d.inventory.complete=False
    before=ops.read_box
    ops.read_box=lambda frame,box:'' if ops.click.called and box==fields().name else before(frame,box)
    left=OwnedItem('T3_WOOD',None,knowledge.by_id['T3_WOOD']['name'],fields().name,count=5,confirmed=True)
    ops.audit=lambda:Inventory([left],complete=True,silver=2800)
    with pytest.raises(ValueError,match='Venda enviada'):r.step('Lymhurst')
    assert r.journal.pending and ops.click.call_count==1
