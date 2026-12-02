"""Paridade do controlador e contratos entre visão, módulos e entrada física."""
import io
import json
import threading
import time
import zipfile
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from autobot.config.loader import load_bundle
from autobot.core.commands import Command, Kind, Priority, InputCancelled, InputFocusLost
from autobot.core.controller import Controller
from autobot.core.types import Clock, Obs, Snapshot, Position
from autobot.perception.validator import PerceptionValidator
from autobot.sim.harness import DEFAULT_PROFILE, SimHarness
from autobot.visual.bridge import Grounding, VisualBackend, capabilities
from autobot.visual.observations import VisualObservation, SnapshotSource
from autobot.visual.service import VisualService
from .test_visual import FakeClient, FakeDesktop, finish


def observation(**changes):
    fields = dict(scene='playing',confidence=.98,hp=100,hp_max=100,mana=100,mana_max=100,
                  ui_ok=True,online=True,dead=False,pos=(100,100,7),creatures=[],
                  supplies={},inventory_complete=True,cap=200, equipment={},equipment_complete=True)
    fields.update(changes)
    fields['field_confidence'] = {k:.98 for k in fields if k != 'field_confidence'}
    return VisualObservation.model_validate(fields)


def test_observations_preserve_unknown_partial_inventory_and_capture_time():
    o=observation(inventory_complete=False,equipment_complete=False,pos=None,hp=None,hp_max=None,hp_percent=75)
    s=o.snapshot(10)
    assert not s.position.known and not s.supplies.known and not s.equipment.known
    assert s.hp_pct()==75 and s.hp_percent.ts==10 and not s.hp.known
    h=PerceptionValidator(max_age=1).check(s,12)
    assert not h.is_ok('vitals','ui')
    o.field_confidence.pop('mana')
    assert not o.snapshot(10).mana.known


def test_observation_requires_explicit_player_classification_and_bounded_confidence():
    with pytest.raises(ValidationError):observation(creatures=[{'id':'player','name':'Pessoa'}])
    data=observation().model_dump();data['field_confidence']['hp']=2
    with pytest.raises(ValidationError):VisualObservation.model_validate(data)
    s=observation(creatures=[{'id':'p','name':'Pessoa','is_player':True,'pos':(101,100,7)}]).snapshot(10)
    assert s.players()[0].is_player and not s.monsters()


def test_all_original_command_kinds_reach_original_guarded_executor_without_payload_rewrite():
    d=FakeDesktop();d._window=lambda:d.capture().window
    legacy=Mock();legacy.supports.return_value=True
    backend=VisualBackend(d,Mock(),legacy,threading.Event(),Mock())
    backend.set_cancel_event(threading.Event());backend.frame=d.capture()
    snap=observation().snapshot(time.monotonic())
    for kind in Kind:
        if kind==Kind.ATTACK:
            snap=observation(creatures=[{'id':'monstro','is_player':False,'name':'Rato'}]).snapshot(time.monotonic())
        cmd=Command(kind,Priority.TRADE,'modulo_original','decisão original',payload={'item':'gold coin','count':37,**({'ref':'monstro'} if kind==Kind.ATTACK else {})})
        backend.send(cmd,snap)
        legacy.send.assert_called_with(cmd,snap)
        assert cmd.payload=={'item':'gold coin','count':37,**({'ref':'monstro'} if kind==Kind.ATTACK else {})}
    backend.client.ground.assert_not_called()


