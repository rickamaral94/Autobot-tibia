from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
import platform
import re
import threading
import time
import numpy as np
from ..errors import InputCancelled, InputFocusLost, WaitingForGame
from .wgc import WgcCapture

@lru_cache(maxsize=1)
def _user32():
    import ctypes
    from ctypes import wintypes as w
    u=ctypes.WinDLL('user32',use_last_error=True)
    for name,args,ret in (
        ('GetForegroundWindow',[],w.HWND),('GetWindowTextLengthW',[w.HWND],ctypes.c_int),
        ('GetWindowTextW',[w.HWND,w.LPWSTR,ctypes.c_int],ctypes.c_int),
        ('GetClientRect',[w.HWND,ctypes.POINTER(w.RECT)],w.BOOL),
        ('ClientToScreen',[w.HWND,ctypes.POINTER(w.POINT)],w.BOOL),('IsIconic',[w.HWND],w.BOOL),
        ('MonitorFromWindow',[w.HWND,w.DWORD],w.HANDLE),
        ('WindowFromPoint',[w.POINT],w.HWND),('GetAncestor',[w.HWND,w.UINT],w.HWND)):
        fn=getattr(u,name);fn.argtypes=args;fn.restype=ret
    if hasattr(u,'SetThreadDpiAwarenessContext'):
        u.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
    return u


@lru_cache(maxsize=1)
def _scale_api():
    import ctypes
    from ctypes import wintypes as w
    shcore=ctypes.WinDLL('shcore',use_last_error=True)
    fn=shcore.GetScaleFactorForMonitor
    fn.argtypes=[w.HANDLE,ctypes.POINTER(ctypes.c_int)];fn.restype=ctypes.c_long
    return fn


def monitor_scale(hwnd):
    import ctypes
    try:
        handle=_user32().MonitorFromWindow(hwnd,2)
        percent=ctypes.c_int()
        if handle and _scale_api()(handle,ctypes.byref(percent))==0 and 100<=percent.value<=500:
            return percent.value
    except (OSError,AttributeError):pass
    return None


def window_info():
    if platform.system()!='Windows':
        raise ValueError('o teste visual de entrada física está disponível no Windows')
    import ctypes
    from ctypes import wintypes as w
    u=_user32()
    if not hasattr(u,'SetThreadDpiAwarenessContext') or not u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
        raise ValueError('Não foi possível ativar coordenadas físicas por monitor; requer Windows 10/11 compatível.')
    hwnd=u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd):raise WaitingForGame('Deixe o jogo selecionado aberto em primeiro plano.')
    text=ctypes.create_unicode_buffer(u.GetWindowTextLengthW(hwnd)+1)
    u.GetWindowTextW(hwnd,text,len(text))
    rect=w.RECT();origin=w.POINT(0,0)
    if not u.GetClientRect(hwnd,ctypes.byref(rect)) or not u.ClientToScreen(hwnd,ctypes.byref(origin)):
        raise WaitingForGame('Não foi possível localizar a área cliente do jogo.')
    return {'handle':int(hwnd),'title':text.value,'x':origin.x,'y':origin.y,
            'w':rect.right-rect.left,'h':rect.bottom-rect.top,
            'monitor_scale_percent':monitor_scale(hwnd)}


def point_belongs_to_window(window,x,y):
    from ctypes import wintypes as w
    u=_user32()
    child=u.WindowFromPoint(w.POINT(window['x']+x,window['y']+y))
    return bool(child) and int(u.GetAncestor(child,2) or 0)==window['handle']


@dataclass
class Frame:
    image: np.ndarray
    window: dict
    captured_at: float
    def client_point(self,x,y):
        if isinstance(x,bool) or isinstance(y,bool) or not 0<=x<=1000 or not 0<=y<=1000:raise ValueError('ponto fora da imagem')
        return min(self.window['w']-1,int(x*self.window['w']/1000)),min(self.window['h']-1,int(y*self.window['h']/1000))


