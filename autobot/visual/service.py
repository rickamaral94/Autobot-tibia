"""Um teste visual limitado; respostas atrasadas/canceladas nunca geram cliques."""
from __future__ import annotations

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import secrets
import threading
import time
import zipfile

import numpy as np
from PIL import Image
from pydantic import ValidationError

from ..core.commands import InputCancelled, InputFocusLost
from ..core.eventlog import redact, redact_text
from ..runtime import RuntimeBusy
from .. import __version__
from .desktop import WaitingForGame
from .ollama import DEFAULT_MODEL, OllamaClient, image_payload


def scene_distance(a,b):
    if a.shape!=b.shape:return 1.
    left=np.asarray(Image.fromarray(a).resize((96,96)),dtype=np.float32)
    right=np.asarray(Image.fromarray(b).resize((96,96)),dtype=np.float32)
    return float(np.abs(left-right).mean()/255)


class VisualService:
    def __init__(self,desktop_factory,directory,metadata=lambda:{},client_factory=OllamaClient,
                 delay_s=8,settle_s=1,max_age_s=30,max_duration_s=180):
        self.desktop_factory=desktop_factory;self.directory=Path(directory)
        self.metadata=metadata;self.client_factory=client_factory
        self.delay_s=delay_s;self.settle_s=settle_s;self.max_age_s=max_age_s;self.max_duration_s=max_duration_s
        self.lock=threading.RLock();self.cancel=threading.Event()
        self._thread=None;self._closed=False;self._id=None;self._state='idle';self._note=''
        self._full=None;self._mode='navigation_test'
        self._deadline=0.;self._clicks=0;self._report=None;self._decision=None;self._setup={}

    def status(self):
        import math
        with self.lock:
            return {'id':self._id,'state':self._state,'note':self._note,
                    'active':bool(self._thread and self._thread.is_alive()),
                    'remaining_s':max(0,math.ceil(self._deadline-time.monotonic())) if self._state=='countdown' else 0,
                    'clicks':self._clicks,'max_clicks':3 if self._mode=='navigation_test' else None,'has_report':bool(self._report),
                    'mode':self._mode,'capabilities':self._full.rows if self._full else [],
                    'controller':self._full.latest_status if self._full else {},
                    'decision':self._decision,'setup':dict(self._setup)}

    def _update(self,state,note,**values):
        with self.lock:
            self._state,self._note=state,note
            for k,v in values.items():setattr(self,k,v)

    def _can_start(self):
        if self._closed:raise ValueError('painel encerrado')
        if self._thread and self._thread.is_alive():raise RuntimeBusy('uma operação visual/local já está em andamento')

    def check(self,model=DEFAULT_MODEL):
        return self.client_factory(model).check()

    def pull(self,model=DEFAULT_MODEL):
        with self.lock:
            self._can_start();client=self.client_factory(model)
            self.cancel=threading.Event();cancel=self.cancel
            self._update('downloading','Baixando o modelo local pelo Ollama. Isso pode levar alguns minutos.',_setup={})
            def worker():
                try:
                    def progress(row):
                        with self.lock:self._setup=dict(row)
                    client.pull(progress,cancel)
                    if cancel.is_set():self._update('cancelled','Download cancelado no painel; confira o Ollama antes de tentar novamente.')
                    else:
                        ready=client.check()
                        if not ready['model_ready']:raise ValueError('modelo ainda não ficou disponível')
                        self._update('model_ready','Modelo local pronto. Inicie o teste visual quando o jogo selecionado estiver aberto.')
                except Exception as exc:self._update('failed',redact_text(exc))
            self._thread=threading.Thread(target=worker,name='autobot-model-pull',daemon=True)
            self._thread.start();return self.status()

    def start(self,goal,model=DEFAULT_MODEL):
        if not isinstance(goal,str) or not 1<=len(goal.strip())<=500:raise ValueError('descreva um objetivo de navegação de até 500 caracteres')
        with self.lock:
            self._can_start();client=self.client_factory(model);desktop=self.desktop_factory()
            self._full=None;self._mode='navigation_test'
            meta=self.metadata()
            self._id=secrets.token_hex(12);self.cancel=threading.Event()
            self._deadline=time.monotonic()+self.delay_s
            self._update('countdown',f'Teste visual em {self.delay_s:g}s. Use Alt+Tab para o jogo selecionado.',
                         _clicks=0,_report=None,_decision=None)
            self._thread=threading.Thread(target=self._run,
                args=(self._id,self.cancel,client,desktop,goal.strip(),meta),name='autobot-visual-agent',daemon=True)
            self._thread.start();return self.status()

    def _run(self,session,cancel,client,desktop,goal,metadata):
        started=time.monotonic();events=[];images=[];state,note='completed','Teste finalizado.'
        def event(kind,**data):
            events.append({'elapsed_s':round(time.monotonic()-started,3),'kind':kind,**data})
        def capture():
            frame=desktop.capture()
            event('capture',window=frame.window,resolution=list(frame.image.shape[1::-1]))
            return frame
        def image(png):
            images.append(png)
            if len(images)>3:del images[1]
        try:
            if cancel.wait(max(0,self._deadline-time.monotonic())):raise InputCancelled('Teste visual cancelado antes da captura.')
            self._update('checking_model','Verificando o modelo de visão local…')
            check=client.check();event('local_model',details=check)
            if not check.get('model_ready'):raise ValueError('Modelo local ausente. Use Baixar modelo local antes de testar.')
            history=[];failures=0;invalid_responses=0;turns=0;last_blocker=''
            while turns<6 and self._clicks<3 and time.monotonic()-started<self.max_duration_s:
                if cancel.is_set():raise InputCancelled('Teste visual cancelado.')
                try:before=capture()
                except WaitingForGame as exc:
                    self._update('waiting_focus',str(exc))
                    if cancel.wait(.5):raise InputCancelled('Teste visual cancelado.')
                    continue
                png=image_payload(before.image)
                self._update('thinking','A IA local está interpretando a tela. A velocidade depende do seu PC.')
                try:
                    decision=client.decide(png,goal,history)
                except ValidationError as exc:
                    if cancel.is_set():raise InputCancelled('Resposta descartada: o teste foi cancelado.')
                    turns+=1;invalid_responses+=1
                    details=exc.errors(include_input=False,include_context=False,include_url=False)[:8]
                    event('model_response_rejected',errors=details,attempt=invalid_responses)
                    for error in exc.errors():
                        data=error.get('input')
                        if isinstance(data,dict) and data.get('scene')=='playing' and isinstance(data.get('confidence'),(float,int)) and data['confidence']>=.85:
                            image(png);break
                    history.append({'result':'Resposta inválida recusada. click exige scene=playing e target=terrain/minimap; target=none exige wait. Escolha somente destino realmente visível.'})
                    if invalid_responses>=2:
                        state,note='invalid_model_response','A IA retornou uma decisão inválida em duas tentativas; nenhum clique foi enviado por essas respostas. Confira model_response_rejected no relatório.'
                        break
                    self._update('retrying_model','A IA respondeu fora do formato de navegação. Capturando novamente para uma única nova tentativa; nenhum clique enviado.')
                    continue
                turns+=1;invalid_responses=0
                event('decision',data=decision.model_dump(),latency_s=round(time.monotonic()-before.captured_at,3))
                if cancel.is_set():raise InputCancelled('Resposta descartada: o teste foi cancelado.')
                self._update('checking_scene',decision.reason,_decision=decision.model_dump())
                if decision.scene=='playing' and decision.confidence>=.85:image(png)
                if decision.action=='wait' or decision.confidence<.85:
                    history.append({'decision':decision.model_dump(),'result':'wait_or_low_confidence'})
                    if cancel.wait(1):raise InputCancelled('Teste visual cancelado.')
                    continue
                if time.monotonic()-before.captured_at>self.max_age_s:
                    last_blocker='A resposta da IA local demorou mais de 30s e foi descartada; nenhum clique foi enviado por essa decisão.'
                    event('discarded',reason='inference_too_old')
                    history.append({'result':'resposta demorou demais; nenhuma ação enviada'})
                    continue
                if metadata.get('game')=='albion' and decision.target!='terrain':
                    last_blocker='Albion: somente chão livre pode ser usado no teste; destino do minimapa recusado.'
                    event('discarded',reason='albion_requires_terrain')
                    history.append({'result':last_blocker})
                    continue
                fresh=capture()
                distance=scene_distance(before.image,fresh.image)
                if before.window!=fresh.window or distance>.12:
                    last_blocker='A cena mudou antes do clique; decisões antigas foram descartadas.'
                    event('discarded',reason='scene_changed_before_click',distance=distance)
                    history.append({'result':'janela/cena mudou; nenhuma ação enviada'})
                    continue
                x,y=fresh.client_point(decision.x,decision.y)
                if cancel.is_set():raise InputCancelled('Teste visual cancelado.')
                desktop.click(fresh,x,y,cancel)
                with self.lock:self._clicks+=1
                event('click_sent',x=x,y=y,button=getattr(desktop,'navigation_button','left'),target=decision.target)
                self._update('verifying','Clique enviado. Conferindo se o personagem realmente mudou de posição…')
                if cancel.wait(self.settle_s):raise InputCancelled('Teste visual cancelado após o clique.')
                after=capture();after_png=image_payload(after.image);image(after_png)
                if after.window!=fresh.window:raise InputFocusLost('A janela mudou após o clique; teste interrompido.')
                verification=client.verify(png,after_png,decision)
                event('verification',data=verification.model_dump())
                if cancel.is_set():raise InputCancelled('Teste visual cancelado.')
                history.append({'decision':decision.model_dump(),'result':verification.model_dump()})
                if verification.effect=='character_moved' and verification.confidence>=.85:
                    state,note='movement_reported','A IA identificou deslocamento. Confira as imagens no relatório; isso ainda precisa de validação no jogo real.'
                    break
                failures+=1
                if verification.effect=='scene_changed' or failures>=2:
                    state,note='not_confirmed','O deslocamento não foi confirmado; não serão enviados mais cliques.'
                    break
            else:
                state,note='not_confirmed',last_blocker or 'O teste atingiu o limite sem confirmar deslocamento. Veja o relatório.'
        except (InputCancelled,InputFocusLost) as exc:state,note='cancelled',str(exc)
        except Exception as exc:state,note='failed',redact_text(exc)
        finally:
            event('finished',state=state,note=note,clicks=self._clicks)
            report={'format':'autobot.visual.v1','app_version':__version__,'session':session,
                'created_at':datetime.now(timezone.utc).isoformat(),'mode':'local_navigation_test',
                'model':client.model,'goal':goal,'metadata':metadata,'result':state,'note':note,
                'clicks_sent':self._clicks,'events':events,'capture_diagnostics':getattr(desktop,'last_capture',{}),
                'limits':{'max_clicks':3,'max_turns':6,'max_response_age_s':self.max_age_s},
                'verification_note':'Avaliação do modelo; não equivale a validação independente de movimento ou caça.'}
            self._save_report(session,report,images,state,note)

    def _save_report(self,session,report,images,state,note):
        try:
            self.directory.mkdir(parents=True,exist_ok=True)
            output=self.directory/f'visual-{session}.zip';temporary=output.with_suffix('.tmp')
            with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as z:
                z.writestr('report.json',json.dumps(redact(report),ensure_ascii=False,indent=2))
                z.writestr('LEIA-ME.txt','Relatório local do Autobot. Contém observações, comandos, bloqueios e até três imagens da janela do jogo. As leituras da IA precisam ser validadas no jogo real.\n')
                for i,png in enumerate(images[-3:]):z.writestr(f'frame-{i+1}.png',png)
            temporary.replace(output)
            with self.lock:
                self._report=output;self._state=state;self._note=note
        except Exception as exc:self._update('failed','Não foi possível salvar o relatório: '+redact_text(exc))

    def start_session(self,bundle,legacy,parent,goal='',model=DEFAULT_MODEL,legacy_read=None):
        if self.metadata().get('game')=='albion':
            raise ValueError('Albion usa o teste de navegação; controlador de caça do Tibia não adaptado')
        from .bridge import FullSession
        with self.lock:
            self._can_start();client=self.client_factory(model);desktop=self.desktop_factory()
            self._full=FullSession(self,bundle,legacy,parent,legacy_read)
            self._mode='autobot_full_controller';self._id=secrets.token_hex(12)
            self.cancel=threading.Event();self._deadline=time.monotonic()+bundle.profile.safety.startup_delay_s
            self._update('countdown',f'Autobot em {bundle.profile.safety.startup_delay_s:g}s. Use Alt+Tab para o jogo selecionado.',
                         _clicks=0,_report=None,_decision=None)
            self._thread=threading.Thread(target=self._full.run,
                args=(self._id,self.cancel,client,desktop,goal,self.metadata()),
                name='autobot-full-visual',daemon=True)
            self._thread.start();return self.status()

    def start_capture(self,delay_s=8):
        with self.lock:
            self._can_start();desktop=self.desktop_factory()
            self._full=None;self._mode='capture_diagnostic';self._id=secrets.token_hex(12)
            self.cancel=threading.Event();self._deadline=time.monotonic()+delay_s
            self._update('countdown',f'Diagnóstico em {delay_s:g}s. Use Alt+Tab para o jogo selecionado.',
                         _clicks=0,_report=None,_decision=None)
            self._thread=threading.Thread(target=self._run_capture,
                args=(self._id,self.cancel,desktop,self.metadata()),name='autobot-capture-diagnostic',daemon=True)
            self._thread.start();return self.status()

    def _run_capture(self,session,cancel,desktop,metadata):
        images=[];events=[];state,note='failed','Captura não concluída.'
        try:
            if cancel.wait(max(0,self._deadline-time.monotonic())):raise InputCancelled('Diagnóstico cancelado antes da captura.')
            deadline=time.monotonic()+30
            while True:
                if cancel.is_set():raise InputCancelled('Diagnóstico cancelado.')
                self._update('capturing','Capturando pela fonte selecionada. No modo nativo, Insert solicita um print ao Tibia; sem cliques de jogo.')
                try:frame=desktop.capture()
                except WaitingForGame as exc:
                    self._update('waiting_focus',str(exc))
                    if time.monotonic()>=deadline:raise ValueError('Janela do personagem não ficou disponível em 30s.')
                    if cancel.wait(.25):raise InputCancelled('Diagnóstico cancelado.')
                    continue
                if cancel.is_set():raise InputCancelled('Diagnóstico cancelado após a captura.')
                images.append(image_payload(frame.image))
                events.append({'kind':'capture','window':frame.window,'resolution':list(frame.image.shape[1::-1])})
                state,note='capture_ready','A fonte selecionada forneceu uma imagem não preta. Confira a imagem no relatório antes do teste de deslocamento.'
                break
        except (InputCancelled,InputFocusLost) as exc:state,note='cancelled',str(exc)
        except Exception as exc:state,note='failed',redact_text(exc)
        report={'format':'autobot.capture.v1','app_version':__version__,'session':session,
                'created_at':datetime.now(timezone.utc).isoformat(),'mode':'capture_diagnostic',
                'metadata':metadata,'result':state,'note':note,'events':events,'clicks_sent':0,
                'capture_diagnostics':getattr(desktop,'last_capture',{}),
                'verification_note':'Imagem não preta não comprova reconhecimento do jogo ou capacidade de jogar.'}
        self._save_report(session,report,images,state,note)

    def read_report(self,session):
        with self.lock:
            if session!=self._id or self._report is None:raise ValueError('relatório ainda indisponível ou substituído')
            return self._report.read_bytes()

    def stop(self,reason='Teste visual cancelado pelo usuário.'):
        self.cancel.set()
        if self._full:self._full.stop()
        with self.lock:
            if self._thread and self._thread.is_alive():self._note=reason
        return self.status()

    def close(self):
        with self.lock:self._closed=True
        self.stop('Painel encerrado.')
        if self._thread:self._thread.join(.2)