def test_visual_grounding_cannot_change_kind_target_or_click_after_cancel():
    d=FakeDesktop();d._window=lambda:d.capture().window
    legacy=Mock();legacy.supports.return_value=False
    client=Mock()
    backend=VisualBackend(d,client,legacy,threading.Event(),Mock(),max_age=2)
    backend.set_cancel_event(threading.Event());backend.frame=d.capture()
    cmd=Command(Kind.WALK_TO,Priority.NAVIGATION,'navegacao','rota',payload={'pos':Position(101,100,7)})
    g=dict(found=True,kind='walk_to',target_id='(101,100,7)',surface='terrain',x=500,y=500,confidence=.99,reason='tile identificado')
    client.ground.return_value=Grounding(**{**g,'target_id':'outra posição'})
    with pytest.raises(InputFocusLost):backend.send(cmd,observation().snapshot(time.monotonic()))
    assert not d.clicks
    def cancel(*args):backend.cancel.set();return Grounding(**g)
    client.ground.side_effect=cancel
    with pytest.raises(InputCancelled):backend.send(cmd,observation().snapshot(time.monotonic()))
    assert not d.clicks and not legacy.send.called


def test_visual_attack_never_accepts_player_even_if_model_wants_to_click():
    d=FakeDesktop();d._window=lambda:d.capture().window
    legacy=Mock();legacy.supports.return_value=False
    backend=VisualBackend(d,Mock(),legacy,threading.Event(),Mock())
    backend.set_cancel_event(threading.Event());backend.frame=d.capture()
    snap=observation(creatures=[{'id':'p','name':'Pessoa','is_player':True}]).snapshot(time.monotonic())
    cmd=Command(Kind.ATTACK,Priority.COMBAT,'combate','alvo',payload={'ref':'p'})
    with pytest.raises(ValueError,match='monstro'):backend.send(cmd,snap)
    backend.client.ground.assert_not_called()


def test_factory_profile_reports_missing_features_instead_of_claiming_full_hunt():
    b=load_bundle(DEFAULT_PROFILE.parent/'tibia_oficial.yaml')
    legacy=Mock();legacy.supports.return_value=False
    rows={r['name']:r for r in capabilities(b,legacy)}
    assert all(r['integrated'] for r in rows.values())
    for name in ('cura_mana','combate','rotas','loot','compras','vendas','deposito','equipamentos','treino'):
        assert not rows[name]['ready'] and rows[name]['reasons']


def test_full_session_uses_controller_and_writes_blocking_reason_without_clicking(tmp_path):
    c=FakeClient();c.observe=lambda *a:observation()
    d=FakeDesktop();legacy=Mock();legacy.supports.return_value=False
    b=load_bundle(DEFAULT_PROFILE.parent/'tibia_oficial.yaml');b.profile.safety.startup_delay_s=0
    v=VisualService(lambda:d,tmp_path,client_factory=lambda m:c)
    v.start_session(b,legacy,None)
    report,_=finish(v)
    assert report['mode']=='autobot_full_controller' and report['result']=='blocked_profile'
    assert isinstance(v._full.controller,Controller) and report['capabilities']
    assert not d.clicks and not legacy.send.called
    assert v.status()['max_clicks'] is None
    v.close()


def test_inflight_full_session_cancel_is_immediate_and_never_sends_late_input(tmp_path):
    entered,release=threading.Event(),threading.Event()
    c=FakeClient()
    def read(*a):entered.set();assert release.wait(3);return observation()
    c.observe=read;d=FakeDesktop();legacy=Mock();legacy.supports.return_value=True
    b=load_bundle(DEFAULT_PROFILE);b.profile.safety.startup_delay_s=0
    v=VisualService(lambda:d,tmp_path,client_factory=lambda m:c)
    try:
        v.start_session(b,legacy,None);assert entered.wait(2)
        v.stop();assert v._full.controller.arbiter._cancel.is_set()
        release.set();report,_=finish(v)
        assert report['result']=='cancelled' and not d.clicks and not legacy.send.called
    finally:release.set();v.close()


