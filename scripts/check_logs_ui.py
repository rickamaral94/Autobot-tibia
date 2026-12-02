"""Verifica painel Albion em simulação, incluindo fluxo de início e exportações."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading
import zipfile
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.app import Application
from autobot.ui.server import PanelServer

def main():
    p=argparse.ArgumentParser();p.add_argument('--output-dir',type=Path,default=Path('ui-artifacts'));a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='albion-ui-') as tmp:
        app=Application(tmp,'sim');server=PanelServer(app);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True);page=browser.new_page(viewport={'width':1440,'height':1050});errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:(errors.append(d.message),d.dismiss()))
                page.goto(server.url);page.wait_for_function("!document.querySelector('#start').disabled")
                assert 'Albion' in page.title();assert 'Américas' not in page.locator('#mode').inner_text() # simulator label is explicit
                assert page.locator('#coverage tr').count()>=18
                page.locator('[data-tab=strategy]').click();page.locator('#activity').select_option('explore');page.locator('#startup_delay_s').fill('5');page.locator('#max_actions').fill('1');page.locator('#home').fill('Swamp Cross');page.locator('#save').click()
                page.wait_for_function("document.querySelector('#toast').textContent.includes('Estratégia salva')")
                assert app.settings.server=='americas' and app.settings.home=='Swamp Cross'
                page.reload();page.wait_for_function("!document.querySelector('#start').disabled")
                assert page.locator('#home').input_value()=='Swamp Cross'
                page.locator('#capture').click();page.wait_for_function("document.querySelector('#state').textContent==='capture_ready'",timeout=20000)
                page.locator('#refreshFrame').click();page.wait_for_function("document.querySelector('#preview').complete && document.querySelector('#preview').naturalWidth>0")
                assert app.agent.actions==0
                page.screenshot(path=str(a.output_dir/'session-capture.png'),full_page=True)
                page.locator('#start').click();page.wait_for_function("document.querySelector('#state').textContent==='finished'",timeout=20000)
                assert app.agent.actions==1
                page.locator('[data-tab=atlas]').click();page.locator('#routeStart').fill('Swamp Cross');page.locator('#routeEnd').fill('Swamp Cross');page.locator('#route').click();page.wait_for_function("document.querySelectorAll('#routeResult li').length===1")
                page.screenshot(path=str(a.output_dir/'atlas.png'),full_page=True)
                page.locator('[data-tab=knowledge]').click();page.locator('#query').fill('T4_MAIN_SWORD');page.locator('#search').click();page.wait_for_function("document.querySelector('#results').textContent.includes('T4_MAIN_SWORD')")
                page.locator('#results tr').first.click();assert 'materials' in page.locator('#record').inner_text()
                page.locator('[data-tab=economy]').click();page.locator('#recipeItem').fill('T4_MAIN_SWORD');page.locator('#recipe').click();page.wait_for_function("document.querySelector('#recipeResult').textContent.includes('T4_METALBAR')")
                page.locator('[data-tab=strategy]').click();page.locator('#activity').select_option('fishing');assert 'planejamento' in page.locator('#activityScope').inner_text()
                page.locator('#activity').select_option('explore')
                app.agent.sale_journal.begin({'item_id':'T3_WOOD','quantity':1,'source_count':2,'unit_price':100,'net_silver':90,'silver_before':1000})
                page.locator('[data-tab=session]').click()
                page.wait_for_function("!document.querySelector('#pendingSale').classList.contains('hide')")
                assert 'T3_WOOD' in page.locator('#pendingSaleData').inner_text()
                page.locator('#acknowledgeSale').click()
                page.wait_for_function("document.querySelector('#pendingSale').classList.contains('hide')")
                assert app.agent.sale_journal.pending is None
                app.agent.event('probe','<img src=x onerror=alert(1)>')
                page.locator('[data-tab=logs]').click();page.wait_for_function("document.querySelector('#logRows').textContent.includes('<img')")
                assert page.locator('#logRows img').count()==0
                with page.expect_download() as download:page.locator('#exportLogs').click()
                export=a.output_dir/'Albion-logs.json';download.value.save_as(export);assert json.loads(export.read_text())['events']
                with page.expect_download() as download:page.locator('#report').click()
                report=a.output_dir/'Albion-report.zip';download.value.save_as(report)
                with zipfile.ZipFile(report) as z:
                    r=json.loads(z.read('report.json'));assert r['format']=='autobot.albion.v1' and r['status']['actions_sent']==1
                page.set_viewport_size({'width':390,'height':844});page.locator('[data-tab=session]').click()
                assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1')
                page.screenshot(path=str(a.output_dir/'mobile.png'),full_page=True)
                assert not errors,errors
                print(json.dumps({'ui':'passed','settings_persisted':True,'capture_without_input':True,'continuous_start':True,'atlas_route':True,'catalogue_search':True,'recipe_plan':True,'unsupported_activity_scope_visible':True,'log_html_escaped':True,'export_and_report':True,'mobile_no_overflow':True,'js_errors':errors}))
                browser.close()
        finally:server.shutdown()
if __name__=='__main__':main()
