"""Fonte explicitamente selecionada: Insert no Tibia e PNG novo na pasta escolhida."""
from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import threading
import time

import numpy as np
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, model_validator
from typing import Literal

from ..core.commands import InputCancelled, InputFocusLost
from .capture_geometry import native_mapping
from .capture_cleanup import RollingPrints


class CaptureOptions(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source: Literal['windows', 'tibia_screenshots'] = 'windows'
    directory: str = ''
    cleanup_previous: bool = True
    game: Literal['tibia','albion'] = 'tibia'
    movement_button: Literal['left','right'] = 'right'

    @model_validator(mode='after')
    def compatible_source(self):
        if self.game=='albion' and self.source!='windows':
            raise ValueError('Albion usa captura Windows; Insert e a pasta de prints pertencem ao Tibia')
        return self

    def checked_folder(self):
        raw=self.directory.strip()
        if not raw or len(raw)>1000 or raw.startswith(('\\\\','//')):
            raise ValueError('informe uma pasta local de screenshots do Tibia')
        p=Path(raw)
        if not p.is_absolute() or not p.is_dir():
            raise ValueError('a pasta de screenshots deve existir e ter caminho absoluto')
        return p.resolve()


def default_folder():
    root=os.environ.get('LOCALAPPDATA')
    return str(Path(root)/'Tibia'/'packages'/'Tibia'/'screenshots') if root else ''


class CaptureSignal:
    """DesktopInput verifica foco/cancelamento entre press e release."""
    def __init__(self,valid): self.valid=valid
    def is_set(self): return not self.valid()
    def wait(self,seconds):
        deadline=time.monotonic()+seconds
        while not self.is_set():
            left=deadline-time.monotonic()
            if left<=0:return False
            time.sleep(min(.01,left))
        return True


class NativeScreenshots:
    MAX_FILE_BYTES=32*1024*1024
    MAX_SESSION_BYTES=512*1024*1024
    MIN_FREE_BYTES=512*1024*1024

    def __init__(self,folder,trigger,timeout_s=5,min_interval_s=.2,disk_usage=shutil.disk_usage,state_path=None,cleanup_previous=True):
        self.folder=Path(folder).resolve();self.trigger=trigger
        self.timeout_s=timeout_s;self.min_interval_s=min_interval_s;self.disk_usage=disk_usage
        self.lock=threading.Lock();self.last_request=-1e9
        self.retention=RollingPrints(self.folder,state_path,cleanup_previous)
        self.latency_s=0.;self.requests=0;self.frames=0;self.new_bytes=0;self._sizes={};self.last_file=None;self.recent_files=[]

    def status(self):
        return {'capture_key':'insert','native_capture_requests':self.requests,'native_frames_received':self.frames,
                'new_file_bytes':self.new_bytes,'max_session_bytes':None if self.retention.enabled else self.MAX_SESSION_BYTES,
                'file':self.last_file,'recent_files':list(self.recent_files),'directory':str(self.folder),
                'capture_latency_s':round(self.latency_s,3),'minimum_interval_s':self.min_interval_s,**self.retention.status()}

    def _scan(self):
        out={}
        with os.scandir(self.folder) as entries:
            for index,entry in enumerate(entries):
                if index>=50000:raise ValueError('pasta com mais de 50.000 entradas; escolha uma pasta de screenshots menor')
                if not entry.name.lower().endswith('.png') or not entry.is_file(follow_symlinks=False):continue
                s=entry.stat(follow_symlinks=False)
                out[entry.name]=(s.st_size,s.st_mtime_ns)
        return out

    @staticmethod
    def _check(valid):
        if not valid():raise InputCancelled('captura nativa cancelada ou janela alterada')

    def grab(self,window,valid):
        if not self.lock.acquire(blocking=False):raise ValueError('outra captura nativa está em andamento')
        try:
            self._check(valid)
            if not self.folder.is_dir():raise ValueError('pasta de screenshots não encontrada')
            self.retention.preflight(valid)
            if not self.retention.enabled and self.new_bytes>=self.MAX_SESSION_BYTES:raise ValueError('limite de 512 MB de prints novos nesta sessão atingido; nenhuma tecla adicional enviada')
            if self.disk_usage(self.folder).free<self.MIN_FREE_BYTES:raise ValueError('menos de 512 MB livres no disco; captura nativa suspensa')
            while time.monotonic()-self.last_request<max(self.min_interval_s,min(2.,self.latency_s*1.25)):
                self._check(valid);time.sleep(.025)
            # Nunca aceitar o último PNG existente como se fosse uma captura atual.
            started=time.monotonic();baseline=self._scan()
            self._check(valid)
            self.requests+=1;self.last_request=time.monotonic()
            self.trigger(window,valid)
            deadline=time.monotonic()+self.timeout_s
            previous={};last_change=time.monotonic();last_error='nenhum PNG novo ou atualizado foi recebido'
            while time.monotonic()<deadline:
                self._check(valid)
                current=self._scan()
                self._sizes={n:v for n,v in self._sizes.items() if n in current}
                changed={n:fp for n,fp in current.items() if n not in baseline or baseline[n]!=fp}
                self.recent_files=sorted(changed)[-10:]
                if len(changed)>1:
                    raise ValueError('Mais de um PNG foi gerado ou alterado durante a captura. Desative Keep Backlog e capturas automáticas no Tibia; nenhum quadro será escolhido por adivinhação.')
                if changed!=previous:last_change=time.monotonic()
                for name,fp in changed.items():
                    old=self._sizes.get(name,0)
                    self.new_bytes+=max(0,fp[0]-old);self._sizes[name]=max(old,fp[0])
                if not self.retention.enabled and self.new_bytes>self.MAX_SESSION_BYTES:raise ValueError('limite de 512 MB de prints novos atingido; captura suspensa')
                for name,fp in sorted(changed.items(),key=lambda row:row[1][1],reverse=True):
                    if previous.get(name)!=fp or fp[0]<=0 or time.monotonic()-last_change<.12:continue
                    if fp[0]>self.MAX_FILE_BYTES:raise ValueError('PNG da captura excede 32 MB')
                    path=self.folder/name
                    try:
                        if path.is_symlink() or path.resolve().parent!=self.folder:continue
                        with path.open('rb') as stream:raw=stream.read(self.MAX_FILE_BYTES+1)
                        after=path.stat()
                        if len(raw)>self.MAX_FILE_BYTES or (after.st_size,after.st_mtime_ns)!=fp:continue
                        with Image.open(io.BytesIO(raw)) as im:
                            if im.format!='PNG':raise ValueError('arquivo novo não é um PNG válido')
                            dimensions=im.size
                            im.verify()
                    except (OSError,UnidentifiedImageError,SyntaxError) as exc:
                        last_error='PNG ainda não terminou de ser gravado: '+str(exc);continue
                    self._check(valid)
                    self.last_file=name
                    self.retention.remember(name,fp,raw,baseline,valid)
                    native_mapping(dimensions,window)
                    try:
                        with Image.open(io.BytesIO(raw)) as im:image=np.asarray(im.convert('RGB')).copy()
                    except (OSError,SyntaxError) as exc:
                        last_error='PNG ainda ilegível: '+str(exc);continue
                    self._check(valid)
                    self.latency_s=time.monotonic()-self.last_request
                    self.frames+=1
                    return image,started
                previous=changed
                time.sleep(.04)
            raise ValueError('Insert foi solicitado, mas '+last_error+'. Confira Take Screenshot e a pasta configurada.')
        finally:self.lock.release()
