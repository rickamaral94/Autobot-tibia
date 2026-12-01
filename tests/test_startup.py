"""Clique -> prazo para Alt+Tab -> captura/calibração -> leituras estáveis -> ação."""
import pytest

from autobot.config.loader import load_bundle
from autobot.config.models import HealRule
from autobot.core.controller import Controller, State
from autobot.core.eventlog import EventLog
from autobot.core.types import Connection, ManualClock, Obs, Snapshot
from autobot.perception.autocalibration import AutoScreenPerception
from autobot.config.client_presets import official_calibration
from autobot.sim.harness import DEFAULT_PROFILE
from tests.test_panel import panel
from tests.test_core import FakeBackend
from tests.test_autocalibration import frame


class Source:
    def __init__(self,clock):
        self.clock=clock
        self.known=False
    def read(self):
        s=Snapshot.empty(self.clock.now())
        if self.known:
            for name,value in [('connection',Connection.ONLINE),('ui_ok',True),('hp_percent',50.),('mana_percent',80.)]:
                setattr(s,name,Obs(value,1,self.clock.now(),'test'))
        return s


@pytest.fixture
def system():
    bundle=load_bundle(DEFAULT_PROFILE)
    bundle.profile.session.mode='manutencao'
    bundle.profile.healing=[HealRule(name='cura percentual',action='spell',hotkey='f1',below_pct=70)]
    bundle.profile.supplies={}
    bundle.profile.safety.perception_recover_frames=3
    bundle.profile.rest.food_hotkey=None
    clock=ManualClock(0)
    source=Source(clock)
    backend=FakeBackend();backend.focused=False
    ctrl=Controller(bundle,source,backend,clock,EventLog(),observe=True)
    return ctrl,clock,source,backend


def tick(system,t,known=None,focused=None):
    ctrl,clock,source,backend=system
    clock.t=t
    if known is not None:source.known=known
    if focused is not None:backend.focused=focused
    ctrl.tick()
    return ctrl


def test_start_gives_eight_seconds_and_waits_for_focus_without_pausing(system):
    ctrl,_,_,backend=system
    ctrl.arm_start()
    for t in [0,1,7.9,8,12,30]:
        tick(system,t)
        assert ctrl.state==State.AGUARDANDO_INICIO and not ctrl.started
        assert not backend.sent
    assert ctrl.status()['inicio']['phase']=='waiting_focus'
    assert ctrl.status()['inicio']['remaining_s']==0


def test_no_action_before_grace_or_until_three_fresh_good_readings(system):
    ctrl,clock,source,backend=system
    ctrl.arm_start()
    tick(system,7.9,True,True)
    assert not ctrl.started and not backend.sent
    for t in [8,8.1]:
        tick(system,t)
        assert not ctrl.started
    tick(system,8.2)
    assert ctrl.started and ctrl.state==State.PREPARAR and not ctrl.observe
    assert not backend.sent
    tick(system,8.3)
    assert any(cmd.payload.get('key')=='f1' for cmd in backend.sent)
    assert not ctrl.ctx.snap.hp.known and ctrl.ctx.hp_pct()==50


def test_missing_capture_keeps_preparation_and_late_reading_starts_without_second_click(system):
    ctrl,_,_,backend=system
    ctrl.arm_start()
    for t in [8,9,10]:tick(system,t,False,True)
    assert ctrl.startup.phase=='calibrating' and not backend.sent
    for t in [11,11.1,11.2]:tick(system,t,True,True)
    assert ctrl.started and not ctrl.observe


def test_bad_or_unfocused_frame_resets_startup_streak(system):
    ctrl,_,_,backend=system
    ctrl.arm_start()
    tick(system,8,True,True);tick(system,8.1)
    tick(system,8.2,False)
    assert ctrl.startup.good_frames==0
    tick(system,8.3,True);tick(system,8.4)
    tick(system,8.5,True,False)
    assert ctrl.startup.good_frames==0 and not backend.sent


@pytest.mark.parametrize('action',['pause','stop','emergency_stop'])
def test_user_cancellation_never_restarts_later(system,action):
    ctrl,_,_,backend=system
    ctrl.arm_start()
    getattr(ctrl,action)()
    for t in [9,10,11]:tick(system,t,True,True)
    assert ctrl.startup is None and not ctrl.started and not backend.sent


def test_repeated_click_does_not_restart_countdown(system):
    ctrl,clock,_,_=system
    ctrl.arm_start();original=ctrl.startup
    clock.t=3;ctrl.arm_start()
    assert ctrl.startup is original and ctrl.status()['inicio']['remaining_s']==5


def test_startup_timeout_reports_actual_blocker_and_no_late_auto_start(system):
    ctrl,_,_,backend=system
    ctrl.bundle.profile.safety.startup_timeout_s=10
    ctrl.arm_start();tick(system,9,False,True)
    tick(system,19)
    assert ctrl.state==State.PAUSADO and ctrl.startup is None
    assert 'Preparação não concluída' in ctrl.reason and not backend.sent
    for t in [20,21,22]:tick(system,t,True,True)
    assert not ctrl.started


def test_empty_profile_does_not_claim_it_is_playing(system):
    ctrl,_,_,backend=system
    ctrl.bundle.profile.healing=[]
    ctrl.bundle.profile.emergency.escape_hotkey=None
    ctrl.arm_start();tick(system,9,True,True)
    assert ctrl.startup.phase=='waiting_profile'
    assert 'não contém uma rotina de caça' in ctrl.reason
    assert not ctrl.started and not backend.sent


