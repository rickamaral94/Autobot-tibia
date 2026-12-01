"""Captura atrasada no servidor: funciona mesmo com o navegador em segundo plano."""
from __future__ import annotations

import math
import secrets
import threading
import time

from ..runtime import RuntimeBusy


class CalibrationCapture:
    def __init__(self, capture_fn, delay_s=5):
        self.capture_fn, self.delay_s = capture_fn, delay_s
        self.lock = threading.RLock()
        self.image = None
        self._id = None
        self._state = 'idle'
        self._deadline = 0
        self._cancel = threading.Event()
        self._thread = None
        self._closed = False
        self._metadata = {}
        self._error = None

    def start(self):
        with self.lock:
            if self._closed:
                raise ValueError('painel encerrado')
            if self._thread and self._thread.is_alive():
                raise RuntimeBusy('já existe uma captura em andamento; aguarde ou cancele')
            self._id = secrets.token_urlsafe(16)
            self._state, self._error, self._metadata = 'waiting', None, {}
            self._deadline = time.perf_counter() + self.delay_s
            self._cancel = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._id, self._cancel),
                                            name='autobot-calibration-capture', daemon=True)
            self._thread.start()
            return self.status()

    def _run(self, capture_id, cancel):
        # Reconfere o prazo: um timeout da plataforma não deve antecipar a captura.
        while True:
            remaining = self._deadline-time.perf_counter()
            if remaining <= 0:
                break
            if cancel.wait(remaining):
                return
        with self.lock:
            if cancel.is_set() or capture_id != self._id or self._closed:
                return
            self._state = 'capturing'
        try:
            result = self.capture_fn()
            with self.lock:
                if cancel.is_set() or capture_id != self._id or self._closed:
                    return
                self.image = result['png']
                self._metadata = {'source':'live', **{k:v for k,v in result.items() if k != 'png'}}
                self._state = 'ready'
        except Exception as exc:
            with self.lock:
                if not cancel.is_set() and capture_id == self._id and not self._closed:
                    self._state, self._error = 'failed', str(exc)

    def status(self, capture_id=None):
        with self.lock:
            if capture_id is not None and capture_id != self._id:
                raise ValueError('captura substituída ou inexistente')
            return {'id':self._id, 'state':self._state, 'delay_s':self.delay_s,
                    'remaining_s':min(math.ceil(self.delay_s),max(0,math.ceil(self._deadline-time.perf_counter()))) if self._state=='waiting' else 0,
                    'error':self._error, **self._metadata}

    def cancel(self, capture_id=None):
        with self.lock:
            if capture_id is not None and capture_id != self._id:
                raise ValueError('captura substituída ou inexistente')
            self._cancel.set()
            if self._state in ('waiting','capturing'):
                self._state = 'cancelled'
            return self.status()

    def read_image(self, capture_id=None):
        with self.lock:
            if capture_id is not None and (capture_id != self._id or self._state != 'ready'):
                raise ValueError('captura cancelada, substituída ou ainda pendente')
            return self.image

    def set_image(self, image):
        with self.lock:
            self.cancel()
            if self._id is not None:
                self._state = 'cancelled'
            self._metadata, self._error = {'source':'imported'}, None
            self.image = image

    def close(self):
        with self.lock:
            self._closed = True
            self.cancel()
            thread = self._thread
        if thread:
            thread.join(timeout=.2)
