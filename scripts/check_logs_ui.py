"""Teste do painel real em navegador headless, com dados fictícios de simulação.

Instale .[ui] e `python -m playwright install chromium --only-shell` antes de executar.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import io
import zipfile
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from autobot.app import BotApp
from autobot.sim.harness import DEFAULT_PROFILE
from autobot.ui.server import PanelServer
from playwright.sync_api import sync_playwright
from autobot.visual.desktop import Frame
from autobot.visual.ollama import Decision, Verification, DEFAULT_MODEL
from autobot.visual.service import VisualService
from autobot.visual.observations import VisualObservation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--chromium-path")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="autobot-ui-") as tmp:
        output = args.output_dir or Path(tmp)
        output.mkdir(parents=True, exist_ok=True)
        app = BotApp(DEFAULT_PROFILE, mode="sim", log_dir=tmp, sim_speed=100)
        capture_done=threading.Event();capture_times=[]
        def capture_fixture():
            capture_times.append(time.perf_counter())
            image=io.BytesIO();Image.new('RGB',(160,100),'green').save(image,format='PNG')
            capture_done.set()
            return {"png":image.getvalue(),"window_title":"Tibia - Personagem teste",
                    "focus_matches":False,"exact_title_regex":"^Tibia - Personagem teste$"}
        visual_done=threading.Event()
        class FixtureDesktop:
            def capture(self):
                return Frame(np.full((600,800,3),90,np.uint8),
                    {'handle':1,'title':'Tibia - Fixture','x':0,'y':0,'w':800,'h':600},time.monotonic())
            def click(self,frame,x,y,cancel):
                assert not cancel.is_set()
        class FixtureModel:
            model=DEFAULT_MODEL
            def __init__(self,*args):pass
            def check(self):return {'available':True,'model_ready':True,'model':self.model}
            def decide(self,*args):return Decision(scene='playing',action='click',target='terrain',x=500,y=500,confidence=.95,reason='Clique sintético de teste da interface.')
            def observe(self,*args):return VisualObservation(scene='playing',confidence=.95)
            def verify(self,*args):
                visual_done.set()
                return Verification(effect='character_moved',confidence=.95,reason='Resultado sintético do teste de interface.')
        visual=VisualService(FixtureDesktop,output/'visual-reports',lambda:{'fixture':True},FixtureModel,delay_s=1,settle_s=0)
        srv = PanelServer(app, port=0, capture_provider=capture_fixture,visual_service=visual)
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
                page.get_by_role("button", name="Calibração", exact=True).click()
                page.wait_for_function("document.querySelector('#cyaml').value.includes('resolution')")
                page.locator('#cCap').click()
                page.wait_for_function("document.querySelector('#cmsg').textContent.includes('Alt+Tab')")
                assert page.locator('#cCap').is_disabled() and not capture_times
                page.locator('#cCancel').click()
                page.wait_for_function("document.querySelector('#cmsg').textContent.includes('cancelada')")
                assert not capture_times
                queued=time.perf_counter()
                page.locator('#cCap').click()
                page.wait_for_function("document.querySelector('#cmsg').textContent.includes('Alt+Tab')")
                other=browser.new_page();other.goto('about:blank');other.bring_to_front()
                assert capture_done.wait(8), 'captura não ocorreu com painel em segundo plano'
                assert capture_times[0]-queued>=5 and len(capture_times)==1
                page.bring_to_front();other.close()
                page.wait_for_function("document.querySelector('#cmsg').textContent.includes('concluída')")
                assert 'Tibia - Personagem teste' in page.locator('#cCaptureInfo').inner_text()
                page.locator('#cTest').click()
                page.wait_for_function("document.querySelector('#cSteps').textContent.includes('ui_anchor')")
                page.screenshot(path=str(output / "calibration-capture.png"), full_page=True)
                fixture = Image.new('RGB',(1000,700),(90,90,90))
                draw = ImageDraw.Draw(fixture)
                for x,color,filled in ((24,(0,190,0),200),(367,(0,70,190),266)):
                    draw.rectangle((x-2,30,x+334,43),fill=(130,130,130),outline=(30,30,30))
                    draw.rectangle((x,32,x+332,41),fill=(24,24,24))
                    draw.rectangle((x,32,x+filled-1,41),fill=color)
                fixture_path=output/'calibration-fixture.png'
                fixture.save(fixture_path)
                page.locator('#cFile').set_input_files(str(fixture_path))
                page.wait_for_function("document.querySelector('#cmsg').textContent.includes('referência reconhecida')")
                auto_data=json.loads(page.locator('#cyaml').input_value())
                auto_result=json.loads(page.locator('#cres').inner_text())
                assert auto_data['resolution']==[1000,700] and auto_data['hp_bar']['region']['w']==333
                assert abs(auto_result['percentages']['hp']-60)<1 and auto_result['reference_only']
                assert auto_data['ui_anchor']['file'].startswith('auto-anchor-')
                page.screenshot(path=str(output/'calibration-auto.png'),full_page=True)

                page.get_by_role("button", name="Logs e aprendizado", exact=True).click()
                page.screenshot(path=str(output / "logs-desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(output / "logs-mobile.png"), full_page=True)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                # O mesmo botão do painel usa preparação no modo real e permite cancelar.
                app.control('reset')
                app.mode='real'
                app.bundle.profile.safety.startup_delay_s=60
                page.get_by_role('button',name='Painel',exact=True).click()
                page.wait_for_function("document.querySelector('#bStart').textContent.includes('Iniciar jogo')")
                page.locator('#vFull').uncheck()
                before_commands=app.ctrl.arbiter.sent_count
                page.locator('#bStart').click()
                page.wait_for_function("document.querySelector('#startSequence').textContent.includes('Alt+Tab')")
                assert page.locator('#bStart').is_disabled()
                assert app.ctrl.arbiter.sent_count==before_commands
                page.get_by_role('button',name='Pausar',exact=True).click()
                page.wait_for_function("document.querySelector('#startSequence').classList.contains('hide')")
                assert app.ctrl.startup is None and not page.locator('#bStart').is_disabled()
                page.locator('#vCheck').click()
                page.wait_for_function("document.querySelector('#vStatus').textContent.includes('IA local pronta')")
                page.locator('#vStart').click()
                page.wait_for_function("document.querySelector('#vStatus').textContent.includes('Alt+Tab')")
                other=browser.new_page();other.goto('about:blank');other.bring_to_front()
                assert visual_done.wait(5),'o teste visual dependeu do navegador em primeiro plano'
                visual._thread.join(3)
                page.bring_to_front();other.close()
                page.wait_for_function("!document.querySelector('#vDownload').classList.contains('hide')")
                with page.expect_download() as download:
                    page.locator('#vDownload').click()
                visual_report=output/'Autobot-relatorio-visual.zip'
                download.value.save_as(visual_report)
                with zipfile.ZipFile(visual_report) as z:
                    r=json.loads(z.read('report.json'))
                    assert r['format']=='autobot.visual.v1' and r['clicks_sent']==1
                page.screenshot(path=str(output/'visual-local.png'),full_page=True)
                app.bundle.profile.session.mode='manutencao'
                app.bundle.profile.healing=[];app.bundle.profile.rest.food_hotkey=None
                app.bundle.profile.emergency.escape_hotkey=None
                app.bundle.profile.safety.startup_delay_s=1
                page.locator('#vFull').check()
                page.locator('#bStart').click()
                page.wait_for_function("document.querySelector('#vStatus').textContent.includes('blocked_profile')")
                assert 'cura' in page.locator('#vCapabilities').inner_text()
                assert 'rotas' in page.locator('#vCapabilities').inner_text()
                assert app.ctrl.state.value=='PAUSADO'
                with page.expect_download() as download:
                    page.locator('#vDownload').click()
                full_report=output/'Autobot-sessao-visual.zip';download.value.save_as(full_report)
                with zipfile.ZipFile(full_report) as z:
                    r=json.loads(z.read('report.json'))
                    assert r['mode']=='autobot_full_controller' and r['result']=='blocked_profile'
                page.screenshot(path=str(output/'visual-session.png'),full_page=True)
                page.locator('#vSource').select_option('tibia_screenshots')
                page.locator('#vDirectory').fill(str(output.resolve()))
                assert page.locator('#vCleanup').is_checked()
                page.locator('#vCleanup').uncheck()
                with page.expect_response(lambda response: response.url.endswith('/api/visual/options') and response.request.method=='POST') as saved:
                    page.locator('#vSourceSave').click()
                assert saved.value.ok
                page.wait_for_function("document.querySelector('#vSourceStatus').textContent.includes('Fonte salva')")
                assert srv.capture_options.source=='tibia_screenshots'
                assert srv.capture_options.cleanup_previous is False
                page.locator('#vCleanup').check()
                with page.expect_response(lambda response: response.url.endswith('/api/visual/options') and response.request.method=='POST') as saved:
                    page.locator('#vSourceSave').click()
                assert saved.value.ok
                page.wait_for_function("document.querySelector('#vSourceStatus').textContent.includes('Fonte salva')")
                assert srv.capture_options.cleanup_previous is True
                page.locator('#vCapture').click()
                page.wait_for_function("document.querySelector('#vStatus').textContent.includes('capture_ready')")
                with page.expect_download() as download:
                    page.locator('#vDownload').click()
                capture_report=output/'Autobot-captura.zip';download.value.save_as(capture_report)
                with zipfile.ZipFile(capture_report) as z:
                    r=json.loads(z.read('report.json'))
                    assert r['mode']=='capture_diagnostic' and r['clicks_sent']==0
                    assert any(n.endswith('.png') for n in z.namelist())
                page.locator('#vGame').select_option('albion')
                assert page.locator('#vSource').input_value()=='windows' and page.locator('#vSource').is_disabled()
                assert page.locator('#vDirectory').is_disabled() and page.locator('#vButton').is_visible()
                assert 'não foram adaptados' in page.locator('#vGameScope').inner_text()
                page.locator('#vButton').select_option('left')
                with page.expect_response(lambda r:r.url.endswith('/api/visual/options') and r.request.method=='POST') as saved:
                    page.locator('#vSourceSave').click()
                assert saved.value.ok and srv.capture_options.game=='albion'
                assert srv.capture_options.source=='windows' and srv.capture_options.movement_button=='left'
                page.reload()
                page.wait_for_function("document.querySelector('#vGame').value==='albion'")
                assert page.locator('#vButton').input_value()=='left'
                assert page.locator('#vFull').is_disabled() and page.locator('#vFull').is_checked()
                page.locator('#bStart').click()
                page.wait_for_function("document.querySelector('#vStatus').textContent.includes('movement_reported')")
                assert visual.status()['mode']=='navigation_test'
                page.screenshot(path=str(output/'albion-navigation-options.png'),full_page=True)
                assert not errors, errors
                print(json.dumps({"ui": "passed", "page_rows": 500, "pagination": True,
                    "export": True, "html_escaped": True, "mobile_no_horizontal_overflow": True,
                    "delayed_capture_s":round(capture_times[0]-queued,2), "capture_cancelled":True, "background_capture":True, "auto_calibration_import":True, "start_countdown_cancel":True, "visual_report_download":True, "full_visual_start_and_blockers":True, "capture_diagnostic_without_model":True, "native_capture_options_saved":True, "js_errors": errors}))
                browser.close()
        finally:
            srv.shutdown()
            app.shutdown()


if __name__ == "__main__":
    main()
