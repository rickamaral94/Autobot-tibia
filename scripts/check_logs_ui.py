"""Teste do painel real em navegador headless, com dados fictícios de simulação.

Instale .[ui] e `python -m playwright install chromium --only-shell` antes de executar.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autobot.app import BotApp
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.server import PanelServer
from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--chromium-path")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="autobot-ui-") as tmp:
        output = args.output_dir or Path(tmp)
        output.mkdir(parents=True, exist_ok=True)
        app = BotApp(DEFAULT_PROFILE, mode="sim", log_dir=tmp, sim_speed=100)
        srv = PanelServer(app, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with app.runtime.lock:
                for i in range(1500):
                    app.ctrl.log.emit(i, "mensagem", f"Teste visual {i}" +
                        (" <img src=x onerror=alert(1)>" if i == 1499 else ""))
            app.control("start")
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=args.chromium_path)
                page = browser.new_page(viewport={"width": 1440, "height": 1050})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("dialog", lambda dialog: (errors.append(dialog.message), dialog.dismiss()))
                page.goto(f"http://127.0.0.1:{srv.httpd.server_address[1]}")
                page.get_by_role("button", name="Logs e aprendizado", exact=True).click()
                page.locator("#lAuto").uncheck()
                page.locator("#ltext").fill("Teste visual")
                page.get_by_role("button", name="Buscar / mais recentes").click()
                page.wait_for_function("document.querySelectorAll('#ltab tr').length===501")
                page.wait_for_function("document.querySelector('#ltab').textContent.includes('Teste visual 1499')")
                assert page.locator("#ltab img").count() == 0
                page.get_by_role("button", name="Mais antigos", exact=True).click()
                page.wait_for_function("document.querySelector('#ltab').textContent.includes('Teste visual 999') && !document.querySelector('#ltab').textContent.includes('Teste visual 1499')")
                assert not page.locator("#lAuto").is_checked()
                with page.expect_download() as download:
                    page.get_by_role("button", name="Exportar página (JSON)", exact=True).click()
                artifact = output / "logs-page.json"
                download.value.save_as(artifact)
                data = json.loads(artifact.read_text())
                assert data["format"] == "autobot.logs.v1" and len(data["events"]) == 500
                assert data["next_before"]
                page.get_by_role("button", name="Buscar / mais recentes").click()
                page.wait_for_function("document.querySelector('#ltab').textContent.includes('Teste visual 1499')")
                page.wait_for_function("document.querySelectorAll('#learningWindows tr').length>1")
                page.get_by_role("button", name="Conhecimento", exact=True).click()
                page.wait_for_function("document.querySelector('#kResults').textContent.length>0")
                page.locator("#kKind").select_option("creatures")
                page.locator("#kText").fill("Dragon")
                page.get_by_role("button", name="Consultar", exact=True).click()
                page.wait_for_function("document.querySelector('#kResults').textContent.includes('loot_sample_kills')")
                page.locator("#kMap").click()
                page.wait_for_function("document.querySelector('#kMapImage').naturalWidth>0")
                page.locator("#qItem").fill("Health Potion")
                page.locator("#qPlace").fill("NPC teste")
                page.locator("#qSave").click()
                page.wait_for_function("document.querySelector('#qError').textContent.includes('Informe o preço')")
                page.locator("#qPrice").fill("50")
                page.locator("#qSave").click()
                page.wait_for_function("document.querySelector('#qResults').textContent.includes('NPC teste')")
                page.screenshot(path=str(output / "knowledge-desktop.png"), full_page=True)
                page.get_by_role("button", name="Logs e aprendizado", exact=True).click()
                page.screenshot(path=str(output / "logs-desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(output / "logs-mobile.png"), full_page=True)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, errors
                print(json.dumps({"ui": "passed", "page_rows": 500, "pagination": True,
                    "export": True, "html_escaped": True, "mobile_no_horizontal_overflow": True,
                    "js_errors": errors}))
                browser.close()
        finally:
            srv.shutdown()
            app.shutdown()


if __name__ == "__main__":
    main()
