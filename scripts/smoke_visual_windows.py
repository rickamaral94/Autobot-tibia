"""Ensaio nativo em janela sintética; não abre o Tibia nem usa modelo de IA."""
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import threading
import time
import tkinter as tk
import tempfile
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.core.commands import InputCancelled, InputFocusLost
from autobot.visual.desktop import WindowDesktop
from autobot.visual.wgc import WgcCapture
import numpy as np


def main():
    if sys.platform!='win32':raise SystemExit('este ensaio exige Windows')
    root=tk.Tk();root.title('Tibia - Autobot Visual Selftest');root.geometry('800x600+100+100')
    canvas=tk.Canvas(root,bg='#607080',highlightthickness=0);canvas.pack(fill='both',expand=True)
    target=canvas.create_rectangle(300,200,500,400,fill='#009050')
    clicks=[]
    def clicked(e):
        clicks.append((e.x,e.y));canvas.itemconfigure(target,fill='#b02020')
    canvas.bind('<Button-1>',clicked)
    try:
        root.update();root.lift();root.focus_force();root.update()
        u=ctypes.WinDLL('user32',use_last_error=True)
        u.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR];u.FindWindowW.restype=wintypes.HWND
        u.SetForegroundWindow.argtypes=[wintypes.HWND];u.SetForegroundWindow.restype=wintypes.BOOL
        hwnd=u.FindWindowW(None,'Tibia - Autobot Visual Selftest');assert hwnd
        u.SetForegroundWindow(hwnd)
        d=WindowDesktop('^Tibia - Autobot Visual Selftest$',require_character_title=True)
        frame=d.capture()
        assert frame.window.get('monitor_scale_percent') is not None,frame.window
        # Forçar a alternativa: comprovar API nativa e recorte na janela sintética.
        wgc=WindowDesktop('^Tibia - Autobot Visual Selftest$',require_character_title=True,
            capture_factory=lambda r:lambda:np.zeros((r.h,r.w,3),np.uint8),wgc_factory=WgcCapture)
        def capture_with_window_pump(reader):
            # Como no produto: captura em worker; a janela alvo mantém seu loop ativo.
            result=[];errors=[]
            def work():
                try:result.append(reader.capture())
                except Exception as exc:errors.append(exc)
            worker=threading.Thread(target=work,daemon=True);worker.start()
            deadline=time.monotonic()+8
            while worker.is_alive() and time.monotonic()<deadline:
                canvas.create_rectangle(5,5,15,15,fill='#405060',tags='pulse')
                root.update();canvas.delete('pulse');time.sleep(.01)
            assert not worker.is_alive(),'worker WGC não encerrou'
            if errors:raise errors[0]
            return result[0]
        wgc_frame=capture_with_window_pump(wgc)
        # Uma segunda captura comprova liberação da primeira sessão nativa.
        second=capture_with_window_pump(wgc)
        assert second.captured_at>wgc_frame.captured_at

        assert wgc.last_capture['selected']=='windows_graphics_capture',wgc.last_capture
        assert wgc_frame.image.shape==(600,800,3),wgc_frame.image.shape
        assert np.max(np.abs(wgc_frame.image[300,400].astype(int)-[0,144,80]))<=3,wgc_frame.image[300,400]

        inserts=[]
        with tempfile.TemporaryDirectory(prefix='autobot-native-capture-') as folder:
            older=Path(folder)/'older.png';Image.new('RGB',(800,600),'red').save(older)
            def screenshot(event):
                inserts.append(True)
                Image.fromarray(d.capture().image).save(Path(folder)/f'new-{len(inserts)}.png')
            root.bind('<Insert>',screenshot)
            native=WindowDesktop('^Tibia - Autobot Visual Selftest$',require_character_title=True,native_folder=folder)
            first_native=capture_with_window_pump(native)
            second_native=capture_with_window_pump(native)
            assert len(inserts)==2 and native.last_capture['native_capture_requests']==2
            assert native.last_capture['selected']=='tibia_screenshots'
            assert second_native.captured_at>first_native.captured_at
            assert np.max(np.abs(first_native.image[300,400].astype(int)-[0,144,80]))<=3
            assert older.exists() and len(list(Path(folder).glob('*.png')))==2
            assert not (Path(folder)/'new-1.png').exists() and (Path(folder)/'new-2.png').exists()
        root.unbind('<Insert>')
        cancel=threading.Event();cancel.set()
        try:d.click(frame,400,300,cancel)
        except InputCancelled:pass
        else:raise AssertionError('cancelamento não bloqueou a entrada')
        assert not clicks
        d.click(frame,frame.window['w']//2,frame.window['h']//2,threading.Event())
        deadline=time.monotonic()+3
        while not clicks and time.monotonic()<deadline:
            root.update();time.sleep(.01)
        assert len(clicks)==1 and abs(clicks[0][0]-400)<=2 and abs(clicks[0][1]-300)<=2,clicks
        root.geometry('820x600+100+100');root.update()
        try:d.click(frame,400,300,threading.Event())
        except InputFocusLost:pass
        else:raise AssertionError('janela redimensionada aceitou clique antigo')
        root.title('Albion Online');root.geometry('800x600+100+100');root.update()
        root.lift();root.focus_force();root.update()
        right_clicks=[]
        canvas.bind('<Button-3>',lambda e:right_clicks.append((e.x,e.y)))
        albion=WindowDesktop(r'(?i)^Albion Online$',navigation_button='right')
        albion_frame=albion.capture()
        albion.click(albion_frame,*albion_frame.client_point(500,500),threading.Event())
        deadline=time.monotonic()+3
        while not right_clicks and time.monotonic()<deadline:
            root.update();time.sleep(.01)
        assert len(right_clicks)==1 and abs(right_clicks[0][0]-400)<=2 and abs(right_clicks[0][1]-300)<=2,right_clicks
        print(json.dumps({'albion_right_click_received':True,'native_client_capture':True,'native_insert_received':len(inserts),'fresh_png_handoff':True,'native_previous_png_deleted':True,'monitor_scale_api':frame.window['monitor_scale_percent'],'native_wgc_capture':True,'wgc_client_crop':True,'actual_click_received':True,
            'clicks':clicks,'cancel_blocks_input':True,'resize_blocks_stale_click':True,
            'scope':'synthetic Windows window, not Tibia gameplay'}))
    finally:root.destroy()


if __name__=='__main__':main()
