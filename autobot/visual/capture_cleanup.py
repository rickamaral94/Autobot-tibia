"""Limpeza somente de PNGs criados nas solicitações do robô e ainda inalterados."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import time


class RollingPrints:
    def __init__(self,folder,state_path=None,enabled=True):
        self.folder=Path(folder).resolve();self.state_path=Path(state_path) if state_path else None
        self.enabled=enabled;self.owned={};self.last=None;self.deleted=0;self.preserved=0;self.error=''
        if enabled and self.state_path and self.state_path.exists():
            try:
                with self.state_path.open('r',encoding='utf-8') as stream:data=json.loads(stream.read(65537))
                if (not isinstance(data,dict) or data.get('version')!=1 or not isinstance(data.get('owned'),dict)
                        or data.get('directory')!=str(self.folder) or len(data['owned'])>32
                        or (data['owned'] and data.get('last') not in data['owned'])):raise ValueError('registro incompatível')
                for name,record in data.get('owned',{}).items():
                    if (not isinstance(name,str) or any(c in name for c in ('/','\\')) or not name.lower().endswith('.png')
                            or not isinstance(record,dict) or not isinstance(record.get('size'),int)
                            or not 0<=record.get('size',-1)<=32*1024*1024
                            or not isinstance(record.get('mtime_ns'),int) or not isinstance(record.get('sha256'),str) or len(record['sha256'])!=64):
                        raise ValueError('registro inválido')
                self.owned=data.get('owned',{});self.last=data.get('last')
            except (OSError,ValueError,TypeError):
                self.owned={};self.last=None;self.error='Registro anterior ilegível; arquivos antigos foram preservados.'

    def _save(self):
        if not self.enabled or self.state_path is None:return
        self.state_path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.state_path.with_suffix('.tmp')
        temp.write_text(json.dumps({'version':1,'directory':str(self.folder),'last':self.last,'owned':self.owned}),encoding='utf-8')
        temp.replace(self.state_path)

    def _matches(self,name,record):
        path=self.folder/name
        try:
            if path.is_symlink() or path.resolve().parent!=self.folder:return False
            s=path.stat()
            if (s.st_size,s.st_mtime_ns)!=(record['size'],record['mtime_ns']):return False
            with path.open('rb') as stream:raw=stream.read(32*1024*1024+1)
            final=path.stat()
            return (len(raw)==record['size'] and (final.st_size,final.st_mtime_ns)==(record['size'],record['mtime_ns'])
                    and hashlib.sha256(raw).hexdigest()==record['sha256'])
        except OSError:return False

    def preflight(self,valid=lambda:True):
        if not self.enabled:return
        for name,record in list(self.owned.items()):
            if not self._matches(name,record):
                self.owned.pop(name,None);self.preserved+=1
                if self.last==name:self.last=None
        self._prune(valid);self._save()

    def _prune(self,valid):
        for name,record in list(self.owned.items()):
            if name==self.last:continue
            for attempt in range(3):
                if not valid():
                    from ..core.commands import InputCancelled
                    raise InputCancelled('limpeza cancelada')
                if not self._matches(name,record):
                    self.owned.pop(name,None);self.preserved+=1;break
                try:
                    (self.folder/name).unlink();self.owned.pop(name,None);self.deleted+=1;self.error='';break
                except OSError as exc:
                    self.error=f'Não foi possível apagar o print anterior do robô: {exc}'
                    if attempt==2:
                        self._save();raise ValueError(self.error+'; nenhuma captura adicional será solicitada até a limpeza funcionar.') from exc
                    time.sleep(.04)

    def remember(self,name,fingerprint,raw,baseline,valid=lambda:True):
        if not self.enabled:return
        # Arquivos que já existiam e não eram nossos nunca ganham posse retroativa.
        if name in baseline and name not in self.owned:return
        self.owned[name]={'size':fingerprint[0],'mtime_ns':fingerprint[1],
                          'sha256':hashlib.sha256(raw).hexdigest()}
        self.last=name
        self._save()  # registrar ambos antes de apagar o anterior; permite retomar após falha
        self._prune(valid);self._save()

    def status(self):
        return {'cleanup_previous':self.enabled,'managed_pngs':len(self.owned),
                'managed_bytes':sum(r['size'] for r in self.owned.values()),'previous_pngs_deleted':self.deleted,
                'changed_files_preserved':self.preserved,'cleanup_error':self.error or None}
