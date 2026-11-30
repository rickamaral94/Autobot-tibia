from pathlib import Path
from types import SimpleNamespace

import pytest

from autobot.config.client_presets import official_calibration
from autobot.config.loader import load_bundle
from autobot.perception.calibration import Calibration

ROOT=Path(__file__).resolve().parents[1]


def test_official_reference_files_load_without_invented_screen_or_server_data():
    bundle=load_bundle(ROOT/'profiles/characters/tibia_oficial.yaml')
    c=Calibration.load(ROOT/'profiles/clients/tibia_oficial.yaml')
    assert c.model_dump()==official_calibration().model_dump()
    assert bundle.server.client.interface_preset=='tibia_official'
    assert bundle.profile.session.mode=='manutencao'
    assert c.resolution==[0,0] and c.ui_anchor is None and not c.verified
    assert not c.equipment_complete and not c.inventory_complete
    assert bundle.server.items=={} and not bundle.server.client.verified


@pytest.mark.parametrize('args,expected',[
    ([], 'sim_cavaleiro.yaml'),
    (['--modo','real'], 'tibia_oficial.yaml'),
    (['--modo','real','--perfil','meu_ot.yaml'], 'meu_ot.yaml'),
])
def test_panel_selects_official_only_for_real_mode_without_explicit_profile(monkeypatch,args,expected):
    import autobot.__main__ as cli
    import autobot.app
    import autobot.ui.server
    called=[]
    def app(profile,**kwargs):
        called.append(Path(profile).name)
        return SimpleNamespace(shutdown=lambda:None)
    class Server:
        def __init__(self,*args,**kwargs):pass
        def serve_forever(self):raise KeyboardInterrupt
    monkeypatch.setattr(autobot.app,'BotApp',app)
    monkeypatch.setattr(autobot.ui.server,'PanelServer',Server)
    assert cli.main(['painel','--sem-navegador',*args])==0
    assert called==[expected]
