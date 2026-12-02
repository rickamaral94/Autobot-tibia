"""Inicializador portátil do Autobot Albion."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import webbrowser

from . import __version__

def data_directory():
    base=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local')) if sys.platform=='win32' else Path.home()/'.local/share'
    return base/'AutobotAlbion'

def prepare_data(path):
    from .settings import Settings
    path=Path(path);path.mkdir(parents=True,exist_ok=True)
    for name in ('frames','reports'):(path/name).mkdir(exist_ok=True)
    if not (path/'settings.json').exists():Settings().save(path/'settings.json')
    return path

class DesktopService:
    def __init__(self,directory):self.directory=prepare_data(directory);self.app=None;self.server=None;self.thread=None
    def start(self,mode='real'):
        if self.app is not None:raise ValueError('encerre o painel atual antes de abrir outro')
        from .app import Application
        from .ui.server import PanelServer
        app=Application(self.directory,mode);server=PanelServer(app)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        if mode=='real':app.agent.install_hotkey()
        self.app=app;self.server=server;self.thread=thread;return server.url
    def stop(self):
        if self.server:self.server.shutdown()
        self.app=None;self.server=None

def self_test(directory,report):
    from .settings import Settings
    from .knowledge import Knowledge
    from .ui.server import PanelServer
    from .app import Application
    directory=prepare_data(directory);app=Application(directory,'sim');server=PanelServer(app)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    import urllib.request
    try:
        req=urllib.request.Request(server.url+'api/status',headers={'X-Token':server.token})
        with urllib.request.urlopen(req,timeout=10) as r:data=json.load(r)
        assert data['game']=='Albion Online' and data['mode']=='sim' and data['actions_sent']==0
        assert app.knowledge.manifest['counts']['items']>10000
        if sys.platform=='win32':
            import mss,pynput,windows_capture
            import tkinter
            from .ocr import native_self_check
            native_self_check()
        result={'passed':True,'frozen':bool(getattr(sys,'frozen',False)),'version':__version__,'game':'Albion Online','server':app.settings.server,'physical_inputs':0,'counts':app.knowledge.manifest['counts']}
        Path(report).write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');return 0
    finally:server.shutdown()

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--data-dir',type=Path,default=data_directory());p.add_argument('--self-test',action='store_true');p.add_argument('--report',type=Path)
    a=p.parse_args(argv)
    if a.self_test:
        if not a.report:p.error('--report é obrigatório no self-test')
        return self_test(a.data_dir,a.report)
    import tkinter as tk
    from tkinter import ttk,messagebox
    service=DesktopService(a.data_dir);root=tk.Tk();root.title('Autobot Albion — Windows');root.geometry('520x330');root.minsize(440,300)
    frame=ttk.Frame(root,padding=24);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Autobot Albion',font=('Segoe UI',22,'bold')).pack(anchor='w')
    ttk.Label(frame,text=f'v{__version__} · Agente visual local · Américas').pack(anchor='w',pady=(0,16))
    mode=tk.StringVar(value='real');ttk.Radiobutton(frame,text='Albion Online — cliente real',variable=mode,value='real').pack(anchor='w');ttk.Radiobutton(frame,text='Simulador — sem entradas físicas',variable=mode,value='sim').pack(anchor='w')
    state=tk.StringVar(value='Abra o painel e configure a atividade. Iniciar dá 8 s para Alt+Tab.')
    ttk.Label(frame,textvariable=state,wraplength=450).pack(anchor='w',pady=16)
    url=None
    def start():
        nonlocal url
        try:
            if not service.app:url=service.start(mode.get())
            webbrowser.open(url);state.set('Painel aberto. Use Iniciar quando o personagem estiver conectado.')
        except Exception as exc:messagebox.showerror('Autobot Albion',str(exc))
    row=ttk.Frame(frame);row.pack(anchor='w');ttk.Button(row,text='Abrir painel',command=start).pack(side='left',padx=(0,8))
    def stop():service.stop();state.set('Painel encerrado. Nenhuma nova entrada será enviada.')
    ttk.Button(row,text='Encerrar painel',command=stop).pack(side='left',padx=(0,8))
    def open_folder():
        if sys.platform=='win32':os.startfile(str(a.data_dir))
        else:webbrowser.open(a.data_dir.as_uri())
    ttk.Button(row,text='Pasta de dados',command=open_folder).pack(side='left')
    def close():service.stop();root.destroy()
    root.protocol('WM_DELETE_WINDOW',close);root.mainloop();return 0
if __name__=='__main__':raise SystemExit(main())
