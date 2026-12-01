import json
from pathlib import Path
import sys
import urllib.request

import pytest

from autobot.desktop import DesktopService, data_directory, main, prepare_data, resources, self_test


def test_prepares_editable_profiles_and_preserves_user_changes(tmp_path):
    directory = prepare_data(tmp_path / "dados com espaços ação")
    profile = directory / "profiles" / "characters" / "sim_cavaleiro.yaml"
    original = profile.read_text(encoding="utf-8")
    profile.write_text(original + "\n# configuracao do usuario\n", encoding="utf-8")
    calibration = directory / "calibration" / "calibracao.yaml"
    calibration.write_text(calibration.read_text(encoding="utf-8") + "\n# calibracao do usuario\n", encoding="utf-8")
    prepare_data(directory)
    assert profile.read_text(encoding="utf-8").endswith("# configuracao do usuario\n")
    assert calibration.read_text(encoding="utf-8").endswith("# calibracao do usuario\n")
    assert (directory / "profiles" / "routes" / "sim_caca_loop.yaml").is_file()
    assert (directory / "profiles" / "servers" / "simulador.yaml").is_file()


def test_frozen_resources_are_separate_from_user_data(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert resources() == tmp_path / "bundle"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    assert data_directory() == tmp_path / "appdata" / "AutobotTibia"


def test_desktop_service_serves_panel_starts_paused_and_cleans_up(tmp_path):
    service = DesktopService(prepare_data(tmp_path))
    url = service.start()
    try:
        with urllib.request.urlopen(url + "api/status", timeout=5) as response:
            status = json.load(response)
        assert status["modo"] == "sim" and status["estado"] == "PAUSADO"
        assert service.app.ctrl.arbiter.sent_count == 0
        with pytest.raises(ValueError, match="encerre"):
            service.start()
    finally:
        app = service.app
        service.stop()
    assert app.ctrl.arbiter.disabled_reason and app.ctrl.memory.closed
    assert service.app is None and service.server is None
    service.stop()


def test_desktop_self_test_checks_profiles_panel_and_storage(tmp_path):
    result = self_test(tmp_path)
    assert result["passed"] and not result["frozen"]
    assert result["physical_inputs"] == 0 and result["state"] == "PAUSADO"
    assert list((tmp_path / "logs" / "events").glob("*.sqlite3"))


def test_main_self_test_writes_report_without_opening_gui(tmp_path):
    report = tmp_path / "report.json"
    assert main(["--self-test", "--data-dir", str(tmp_path / "dados"), "--report", str(report)]) == 0
    assert json.loads(report.read_text(encoding="utf-8"))["passed"]


def test_self_test_errors_are_reported_without_a_modal_dialog(tmp_path, monkeypatch):
    monkeypatch.setattr("autobot.desktop.self_test", lambda directory: (_ for _ in ()).throw(ValueError("erro de teste")))
    report = tmp_path / "report.json"
    assert main(["--self-test", "--data-dir", str(tmp_path / "dados"), "--report", str(report)]) == 1
    result = json.loads(report.read_text(encoding="utf-8"))
    assert not result["passed"] and "erro de teste" in result["error"]
