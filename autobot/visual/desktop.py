"""Captura e cliques limitados à área cliente da janela em foco no Windows."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import platform
import re
from types import SimpleNamespace
import time

import numpy as np

from ..core.commands import InputCancelled, InputFocusLost
from ..io.desktop import DesktopInput
from ..perception.screen import capture_quality, mss_capture


class WaitingForGame(ValueError):
    pass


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
        ('WindowFromPoint',[w.POINT],w.HWND),('GetAncestor',[w.HWND,w.UINT],w.HWND)):
        fn=getattr(u,name);fn.argtypes=args;fn.restype=ret
    if hasattr(u,'SetThreadDpiAwarenessContext'):
        u.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
    return u


def window_info():
    if platform.system()!='Windows':
        raise ValueError('o teste visual de entrada física está disponível no Windows')
    import ctypes
    from ctypes import wintypes as w
    u=_user32()
    if not hasattr(u,'SetThreadDpiAwarenessContext') or not u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
        raise ValueError('Não foi possível ativar coordenadas físicas por monitor; requer Windows 10/11 compatível.')
    hwnd=u.GetForegroundWindow()
    if not hwnd or u.IsIconic(hwnd):raise WaitingForGame('Deixe o Tibia aberto em primeiro plano.')
    text=ctypes.create_unicode_buffer(u.GetWindowTextLengthW(hwnd)+1)
    u.GetWindowTextW(hwnd,text,len(text))
    rect=w.RECT();origin=w.POINT(0,0)
    if not u.GetClientRect(hwnd,ctypes.byref(rect)) or not u.ClientToScreen(hwnd,ctypes.byref(origin)):
        raise WaitingForGame('Não foi possível localizar a área cliente do Tibia.')
    return {'handle':int(hwnd),'title':text.value,'x':origin.x,'y':origin.y,
            'w':rect.right-rect.left,'h':rect.bottom-rect.top}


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


class WindowDesktop:
    def __init__(self,title_regex,parent_ok=lambda:True,info_fn=window_info,capture_factory=mss_capture,input_factory=None,require_character_title=False,point_checker=point_belongs_to_window):
        self.rx=re.compile(title_regex) if title_regex else None
        self.parent_ok=parent_ok
        self.require_character_title=require_character_title
        self.point_checker=point_checker
        self.info_fn=info_fn;self.capture_factory=capture_factory;self.input_factory=input_factory
        self._capture=None;self._geometry=None

    def _window(self):
        if not self.parent_ok():raise InputCancelled('execução cancelada pelo controlador')
        w=self.info_fn()
        if not self.rx or not self.rx.search(w['title']):
            raise WaitingForGame('Aguardando a janela do Tibia configurada em primeiro plano.')
        if self.require_character_title and not re.match(r'(?i)^Tibia\s*-\s*\S',w['title']):
            raise WaitingForGame('Entre no personagem antes do teste visual; telas de login não são coletadas.')
        # A coleta não recebe o navegador nem um desktop inteiro como imagem.
        if w['w']<320 or w['h']<240:raise WaitingForGame('A janela do jogo está pequena ou minimizada.')
        return w

    def capture(self):
        before=self._window()
        geometry=(before['x'],before['y'],before['w'],before['h'])
        if geometry!=self._geometry:
            self._geometry=geometry
            self._capture=self.capture_factory(SimpleNamespace(**{k:before[k] for k in ('x','y','w','h')}))
        image=self._capture()
        after=self._window()
        if after!=before:raise WaitingForGame('A janela mudou durante a captura; aguardando uma nova imagem.')
        if image.shape[:2]!=(before['h'],before['w']):raise ValueError('captura com dimensões diferentes da janela')
        problem=capture_quality(image)
        if problem:raise ValueError(problem)
        return Frame(image,before,time.monotonic())

    def _input(self,frame,x,y,cancel):
        desktop=self
        class Guard:
            def focused(self,**kwargs):
                if cancel.is_set():return False
                try:return desktop._window()==frame.window and desktop.point_checker(frame.window,x,y)
                except (WaitingForGame,InputCancelled):return False
        if cancel.is_set():raise InputCancelled('teste visual cancelado')
        if not Guard().focused():raise InputFocusLost('a janela mudou antes do clique')
        w=frame.window
        # Margens impedem bordas/controles de janela. A IA usa apenas clique esquerdo.
        if not 20<=x<w['w']-20 or not 20<=y<w['h']-20:
            raise ValueError('clique fora da área interna da janela do jogo')
        calibration=SimpleNamespace(resolution=[w['w'],w['h']],capture_region=SimpleNamespace(x=w['x'],y=w['y']))
        backend=DesktopInput(calibration,Guard(),controller_factory=self.input_factory)
        backend.set_cancel_event(cancel)
        return backend

    def click(self,frame,x,y,cancel):
        self._input(frame,x,y,cancel).click(x,y,'left')

    def use(self,frame,x,y,cancel,controls):
        backend=self._input(frame,x,y,cancel)
        backend.calib.input=controls
        backend._use_click(x,y)
