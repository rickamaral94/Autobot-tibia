"""Painel: API local com token, controle e validação de perfil (modo simulador)."""
import json
import threading
import time
import urllib.request

import pytest

from autobot.app import BotApp
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.server import PanelServer


@pytest.fixture
def panel(tmp_path):
    app = BotApp(DEFAULT_PROFILE, mode="sim", log_dir=tmp_path, sim_speed=20)
    srv = PanelServer(app, port=0)
    port = srv.httpd.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield app, srv, f"http://127.0.0.1:{port}"
    srv.shutdown()
    app.shutdown()


def call(url, body=None, token=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": token or ""})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def responsive_status(base, timeout=3):
    """Uma disputa transitória pelo lock não equivale a estado final incorreto."""
    deadline = time.monotonic() + timeout
    while True:
        code, st = call(base + "/api/status")
        assert code == 200
        if not st.get("sem_resposta") or time.monotonic() >= deadline:
            return st
        time.sleep(.02)


def test_panel_requires_token_and_controls_bot(panel):
    app, srv, base = panel
    code, _ = call(base + "/api/control", {"action": "start"}, token="errado")
    assert code == 403
    st = responsive_status(base)
    assert st["estado"] == "PAUSADO" and st["modo"] == "sim"
    code, _ = call(base + "/api/control", {"action": "start"}, token=srv.token)
    assert code == 200
    time.sleep(1.0)
    st = responsive_status(base)
    assert st["estado"] != "PAUSADO"
    code, _ = call(base + "/api/control", {"action": "emergency"}, token=srv.token)
    st = responsive_status(base)
    assert st["estado"] == "ENCERRADO" and st["execucao_desativada"]


def test_panel_validates_profile_and_blocks_save_while_running(panel):
    app, srv, base = panel
    _, prof = call(base + "/api/profile")
    data = prof["data"]
    code, res = call(base + "/api/profile/validate", {"data": data}, token=srv.token)
    assert code == 200 and res["ok"]
    bad = dict(data, vitals=dict(data["vitals"], hp_emergency_pct=95))
    code, res = call(base + "/api/profile/validate", {"data": bad}, token=srv.token)
    assert code == 400
    call(base + "/api/control", {"action": "start"}, token=srv.token)
    code, res = call(base + "/api/profile/save", {"data": data}, token=srv.token)
    assert code == 400 and "pause" in res["erro"]


def test_log_search_pagination_export_learning_and_restart(panel):
    app, srv, base = panel
    with app.runtime.lock:
        for i in range(1205):
            app.ctrl.log.emit(i, "mensagem", f"busca {i}", extra="<img src=x onerror=alert(1)>")
    code, page = call(base + "/api/logs?limit=500&cat=mensagem&text=busca")
    assert code == 200 and len(page["events"]) == 500 and page["persistent"]
    code, older = call(base + f"/api/logs?limit=500&cat=mensagem&before={page['next_before']}")
    assert code == 200 and not {r["id"] for r in page["events"]} & {r["id"] for r in older["events"]}
    code, exported = call(base + "/api/logs/export?limit=99999&cat=mensagem")
    assert code == 200 and len(exported["events"]) == 1000
    assert exported["format"] == "autobot.logs.v1" and exported["next_before"]
    code, learning = call(base + "/api/learning/export")
    assert code == 200 and learning["format"] == "autobot.feedback.v1"
    assert learning["adaptive_attacks"] and learning["message_history_limit"] == 10000
    assert learning["session"] == page["session"]
    assert call(base + "/api/logs?limit=invalid")[0] == 400
    assert call(base + "/api/logs?before=invalid")[0] == 400
    code, _ = call(base + "/api/control", {"action": "reset"}, token=srv.token)
    assert code == 200
    _, restored = call(base + "/api/logs?cat=mensagem&text=busca")
    assert restored["stored"] >= 1205 and restored["events"]
    _, current = call(base + "/api/logs?cat=mensagem&session=current")
    assert current["events"] == []


def test_panel_only_binds_localhost():
    with pytest.raises(ValueError):
        PanelServer(object(), host="0.0.0.0", port=0)


def test_blocked_runtime_does_not_block_panel_or_emergency(panel):
    app, srv, base = panel
    _, fresh = call(base + "/api/status")
    assert fresh["snapshot"] is not None and "tempos_laco" in fresh
    entered, release = threading.Event(), threading.Event()
    def hold():
        with app.runtime.lock, app.ctrl._control_lock:
            entered.set()
            release.wait(8)
    worker = threading.Thread(target=hold, daemon=True); worker.start()
    try:
        assert entered.wait(2)
        code, st = call(base + "/api/status")
        assert code == 200 and st["estado"] == "SEM_RESPOSTA"
        assert st["snapshot"] is None and st["percepcao"] is None
        assert call(base + "/api/learning")[0] == 503
        assert call(base + "/api/control", {"action":"start"}, token=srv.token)[0] == 503
        assert call(base + "/api/control", {"action":"emergency"}, token=srv.token)[0] == 200
        assert app.ctrl.arbiter.disabled_reason and app.ctrl._stop_requested
    finally:
        release.set(); worker.join(2)


def test_equipment_and_training_panel_contract(panel):
    app,srv,base=panel
    _,profile=call(base+"/api/profile")
    assert profile["data"]["equipment_optimizer"]["objective"]=="balanced"
    assert profile["data"]["training"]["tasks"]==[]
    code,result=call(base+"/api/control",{"action":"equipment_analyze"},token=srv.token)
    assert code==200
    _,status=call(base+"/api/status")
    assert "equipamentos" in status and "treinamento" in status
    code,result=call(base+"/api/control",{"action":"training_start"},token=srv.token)
    assert code==400 and "treino" in result["erro"]


def test_panel_official_reference_is_default_for_new_calibration(panel):
    _,_,base=panel
    code,reference=call(base+'/api/client-reference')
    assert code==200 and reference['id']=='tibia_official'
    _,calibration=call(base+'/api/calibration')
    assert calibration['data'] is None
    assert calibration['default_data']==reference['calibration']
    assert reference['calibration']['input']['use_at_modifier']=='ctrl'


def test_knowledge_and_economy_api_preserve_execution_boundaries(panel):
    app,srv,base=panel
    code,data=call(base+'/api/knowledge/summary')
    assert code==200 and data['counts']['equipment']==1658
    code,data=call(base+'/api/knowledge?kind=creatures&text=Dragon&limit=1')
    assert code==200 and data['results'][0]['name']=='Dragon'
    assert data['results'][0]['advisory_only']
    assert call(base+'/api/knowledge?limit=101')[0]==400
    with urllib.request.urlopen(base+'/api/knowledge/map.png?x=32369&y=32241&z=7') as r:
        assert r.headers['Content-Type']=='image/png' and r.read().startswith(b'\x89PNG')
    body={'quotes':[dict(item='Sword',price=50,venue='npc',side='sell',place='NPC') ]}
    assert call(base+'/api/economy/quotes',body)[0]==403
    assert call(base+'/api/economy/quotes',body,token=srv.token)[0]==200
    code,result=call(base+'/api/economy?item=Sword')
    assert code==200 and result['quotes'][0]['price']==50
    assert result['quotes'][0]['source']=='manual'
    assert app.ctrl.arbiter.sent_count==0 and 'Sword' not in app.bundle.server.items
    assert call(base+'/api/economy/quotes',{'quotes':[42]},token=srv.token)[0]==400
