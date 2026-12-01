import gzip
import hashlib
import io
import json
import time

from PIL import Image
import pytest

from autobot.config.models import ItemInfo
from autobot.core.types import NpcWindow, Obs
from autobot.knowledge import catalogue
from autobot.knowledge.advisor import preview_loadout, reference_gear
from autobot.knowledge.catalogue import Catalogue, DATA
from autobot.knowledge.economy import Quote, QuoteBook
from .conftest import make_harness
from .test_autonomy import update


def test_snapshot_integrity_coverage_and_revision():
    c=catalogue();s=c.summary()
    assert s['counts']['equipment']==1658 and s['counts']['creatures']==1784
    assert s['counts']['item_index']==6526 and s['counts']['floors']==16
    assert c.get('creatures','Dragon')['loot_sample_kills']>1000
    assert 'oldid=' in c.get('equipment','Sword')['wiki_revision_url']
    proficiency=c.search('proficiency',limit=1)['results'][0]
    assert 'proficiency.json' in proficiency['data_source']['url']
    assert 'wiki_url' not in proficiency
    for filename,digest in c.manifest['map_files'].items():
        assert hashlib.sha256((DATA/filename).read_bytes()).hexdigest()==digest


def test_search_is_bounded_separates_name_only_and_returns_detached_data():
    c=catalogue();first=c.search('items',limit=2);second=c.search('items',limit=2,offset=2)
    assert not {r['name'] for r in first['results']} & {r['name'] for r in second['results']}
    assert c.get('items','200 Theons')['coverage']=='name_only'
    row=c.get('equipment','Sword');row['attack']=999
    assert c.get('equipment','Sword')['attack']!=999
    for kwargs in [dict(limit=101),dict(offset=-1),dict(text='x'*121),dict(kind='bad')]:
        with pytest.raises(ValueError):c.search(**kwargs)


def test_corrupted_catalogue_is_rejected(tmp_path):
    (tmp_path/'manifest.json').write_bytes((DATA/'manifest.json').read_bytes())
    (tmp_path/'catalogue.json.gz').write_bytes(b'corrupted')
    with pytest.raises(ValueError,match='corrompida'):Catalogue(tmp_path)


def test_potion_facts_preserve_unknown_instead_of_guessing():
    p=catalogue().get('potions','Health Potion')
    assert p['restores']['hp']==[125,175] and p['npcPrice']=='50'
    assert 'levelRequired' not in p and p['advisory_only']
    assert 'sha256' in p['source']


def test_maps_bound_input_floor_and_nearby_markers():
    c=catalogue()
    for z in range(16):
        with Image.open(io.BytesIO(c.map_png(32369,32241,z,size=64,scale=1))) as img:
            assert img.size==(64,64)
    marker=c.data['markers'][0]
    out=c.nearby(marker['x'],marker['y'],marker['z'],radius=1)
    assert out['results'][0]['distance']==0
    for args in [(32369,32241,16),(1,1,7),(32369,32241,7,600)]:
        with pytest.raises(ValueError):c.map_png(*args)


def test_reference_set_analysis_does_not_promote_or_modify_server_catalogue():
    h=make_harness(start=False);update(h,0)
    h.ctrl.ctx.snap.supplies=Obs({'Sword':1,'Royal Helmet':1},1,0,'test')
    h.ctrl.ctx.snap.equipment=Obs({},1,0,'test')
    old=h.bundle.server.model_dump();sent=h.ctrl.arbiter.sent_count
    report=preview_loadout(h.ctrl.ctx)
    assert report['advisory_only'] and len(report['reference_items'])==2
    assert report['recommended']['helmet']=='Royal Helmet'
    assert h.bundle.server.model_dump()==old and h.ctrl.arbiter.sent_count==sent
    assert 'Sword' not in h.bundle.server.items


def test_unsupported_gear_and_explicit_server_attributes_are_preserved():
    c=catalogue();assert reference_gear(c.get('equipment','Bow')) is None
    h=make_harness(start=False);update(h,0)
    h.ctrl.ctx.snap.supplies=Obs({'Sword':1},1,0,'test')
    h.bundle.server.items['Sword']=ItemInfo(verified=False)
    assert not preview_loadout(h.ctrl.ctx)['reference_items']


def test_quote_isolation_expiration_latest_and_persistence(tmp_path):
    path=tmp_path/'economy.sqlite3';now=time.time()
    a=QuoteBook(path,('real','official','A'));b=QuoteBook(path,('real','official','B'))
    try:
        q=dict(item='Health Potion',venue='market',side='buy',price=100,place='market',observed_at=now-4000)
        a.record_many([q]);assert a.query('health potion')['quotes'][0]['stale']
        assert not b.query('Health Potion')['quotes']
        a.record_many([dict(q,price=50,observed_at=now)])
        a.record_many([dict(q,price=999,observed_at=now-1)])
        assert a.query('Health Potion')['quotes'][0]['price']==50
        assert not a.query('Health Potion')['quotes'][0]['stale']
    finally:a.close();b.close()
    a=QuoteBook(path,('real','official','A'))
    try:assert a.query('Health Potion')['quotes'][0]['price']==50
    finally:a.close()


@pytest.mark.parametrize('field,value',[('price',True),('price',-1),('observed_at',float('nan')),('observed_at',time.time()+3600),('item',' '),('side','ask')])
def test_invalid_quotes_do_not_enter_database(field,value):
    q=dict(item='Sword',venue='npc',side='sell',price=50,place='NPC')
    with pytest.raises(ValueError):Quote.model_validate(dict(q,**{field:value}))


def test_npc_observation_requires_fresh_window_and_does_not_repeat_every_frame():
    h=make_harness(start=False);update(h,0);ctx=h.ctrl.ctx;b=QuoteBook()
    window=NpcWindow('trade','Shop',(('Sword',100,50),))
    try:
        ctx.snap.npc_window=Obs(window,1,0,'test');b.observe(ctx)
        assert len(b.query('Sword')['quotes'])==2
        calls=[];original=b.record_many;b.record_many=lambda rows:calls.append(rows) or original(rows)
        for _ in range(100):b.observe(ctx)
        assert calls==[]
        h.clock.advance(10);ctx.snap.npc_window=Obs(NpcWindow('trade','Shop',(('Sword',1,1),)),1,0,'test')
        b.observe(ctx);assert not calls
    finally:b.close()


def test_real_quotes_require_identified_world():
    b=QuoteBook(scope=('real','official','(não informado)'))
    try:
        with pytest.raises(ValueError,match='mundo'):
            b.record_many([dict(item='Sword',venue='market',side='buy',price=50,place='Market')])
    finally:b.close()


def test_invalid_observed_price_does_not_interrupt_controller():
    h=make_harness(start=False);update(h,0);ctx=h.ctrl.ctx;b=QuoteBook()
    try:
        ctx.snap.npc_window=Obs(NpcWindow('trade','Shop',(('Sword',-10,True),)),1,0,'test')
        b.observe(ctx)
        assert not b.query('Sword')['quotes']
        assert h.ctrl.arbiter.sent_count==0
    finally:b.close()


def test_busy_quote_storage_does_not_stop_game_loop():
    import sqlite3
    h=make_harness(start=False);update(h,0);ctx=h.ctrl.ctx;b=QuoteBook()
    try:
        ctx.snap.npc_window=Obs(NpcWindow('trade','Shop',(('Sword',100,50),)),1,0,'test')
        def busy(rows):raise sqlite3.OperationalError('database is locked')
        b.record_many=busy
        b.observe(ctx)
        assert h.ctrl.arbiter.enabled and not b.query('Sword')['quotes']
    finally:b.close()