def test_visual_observation_drives_original_healing_and_prioritizes_it_over_navigation():
    h=SimHarness();b=h.bundle
    source=SnapshotSource();d=FakeDesktop();d._window=lambda:d.capture().window
    backend=VisualBackend(d,Mock(),h.input,threading.Event(),Mock(),max_age=2)
    ctrl=Controller(b,source,backend,Clock());ctrl.start()
    source.latest=observation(hp=20,hp_max=100,mana=150,mana_max=200,
        supplies={'health potion':10,'mana potion':10,'meat':20},pz=False,combat_lock=False,
        conditions=[],target='',money=500,bank=1000).snapshot(time.monotonic())
    backend.frame=d.capture();ctrl.tick()
    assert ctrl.healing.uses and h.input.sent
    assert h.input.sent[0].source=='cura' and h.input.sent[0].priority==Priority.EMERGENCY


def test_repeated_visual_messages_and_corpses_do_not_become_new_events():
    source=SnapshotSource()
    source.publish(observation(messages=['NPC: hi'],corpses=[{'ref':'c','pos':(100,100,7)}]).snapshot(10))
    source.publish(observation(messages=['NPC: hi'],corpses=[{'ref':'c','pos':(100,100,7)}]).snapshot(12))
    assert source.read().messages.value==[] and source.read().corpses.value[0].created==10
    source.publish(observation(messages=['NPC: hi','NPC: trade']).snapshot(13))
    assert source.read().messages.value==['NPC: trade']


def from_snapshot(s):
    if s.connection.value.value=='offline':
        return observation(scene='menu',online=False,dead=s.dead.value,ui_ok=False).snapshot(s.ts)
    data={name:s.get(name).value for name in ('hp','hp_max','mana','mana_max','money','bank','level','experience',
        'supplies','skills','stamina_min','target','combat_lock','cooldowns','dead','equipment','fight_mode',
        'skill_progress','item_charges','movement_mode','messages','ui_ok')}
    data.update(pos=s.position.value.to_dict(),cap=s.capacity.value,pz=s.in_protection_zone.value,
        online=True,conditions=list(s.conditions.value),inventory_complete=True,equipment_complete=True,
        creatures=[{'id':c.ref,'name':c.name,'is_player':c.is_player,'hp_pct':c.hp_pct,
            'pos':c.pos.to_dict() if c.pos else None,'attacking_me':c.attacking_me,'battle_row':c.battle_row}
            for c in s.creatures.value],players_detectable=True,
        corpses=[{'ref':c.ref,'pos':c.pos.to_dict()} for c in s.corpses.value],
        open_containers=[{'ref':c.ref,'kind':c.kind,'items':list(c.items),'capacity_slots':c.capacity_slots}
            for c in s.open_containers.value],npc_window=s.npc_window.value.to_dict())
    return observation(**data).snapshot(s.ts)


def test_complete_simulation_cycle_keeps_same_decisions_through_visual_contract():
    baseline=SimHarness(seed=1).start()
    bridged=SimHarness(seed=1)
    raw=bridged.perception;d=FakeDesktop();d._window=lambda:d.capture().window
    backend=VisualBackend(d,Mock(),bridged.input,threading.Event(),Mock())
    backend.set_cancel_event(bridged.ctrl.arbiter._cancel)
    cache=SnapshotSource()
    class Adapter:
        def read(self):
            backend.frame=d.capture()
            return cache.publish(from_snapshot(raw.read()))
    bridged.ctrl.perception=Adapter();bridged.ctrl.arbiter.backend=backend;bridged.start()
    baseline.run(1800);bridged.run(1800)
    assert bridged.sent_log==baseline.sent_log
    assert bridged.states_seen==baseline.states_seen
    assert bridged.ctrl.looting.picked==baseline.ctrl.looting.picked
    assert bridged.ctrl.ctx.bb.spent_session==baseline.ctrl.ctx.bb.spent_session
    assert {'CACAR','COLETAR','REABASTECER','VENDER','DEPOSITAR'} <= set(bridged.states_seen)
    backend.client.ground.assert_not_called()


