"""Captura HWND via Windows.Graphics.Capture; não altera o processo do jogo."""
from __future__ import annotations

import ctypes
import threading
import time
import numpy as np

from ..core.commands import InputCancelled, InputFocusLost

_NATIVE_SLOT = threading.Lock()


def window_bounds(hwnd):
    from ctypes import wintypes as w
    dwm = ctypes.WinDLL('dwmapi', use_last_error=True)
    fn = dwm.DwmGetWindowAttribute
    fn.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    fn.restype = ctypes.c_long
    rect = w.RECT()
    if fn(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        raise ValueError('Windows não informou os limites DWM da janela')
    return (rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top)


def crop_client(bgra, window, bounds):
    """Sem redimensionamento estimado: aceitar somente geometria verificável."""
    a = np.asarray(bgra)
    if a.dtype != np.uint8 or a.ndim != 3 or a.shape[2] != 4:
        raise ValueError('formato WGC inválido; esperado BGRA uint8')
    bx, by, bw, bh = bounds
    if a.shape[:2] != (bh, bw):
        raise ValueError(f'quadro WGC {a.shape[:2]} não corresponde ao DWM {(bh,bw)}')
    x, y = window['x']-bx, window['y']-by
    if not (0 <= x and 0 <= y and x+window['w'] <= bw and y+window['h'] <= bh):
        raise ValueError('área cliente fora do quadro WGC')
    return a[y:y+window['h'], x:x+window['w'], [2,1,0]].copy()


class WgcCapture:
    def __init__(self, engine_factory=None, bounds_fn=window_bounds, timeout_s=3):
        self.engine_factory, self.bounds_fn, self.timeout_s = engine_factory, bounds_fn, timeout_s

    def grab(self, window, valid=lambda: True):
        if not _NATIVE_SLOT.acquire(blocking=False):
            raise ValueError('a captura Windows anterior ainda está sendo encerrada; tente novamente após finalizar')
        control = None
        finished = threading.Event()
        try:
            if not valid(): raise InputCancelled('captura cancelada antes de iniciar WGC')
            factory = self.engine_factory
            if factory is None:
                from windows_capture import WindowsCapture
                factory = WindowsCapture
            bounds = self.bounds_fn(window['handle'])
            started = time.monotonic()
            engine = factory(window_hwnd=window['handle'], window_name=None,
                             monitor_index=None, cursor_capture=False, draw_border=None)
            ready = threading.Event(); closed = threading.Event()
            result = {}; last_error = []
            @engine.event
            def on_frame_arrived(frame, capture_control):
                try:
                    if finished.is_set() or not valid():
                        closed.set(); capture_control.stop(); return
                    # O buffer nativo só existe durante o callback. Copiar o recorte.
                    image = crop_client(frame.frame_buffer, window, bounds)
                    result['image'] = image
                    ready.set()
                    capture_control.stop()
                except Exception as exc:
                    # O primeiro quadro pode ter o tamanho antigo após mudança de escala.
                    last_error[:] = [str(exc)]
            @engine.event
            def on_closed(): closed.set()
            control = engine.start_free_threaded()
            deadline = started+self.timeout_s
            while not ready.wait(.025):
                if not valid(): raise InputCancelled('captura WGC cancelada ou janela sem foco')
                if closed.is_set(): raise ValueError('Windows encerrou a captura sem fornecer um quadro válido')
                if time.monotonic() >= deadline:
                    raise ValueError('Windows não entregou quadro WGC em 3s'+(': '+last_error[-1] if last_error else ''))
            if not valid(): raise InputFocusLost('janela mudou durante a captura WGC')
            # Limite inferior conservador: não renovar a idade de um quadro em cache.
            return result['image'], started
        finally:
            finished.set()
            if control is None:
                _NATIVE_SLOT.release()
            else:
                def retire():
                    try:
                        control.stop()
                    except Exception as exc:
                        self.shutdown_error = str(exc)
                    finally:
                        # Se o driver não encerrou, não criar sessões nativas adicionais.
                        try: stopped = control.is_finished()
                        except Exception: stopped = False
                        if stopped: _NATIVE_SLOT.release()
                thread = threading.Thread(target=retire, name='autobot-wgc-close', daemon=True)
                thread.start(); thread.join(.5)
