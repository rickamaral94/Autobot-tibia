import argparse
import json
from pathlib import Path
import sys
import webbrowser
from .desktop import data_directory,prepare_data

def main(argv=None):
    p=argparse.ArgumentParser(description='Autobot Albion — agente visual local')
    sub=p.add_subparsers(dest='cmd',required=True)
    s=sub.add_parser('painel');s.add_argument('--data-dir',type=Path,default=data_directory());s.add_argument('--modo',choices=['real','sim'],default='real');s.add_argument('--sem-navegador',action='store_true')
    sub.add_parser('validar')
    s=sub.add_parser('conhecimento');s.add_argument('--categoria',choices=['items','zones','mobs','guides','abilities'],default='items');s.add_argument('--busca',default='');s.add_argument('--resumo',action='store_true')
    a=p.parse_args(argv)
    if a.cmd=='validar':
        from .settings import Settings
        from .knowledge import Knowledge
        print(json.dumps({'settings':Settings().model_dump(),'knowledge':Knowledge().manifest['counts']},ensure_ascii=False));return 0
    if a.cmd=='conhecimento':
        from .knowledge import Knowledge
        k=Knowledge();print(json.dumps(k.manifest if a.resumo else k.search(a.categoria,a.busca),ensure_ascii=False,indent=2));return 0
    from .app import Application
    from .ui.server import PanelServer
    app=Application(prepare_data(a.data_dir),a.modo);server=PanelServer(app)
    if a.modo=='real':app.agent.install_hotkey()
    print('Painel:',server.url)
    if not a.sem_navegador:webbrowser.open(server.url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:app.shutdown();server.httpd.server_close()
    return 0
if __name__=='__main__':sys.exit(main())