def test_training_and_equipment_use_the_original_managers_through_visual_observations():
    from autobot.config.models import SkillTask
    from .test_equipment_skills import training_harness, base, gear
    task=SkillTask(skill='magic',method='magic',hotkey='F8',mana_cost=20,max_minutes=.2)
    train=training_harness(task)
    equipment=base();gear(equipment,'axe','weapon',{'attack':10},'axe');gear(equipment,'shield','shield',{'defense':10})
    for h in (train,equipment):
        raw=h.perception;d=FakeDesktop();d._window=lambda d=d:d.capture().window
        backend=VisualBackend(d,Mock(),h.input,threading.Event(),Mock())
        backend.set_cancel_event(h.ctrl.arbiter._cancel)
        cache=SnapshotSource()
        class Adapter:
            def read(self):
                backend.frame=d.capture()
                return cache.publish(from_snapshot(raw.read()))
        h.ctrl.perception=Adapter();h.ctrl.arbiter.backend=backend
        h.start();h.run(180)
    assert train.ctrl.training.advanced.finished
    assert train.world.stats.keys_pressed.get('F8',0)>0 and train.world.fight_mode=='balanced'
    assert equipment.world.equipment.get('weapon')=='axe'
    assert equipment.world.equipment.get('shield')=='shield'


def test_full_service_stabilizes_reads_and_executes_original_heal(tmp_path):
    from autobot.config.models import HealRule
    b=load_bundle(DEFAULT_PROFILE)
    b.profile.session.mode='manutencao';b.profile.safety.startup_delay_s=0
    b.profile.safety.perception_recover_frames=3
    b.profile.healing=[HealRule(name='cura',action='spell',hotkey='f1',below_pct=70)]
    c=FakeClient();c.observe=lambda *a:observation(hp=50)
    d=FakeDesktop();d._window=lambda:d.capture().window
    legacy=Mock();legacy.supports.return_value=True
    sent=threading.Event();legacy.send.side_effect=lambda *a:sent.set()
    v=VisualService(lambda:d,tmp_path,client_factory=lambda m:c)
    try:
        v.start_session(b,legacy,None)
        assert sent.wait(2),v.status()
        v.stop();report,_=finish(v)
        assert legacy.send.call_args.args[0].source=='cura'
        assert legacy.send.call_args.args[0].payload=={'key':'f1'}
        assert report['actions_sent']>=1
        assert sum(e['kind']=='observation' for e in report['events'])>=4
    finally:v.close()


def test_parent_watchdog_cancels_each_physical_substep():
    from autobot.visual.bridge import CancelSignals
    parent,session,arbiter=(threading.Event() for _ in range(3))
    legacy=Mock();backend=VisualBackend(FakeDesktop(),Mock(),legacy,session,Mock(),parent_cancel=parent)
    backend.set_cancel_event(arbiter)
    signal=legacy.set_cancel_event.call_args.args[0]
    assert not signal.is_set()
    parent.set()
    assert signal.is_set() and signal.wait(.5)
    with pytest.raises(InputCancelled):backend._check()


def test_interrupted_visual_transaction_keeps_budget_and_blocks_parent(tmp_path):
    parent=SimHarness().ctrl
    b=parent.bundle;b.profile.safety.startup_delay_s=0
    c=FakeClient();d=FakeDesktop()
    v=VisualService(lambda:d,tmp_path,client_factory=lambda m:c)
    def read(*args):
        child=v._full.controller
        child.ctx.bb.transaction={'description':'compra','reserved_cost':123}
        child.ctx.bb.spent_session=123
        v.stop()
        return observation()
    c.observe=read
    v.start_session(b,parent.arbiter.backend,parent)
    report,_=finish(v)
    assert parent.ctx.bb.spent_session==123 and parent.ctx.bb.transaction_interrupted
    assert parent.ctx.bb.transaction['reserved_cost']==123 and parent.pause_kind=='critico'
    assert report['controller']['resiliencia']['transacao_interrompida']
    v.close();parent.memory.close()
