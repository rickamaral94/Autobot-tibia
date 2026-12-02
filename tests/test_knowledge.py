import json
from pathlib import Path
import pytest
from autobot.economy import recipe_plan,MarketClient

def test_snapshot_has_exact_ids_recipes_and_valid_connections(knowledge):
    counts=knowledge.manifest['counts'];assert counts['items']==len(knowledge.by_id)>10000;assert counts['zones']==len(knowledge.zone_ids)>1000
    assert len(knowledge.mobs)>5000 and counts['recipes']>9000
    assert knowledge.by_id['T4_MAIN_SWORD']['recipes'][0]['materials'][0]=={'id':'T4_METALBAR','count':16.0}
    assert knowledge.by_id['T4_MAIN_SWORD@1']['recipes'][0]['materials'][0]['id']=='T4_METALBAR_LEVEL1@1'
    assert all(e['to'] in knowledge.zone_ids for z in knowledge.zones for e in z['exits'])

def test_static_route_never_uses_dynamic_or_disallowed_zones(knowledge):
    start=knowledge.resolve_zone('Swamp Cross');assert start
    area=knowledge.recommend_area(start['id'],['wood','fiber'],3);assert area
    route=knowledge.route(start['id'],area['id']);assert len(route)>1
    assert all(not z['dynamic'] and z['zone_color'] in ('blue','yellow') for z in route)
    assert knowledge.nearest_city(area['id'])
    with pytest.raises(ValueError):knowledge.route('not a place',area['id'])

def test_search_names_are_localized_and_pagination_is_stable(knowledge):
    a=knowledge.search('items','',5,0);b=knowledge.search('items','',5,5)
    assert a['total']>10000 and len(a['rows'])==5 and {x['id'] for x in a['rows']}.isdisjoint(x['id'] for x in b['rows'])
    assert knowledge.search('items','T4_MAIN_SWORD')['total']>0
    assert knowledge.search('guides','pesca')['total']>=1

def test_recipe_estimate_preserves_gross_requirements_and_unknown_fee(knowledge):
    r=recipe_plan(knowledge,'T4_MAIN_SWORD',2,.3)
    assert r['execution'] is False and r['station_fee_input'] is None
    first=r['materials'][0];assert first['gross']==32 and first['expected_net']==pytest.approx(22.4)
    with pytest.raises(ValueError):recipe_plan(knowledge,'UNKNOWN')
    with pytest.raises(ValueError):recipe_plan(knowledge,'T4_MAIN_SWORD',return_rate=1)
    with pytest.raises(ValueError):recipe_plan(knowledge,'T4_MAIN_SWORD',quantity=True)

@pytest.mark.parametrize('ids,server',[(['T4_BAG'],'attacker.example'),(['../../x'],'americas'),([], 'americas')])
def test_market_rejects_external_hosts_and_unsafe_item_ids(ids,server):
    with pytest.raises(ValueError):MarketClient().prices(ids,server)

def test_ability_and_combat_metadata_are_factual_not_live_cooldowns(knowledge):
    assert len(knowledge.abilities)>9000
    assert knowledge.search('abilities','PASSIVE_AA_STACK')['total']>=1
    assert knowledge.by_id['T4_MAIN_SWORD']['stats']['attackrange']
    assert knowledge.manifest['revision']=='d277a5cf8a76535f1dccadbf35b36350ae2665aa'

def test_corrupt_packaged_snapshot_is_rejected(tmp_path,knowledge):
    import shutil
    from autobot.knowledge import Knowledge
    for file in knowledge.root.iterdir():shutil.copy2(file,tmp_path/file.name)
    p=tmp_path/'items.json.gz';p.write_bytes(p.read_bytes()+b'broken')
    with pytest.raises(ValueError,match='integridade'):Knowledge(tmp_path)
