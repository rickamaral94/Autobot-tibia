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
from ..core.eventlog import redact_text
from .wgc import WgcCapture
from .native_screenshots import NativeScreenshots,CaptureSignal
from .capture_geometry import native_mapping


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
        if isinstance(x,bool) or isinstance(y,bool) or not 0<=x<=1000 or not 0<=y<=1000:
            raise ValueError('coordenadas normalizadas fora de [0,1000]')
        return (min(self.window['w']-1,int(x*self.window['w']/1000)),
                min(self.window['h']-1,int(y*self.window['h']/1000)))


class WindowDesktop:
    def __init__(self,title_regex,parent_ok=lambda:True,info_fn=window_info,capture_factory=mss_capture,input_factory=None,require_character_title=False,point_checker=point_belongs_to_window,wgc_factory=None,native_folder=None,native_state_path=None,cleanup_previous=True,navigation_button='left'):
        if navigation_button not in ('left','right'):raise ValueError('botão de movimento inválido')
        self.navigation_button=navigation_button
        self.rx=re.compile(title_regex) if title_regex else None
        self.parent_ok=parent_ok
        self.require_character_title=require_character_title
        self.point_checker=point_checker
        self.info_fn=info_fn;self.capture_factory=capture_factory;self.input_factory=input_factory
        self._capture=None;self._geometry=None
        self.wgc_factory=wgc_factory or (WgcCapture if platform.system()=='Windows' and capture_factory is mss_capture else None)
        self.last_capture={}
        self.native_source=NativeScreenshots(native_folder,self._take_screenshot,state_path=native_state_path,cleanup_previous=cleanup_previous) if native_folder else None

    def _window(self):
        if not self.parent_ok():raise InputCancelled('execução cancelada pelo controlador')
        w=self.info_fn()
        if not self.rx or not self.rx.search(w['title']):
            raise WaitingForGame('Aguardando a janela do jogo selecionado em primeiro plano.')
        if self.require_character_title and not re.match(r'(?i)^Tibia\s*-\s*\S',w['title']):
            raise WaitingForGame('Entre no personagem antes do teste visual; telas de login não são coletadas.')
        # A coleta não recebe o navegador nem um desktop inteiro como imagem.
        if w['w']<320 or w['h']<240:raise WaitingForGame('A janela do jogo está pequena ou minimizada.')
        return w

    def capture(self):
        before=self._window()
        self.last_capture={'attempts':[],'selected':None}
        geometry=(before['x'],before['y'],before['w'],before['h'])
        def validate(image,native=False):
            if self._window()!=before:raise WaitingForGame('A janela mudou durante a captura; aguardando nova imagem.')
            if native:
                self.last_capture['coordinate_mapping']=native_mapping(image.shape[1::-1],before)
            elif image.shape[:2]!=(before['h'],before['w']):raise ValueError('captura com dimensões diferentes da área cliente')
            sample=image[::max(1,image.shape[0]//90),::max(1,image.shape[1]//160),:3]
            metrics={'black_fraction':round(float((sample.max(axis=2)<12).mean()),4),
                     'mean_brightness':round(float(sample.mean()),2),'resolution':list(image.shape[1::-1])}
            return capture_quality(image),metrics
        if self.native_source is not None:
            try:
                image,started=self.native_source.grab(before,lambda:self._window()==before)
                problem,metrics=validate(image,native=True)
                self.last_capture['attempts'].append({'backend':'tibia_screenshots','ok':not problem,'error':problem,**metrics})
                if problem:raise ValueError(problem)
                self.last_capture['selected']='tibia_screenshots'
                return Frame(image,before,started)
            except (WaitingForGame,InputCancelled,InputFocusLost):raise
            except Exception as exc:
                if not self.last_capture['attempts']:
                    self.last_capture['attempts'].append({'backend':'tibia_screenshots','ok':False,'error':redact_text(exc)})
                raise
            finally:self.last_capture.update(self.native_source.status())
        started=time.monotonic()
        try:
            if geometry!=self._geometry or self._capture is None:
                self._geometry=geometry
                self._capture=self.capture_factory(SimpleNamespace(**{k:before[k] for k in ('x','y','w','h')}))
            image=self._capture()
            problem,metrics=validate(image)
            self.last_capture['attempts'].append({'backend':'mss','ok':not problem,'error':problem,**metrics})
            if not problem:
                self.last_capture['selected']='mss'
                return Frame(image,before,started)
        except (WaitingForGame,InputCancelled):raise
        except Exception as exc:
            self.last_capture['attempts'].append({'backend':'mss','ok':False,'error':redact_text(exc)})
        if self.wgc_factory is None:
            raise ValueError(self.last_capture['attempts'][-1]['error'])
        try:
            def valid():
                return self._window()==before
            image,started=self.wgc_factory().grab(before,valid)
            problem,metrics=validate(image)
            self.last_capture['attempts'].append({'backend':'windows_graphics_capture','ok':not problem,'error':problem,**metrics})
            if not problem:
                self.last_capture['selected']='windows_graphics_capture'
                return Frame(image,before,started)
        except (WaitingForGame,InputCancelled,InputFocusLost):raise
        except Exception as exc:
            self.last_capture['attempts'].append({'backend':'windows_graphics_capture','ok':False,'error':redact_text(exc)})
        raise ValueError('Captura indisponível pelos métodos do Windows: '+
                         '; '.join(row['backend']+': '+str(row.get('error')) for row in self.last_capture['attempts'])+
                         '. O relatório contém o diagnóstico de cada método; nenhuma ação foi enviada.')

    def _take_screenshot(self,window,valid):
        class Guard:
            def focused(self,**kwargs):return valid()
        calibration=SimpleNamespace(input=SimpleNamespace(key_hold_s=.03))
        backend=DesktopInput(calibration,Guard(),controller_factory=self.input_factory)
        backend.set_cancel_event(CaptureSignal(valid))
        backend.press('insert')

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
        # Margens impedem bordas/controles de janela. O botão de navegação é configurado por jogo.
        if not 20<=x<w['w']-20 or not 20<=y<w['h']-20:
            raise ValueError('clique fora da área interna da janela do jogo')
        calibration=SimpleNamespace(resolution=[w['w'],w['h']],capture_region=SimpleNamespace(x=w['x'],y=w['y']))
        backend=DesktopInput(calibration,Guard(),controller_factory=self.input_factory)
        backend.set_cancel_event(cancel)
        return backend

    def click(self,frame,x,y,cancel):
        self._input(frame,x,y,cancel).click(x,y,self.navigation_button)

    def use(self,frame,x,y,cancel,controls):
        backend=self._input(frame,x,y,cancel)
        backend.calib.input=controls
        backend._use_click(x,y)
