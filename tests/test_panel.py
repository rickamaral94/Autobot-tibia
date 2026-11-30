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


def test_panel_requires_token_and_controls_bot(panel):
    app, srv, base = panel
    code, _ = call(base + "/api/control", {"action": "start"}, token="errado")
    assert code == 403
    code, st = call(base + "/api/status")
    assert code == 200 and st["estado"] == "PAUSADO" and st["modo"] == "sim"
    code, _ = call(base + "/api/control", {"action": "start"}, token=srv.token)
    assert code == 200
    time.sleep(1.0)
    _, st = call(base + "/api/status")
    assert st["estado"] != "PAUSADO"
    code, _ = call(base + "/api/control", {"action": "emergency"}, token=srv.token)
    _, st = call(base + "/api/status")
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


def test_panel_only_binds_localhost():
    with pytest.raises(ValueError):
        PanelServer(object(), host="0.0.0.0", port=0)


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