def test_controller_failure_cannot_be_bypassed_by_startup(system):
    ctrl,_,_,backend=system
    ctrl.arbiter.disable('watchdog',latched=True)
    with pytest.raises(ValueError):ctrl.arm_start()
    assert ctrl.startup is None and not backend.sent


def test_mode_specific_perception_recovery_does_not_require_inventory_in_maintenance(system):
    ctrl,clock,source,backend=system
    backend.focused=True
    ctrl.bundle.profile.safety.auto_resume_after_perception=True
    ctrl.start();ctrl.tick()
    assert ctrl.pause_kind=='percepcao'
    for t in [1,2,3]:tick(system,t,True,True)
    assert ctrl.state==State.PREPARAR
    assert not ctrl.ctx.health.ok['inventory'] and not ctrl.ctx.health.ok['position']


def test_live_auto_calibration_can_start_without_ocr_maxima(system):
    ctrl,clock,_,backend=system
    backend.focused=True
    image=frame(hp=.6,mana=.8)
    ctrl.perception=AutoScreenPerception(official_calibration(),lambda:image,clock,
                                        focus_check=lambda:backend.focused)
    ctrl.arm_start()
    for t in [8,8.1,8.2]:
        clock.t=t;ctrl.tick()
    assert ctrl.started and not ctrl.observe and ctrl.ctx.health.ok['vitals']
    assert ctrl.ctx.snap.hp_max.value is None and ctrl.ctx.snap.hp.value is None
    clock.t=8.3;ctrl.tick()
    assert backend.sent


def test_absolute_mana_cost_is_not_assumed_from_percentages(system):
    ctrl,_,_,backend=system
    ctrl.bundle.profile.healing[0].mana_cost=20
    ctrl.arm_start()
    for t in [8,8.1,8.2,8.3]:tick(system,t,True,True)
    assert ctrl.started and not backend.sent


@pytest.mark.parametrize('field,value,confidence,age',[('hp_percent',50,.1,0),('mana_percent',80,1,20),('hp_percent',-1,1,0),('mana_percent',101,1,0)])
def test_percent_only_readings_require_valid_range_confidence_and_age(field,value,confidence,age):
    from autobot.perception.validator import PerceptionValidator
    clock=ManualClock(20);source=Source(clock);source.known=True
    snapshot=source.read()
    setattr(snapshot,field,Obs(value,confidence,20-age))
    assert not PerceptionValidator().check(snapshot,20).ok['vitals']


def test_valid_percentage_cannot_hide_invalid_absolute_hp():
    from autobot.perception.validator import PerceptionValidator
    clock=ManualClock(0);source=Source(clock);source.known=True
    snapshot=source.read();snapshot.hp=Obs(300,1,0);snapshot.hp_max=Obs(100,1,0)
    assert not PerceptionValidator().check(snapshot,0).ok['vitals']


def test_api_real_start_is_nonblocking_and_observation_cancels(panel):
    from .test_panel import call
    app,srv,url=panel
    app.mode='real'
    code,result=call(url+'/api/control',{'action':'start'},token=srv.token)
    assert code==200 and result['estado']=='AGUARDANDO_INICIO'
    assert app.ctrl.startup.execute and not app.ctrl.started
    code,status=call(url+'/api/status')
    assert code==200 and status['inicio']['active'] and status['inicio']['remaining_s']>0
    call(url+'/api/control',{'action':'observe_on'},token=srv.token)
    assert app.ctrl.startup is None and app.ctrl.observe and app.ctrl.state==State.PAUSADO


def test_same_snapshot_cannot_count_as_multiple_fresh_frames(system):
    ctrl,clock,source,backend=system
    source.known=True;backend.focused=True
    clock.t=8
    fixed=source.read()
    source.read=lambda:fixed
    ctrl.arm_start();clock.t=16
    # Faz os horários das observações recentes, mas mantém a mesma captura repetida.
    fixed.ts=16
    for name in ('ui_ok','connection','hp_percent','mana_percent'):
        observation=fixed.get(name)
        setattr(fixed,name,Obs(observation.value,1,16))
    for t in (16,16.1,16.2):tick(system,t)
    assert not ctrl.started and not backend.sent


def test_emergency_during_enable_cannot_rearm_the_session(system,monkeypatch):
    import threading
    ctrl,_,_,backend=system
    ctrl.arm_start()
    tick(system,8,True,True);tick(system,8.1)
    original=ctrl.arbiter.enable
    def interrupted_enable():
        original()
        worker=threading.Thread(target=lambda:ctrl.emergency_stop('corrida durante início'))
        worker.start();worker.join(1)
        assert not worker.is_alive()
    monkeypatch.setattr(ctrl.arbiter,'enable',interrupted_enable)
    tick(system,8.2)
    assert not ctrl.started and not ctrl.arbiter.enabled and not backend.sent
    tick(system,8.3)
    assert ctrl.state==State.ENCERRADO and ctrl.startup is None


def test_absolute_mana_without_maximum_still_supports_absolute_rules():
    from autobot.perception.validator import PerceptionValidator
    clock=ManualClock(0);source=Source(clock);source.known=True
    snapshot=source.read()
    snapshot.hp=Obs(100,1,0);snapshot.hp_max=Obs(200,1,0)
    snapshot.mana=Obs(50,1,0);snapshot.mana_max=Obs.unknown(0)
    snapshot.mana_percent=Obs.unknown(0)
    assert PerceptionValidator().check(snapshot,0).ok['vitals']
