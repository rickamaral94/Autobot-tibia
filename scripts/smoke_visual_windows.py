"""Mouse, teclado, WGC e cancelamento em janela sintética, sem cliente real."""
from pathlib import Path
import ctypes
from ctypes import wintypes
import json
import sys
import threading
import time
import tkinter as tk
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from autobot.visual.desktop import WindowDesktop
from autobot.visual.wgc import WgcCapture
from autobot.errors import InputCancelled,InputFocusLost

def main():
    if sys.platform!='win32':raise SystemExit('exige Windows')
    root=tk.Tk();root.title('Albion Online');root.geometry('800x600+100+100')
    canvas=tk.Canvas(root,bg='#607080',highlightthickness=0);canvas.pack(fill='both',expand=True);canvas.create_rectangle(300,200,500,400,fill='#009050')
    right=[];left=[];keys=[];wheel=[];canvas.bind('<MouseWheel>',lambda e:wheel.append(e.delta));canvas.bind('<Button-3>',lambda e:right.append((e.x,e.y)));canvas.bind('<Button-1>',lambda e:left.append((e.x,e.y)));root.bind('<KeyPress-q>',lambda e:keys.append('q'))
    try:
        root.update();root.lift();root.focus_force();root.update()
        u=ctypes.WinDLL('user32',use_last_error=True);u.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR];u.FindWindowW.restype=wintypes.HWND;u.SetForegroundWindow.argtypes=[wintypes.HWND];u.SetForegroundWindow(u.FindWindowW(None,'Albion Online'))
        d=WindowDesktop();frame=d.capture();assert frame.window['monitor_scale_percent'] is not None;assert d.last_capture['selected']=='mss',d.last_capture
        fallback=WindowDesktop(capture_fn=lambda w:np.zeros((w['h'],w['w'],3),np.uint8),wgc_factory=WgcCapture)
        results=[];errors=[]
        def work():
            try:results.append(fallback.capture())
            except Exception as exc:errors.append(exc)
        t=threading.Thread(target=work,daemon=True);t.start();end=time.monotonic()+8
        while t.is_alive() and time.monotonic()<end:root.update();time.sleep(.01)
        assert not t.is_alive() and not errors,errors
        assert fallback.last_capture['selected']=='windows_graphics_capture'
        assert np.max(np.abs(results[0].image[300,400].astype(int)-[0,144,80]))<=3
        cancel=threading.Event();cancel.set()
        try:d.click(frame,400,300,'right',cancel)
        except InputCancelled:pass
        else:raise AssertionError('cancelamento não bloqueou entrada')
        assert not right
        d.hover(frame,400,300,threading.Event());root.update();assert not right and not left
        d.click(frame,400,300,'right',threading.Event());d.click(frame,400,300,'left',threading.Event());d.press(frame,'q',threading.Event())
        end=time.monotonic()+2
        while (not right or not left or not keys) and time.monotonic()<end:root.update();time.sleep(.01)
        assert right==[(400,300)] and left==[(400,300)] and keys==['q'],(right,left,keys)
        d.scroll(frame,400,300,-1,threading.Event());root.update()
        assert wheel and wheel[-1]<0,wheel
        root.geometry('820x600+100+100');root.update()
        try:d.click(frame,400,300,'right',threading.Event())
        except InputFocusLost:pass
        else:raise AssertionError('resize não invalidou quadro')
        print(json.dumps({'scroll_received':True,'hover_without_click':True,'mss_client_capture':True,'wgc_fallback':True,'left_click_received':True,'right_click_received':True,'ability_key_received':True,'cancel_blocks_input':True,'resize_blocks_input':True,'scope':'synthetic window, not actual Albion gameplay'}))
    finally:root.destroy()
if __name__=='__main__':main()