def quality(image):
    if image.dtype!=np.uint8 or image.ndim!=3 or image.shape[2]!=3:raise ValueError('formato de imagem inválido')
    sample=image[::max(1,image.shape[0]//90),::max(1,image.shape[1]//160)]
    if float((sample.max(axis=2)<12).mean())>.995:raise ValueError('captura preta')


class WindowDesktop:
    PATTERN=r'(?i)^Albion Online(?: Client)?$'
    def __init__(self,info_fn=window_info,capture_fn=None,input_factory=None,point_checker=point_belongs_to_window,wgc_factory=None):
        self.info_fn=info_fn;self.capture_fn=capture_fn;self.input_factory=input_factory
        self.point_checker=point_checker;self.wgc_factory=wgc_factory or WgcCapture
        self.last_capture={};self._kb=None;self._mouse=None
    def _window(self):
        w=self.info_fn()
        if not re.fullmatch(self.PATTERN,w['title']):raise WaitingForGame('Aguardando Albion Online em primeiro plano.')
        if w['w']<320 or w['h']<240:raise WaitingForGame('A janela do Albion está pequena ou minimizada.')
        return w
    def capture(self):
        before=self._window();started=time.monotonic();attempts=[];self.last_capture={'attempts':attempts}
        for name in ('mss','windows_graphics_capture'):
            try:
                if name=='mss':
                    if self.capture_fn:image=self.capture_fn(before)
                    else:
                        import mss
                        with mss.mss() as s:image=np.asarray(s.grab({'left':before['x'],'top':before['y'],'width':before['w'],'height':before['h']}))[:,:,[2,1,0]].copy()
                else:
                    image,started=self.wgc_factory().grab(before,lambda:self._window()==before)
                if self._window()!=before:raise InputFocusLost('Janela alterada durante captura.')
                if image.shape[:2]!=(before['h'],before['w']):raise ValueError('dimensões diferentes da área cliente física')
                quality(image);attempts.append({'backend':name,'ok':True});self.last_capture['selected']=name
                return Frame(image,before,started)
            except (WaitingForGame,InputCancelled):raise
            except Exception as exc:attempts.append({'backend':name,'ok':False,'error':str(exc)[:500]})
        raise ValueError('Captura indisponível: '+'; '.join(str(a.get('error')) for a in attempts))
    def _ensure_input(self):
        if self._kb is not None:return
        if self.input_factory:self._kb,self._mouse=self.input_factory()
        else:
            from pynput import keyboard,mouse
            self._kb,self._mouse=keyboard.Controller(),mouse.Controller()
    def _check(self,frame,cancel,x=None,y=None):
        if cancel.is_set():raise InputCancelled('entrada cancelada')
        if self._window()!=frame.window:raise InputFocusLost('janela mudou antes da entrada')
        if x is not None:
            if not 15<=x<frame.window['w']-15 or not 15<=y<frame.window['h']-15:raise ValueError('ponto próximo da borda da janela')
            if not self.point_checker(frame.window,x,y):raise InputFocusLost('outro aplicativo cobre o destino')
    def click(self,frame,x,y,button,cancel):
        if button not in ('left','right'):raise ValueError('botão inválido')
        self._check(frame,cancel,x,y);self._ensure_input()
        self._mouse.position=(frame.window['x']+x,frame.window['y']+y)
        self._check(frame,cancel,x,y)
        if self.input_factory:self._mouse.click(button)
        else:
            from pynput.mouse import Button
            key=getattr(Button,button)
            self._mouse.press(key)
            try:cancel.wait(.025)
            finally:self._mouse.release(key)
    def hover(self,frame,x,y,cancel):
        self._check(frame,cancel,x,y);self._ensure_input()
        self._mouse.position=(frame.window['x']+x,frame.window['y']+y)
        self._check(frame,cancel,x,y)

    def scroll(self,frame,x,y,ticks,cancel):
        if isinstance(ticks,bool) or not isinstance(ticks,int) or not 0<abs(ticks)<=12:raise ValueError('rolagem inválida')
        self._check(frame,cancel,x,y);self._ensure_input()
        self._mouse.position=(frame.window['x']+x,frame.window['y']+y)
        self._check(frame,cancel,x,y);self._mouse.scroll(0,ticks)

    def press(self,frame,key,cancel):
        if key not in {'q','w','e','r','d','f','1','2','space','esc','i'}:raise ValueError('tecla não permitida')
        self._check(frame,cancel);self._ensure_input()
        if key in ('space','esc'):
            if self.input_factory:key='Key.'+key
            else:
                from pynput.keyboard import Key
                key=getattr(Key,key)
        self._kb.press(key)
        try:cancel.wait(.03)
        finally:self._kb.release(key)

    def drag(self,frame,start,end,cancel):
        self._check(frame,cancel,*start);self._check(frame,cancel,*end);self._ensure_input()
        self._mouse.position=(frame.window['x']+start[0],frame.window['y']+start[1])
        if self.input_factory:button='left'
        else:
            from pynput.mouse import Button
            button=Button.left
        self._check(frame,cancel,*start);self._mouse.press(button)
        try:
            for step in range(1,6):
                if cancel.wait(.03):raise InputCancelled('arraste cancelado')
                x=int(start[0]+(end[0]-start[0])*step/5);y=int(start[1]+(end[1]-start[1])*step/5)
                self._check(frame,cancel,x,y);self._mouse.position=(frame.window['x']+x,frame.window['y']+y)
        finally:self._mouse.release(button)
