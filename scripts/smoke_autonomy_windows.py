"""Ensaio de ciclo fechado: ancoragem -> hover -> OCR -> clique -> retorno nativo.

Usa uma janela sintética; não comprova uma sessão real do Albion.
"""
from pathlib import Path
import json,sys,tempfile,threading,time,tkinter as tk
import base64,io
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.engine import Agent,FrameSource
from autobot.knowledge import Knowledge
from autobot.session_ops import SessionOps
from autobot.autonomy import Director
from autobot.visual.desktop import WindowDesktop
from autobot.errors import InputCancelled


def main():
    if sys.platform!='win32':raise SystemExit('exige Windows')
    root=tk.Tk();root.title('Albion Online');root.geometry('800x600+100+100')
    canvas=tk.Canvas(root,bg='#25382c',highlightthickness=0);canvas.pack(fill='both',expand=True)
    state={'mounted':False,'clicks':0};results=[];errors=[]
    centers=list(range(200,713,56));y=550;radius=21
    for i,x in enumerate(centers):
        canvas.create_oval(x-radius,y-radius,x+radius,y+radius,outline='#eeeeee',width=3,fill='#373737')
        canvas.create_text(x,y,text='A' if i==0 else str(i),fill='white',font=('Segoe UI',11))
    def tooltip(event):
        canvas.delete('tooltip')
        if (event.x-centers[0])**2+(event.y-y)**2<radius**2:
            canvas.create_rectangle(245,410,510,480,fill='#fafafa',outline='#111111',tags='tooltip')
            canvas.create_text(260,445,anchor='w',text='Dismount' if state['mounted'] else 'Mount',fill='#111111',font=('Segoe UI',24,'bold'),tags='tooltip')
    def click(event):
        if (event.x-centers[0])**2+(event.y-y)**2<radius**2:
            state['mounted']=not state['mounted'];state['clicks']+=1;tooltip(event)
    canvas.bind('<Motion>',tooltip);canvas.bind('<Button-1>',click)
    class NoModel:
        def _generate(self,*args):raise AssertionError('o modelo não deve decidir o controle desta interface')
    source=None;agent=None;scratch=None
    try:
        root.update();root.lift();root.focus_force();root.update()
        scratch=tempfile.TemporaryDirectory(prefix='albion-native-task-')
        tmp=scratch.name
        agent=Agent(tmp,Knowledge());desktop=WindowDesktop();source=FrameSource(desktop,agent.cancel).start()
        ops=SessionOps(agent,NoModel(),desktop,source,agent.cancel);director=Director(agent.settings,agent.knowledge)
        def worker():
            try:
                ops.ensure_mount(True,director);ops.ensure_mount(True,director)
                ops.ensure_mount(False,director)
                agent.cancel.set()
                try:ops.ensure_mount(True,director)
                except InputCancelled:pass
                else:raise AssertionError('cancelamento não bloqueou a tarefa')
                results.append(agent.tasks.dump())
            except BaseException as exc:errors.append(exc)
        thread=threading.Thread(target=worker,daemon=True);thread.start();until=time.monotonic()+120
        while thread.is_alive() and time.monotonic()<until:root.update();time.sleep(.01)
        assert not thread.is_alive(),'tempo esgotado no ensaio nativo'
        if errors:
            print('SYNTHETIC_TASK_STATE',json.dumps(state))
            print('SYNTHETIC_TASK_EVENTS',json.dumps(agent.logs.search(limit=80),ensure_ascii=False))
            if agent.latest is not None:
                im=Image.fromarray(agent.latest.image);im.thumbnail((800,600));buffer=io.BytesIO();im.save(buffer,'PNG')
                print('SYNTHETIC_IMAGE_BASE64::'+base64.b64encode(buffer.getvalue()).decode())
        assert not errors,[str(e) for e in errors]
        assert state['clicks']==2 and state['mounted'] is False,state
        assert results[0]['last_confirmed']['evidence']['mounted'] is False
        print(json.dumps({'native_closed_loop':True,'ring_anchor':True,'dynamic_tooltip_ocr':True,'desired_state_no_repeat':True,'confirmed_transitions':2,'cancel_blocks_input':True,'scope':'synthetic Windows window; actual game session still unvalidated'}))
    finally:
        if agent:agent.cancel.set()
        if source:source.close()
        if agent:agent.logs.close()
        root.destroy()
        if scratch:scratch.cleanup()
if __name__=='__main__':main()
