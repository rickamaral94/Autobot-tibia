from __future__ import annotations
from collections import deque
from dataclasses import replace
import json
from pathlib import Path
import re
import secrets
import threading
import time
import zipfile
from pydantic import ValidationError
from .errors import InputCancelled,InputFocusLost,WaitingForGame
from .llm import OllamaClient,image_payload
from .logs import EventStore
from .models import Decision
from .contracts import GroundingRejected
from .policy import Policy,MutationJournal
from .settings import Settings,EXECUTABLE
from .vision import HealthGuard,distance,crop
from .recovery import Recovery
from .visual.desktop import WindowDesktop
from . import __version__
from .autonomy import Director,Inventory,resource_gains
from .session_ops import SessionOps,minimap_hint
from .market_ops import MarketRunner
from .tasks import TaskRuntime,RecoverableTask
from .navigation import ZoneTracker

class FrameSource:
    """Único produtor de quadros. Nenhuma captura usa teclado ou grava arquivos."""
    def __init__(self,desktop,cancel,on_frame=lambda f:None,interval=.2):
        self.desktop=desktop;self.cancel=cancel;self.on_frame=on_frame;self.interval=interval
        self.lock=threading.RLock();self.frame=None;self.seq=0;self.error=None;self.local_stop=threading.Event()
        self.thread=threading.Thread(target=self._run,daemon=True,name='albion-capture')
    def _run(self):
        while not self.cancel.is_set() and not self.local_stop.is_set():
            began=time.monotonic()
            try:
                frame=self.desktop.capture()
                self.on_frame(frame)
                with self.lock:self.frame=frame;self.seq+=1;self.error=None
            except Exception as exc:
                with self.lock:self.frame=None;self.error=exc
            self.local_stop.wait(max(.02,self.interval-(time.monotonic()-began)))
    def start(self):self.thread.start();return self
    def get(self,after=None,timeout=4):
        until=time.monotonic()+timeout;error=None
        while time.monotonic()<until:
            if self.cancel.is_set():raise InputCancelled('sessão cancelada')
            with self.lock:
                if self.frame is not None and (after is None or self.seq>after) and time.monotonic()-self.frame.captured_at<1.5:return self.frame,self.seq
                error=self.error
            if isinstance(error,WaitingForGame):raise error
            if isinstance(error,InputFocusLost):raise error
            if self.cancel.wait(.025):raise InputCancelled('sessão cancelada')
        raise ValueError('nenhum quadro recente recebido do Albion'+(': '+str(error)[:500] if error else ''))
    def close(self):self.local_stop.set();self.thread.join(.3)

class Agent:
    def __init__(self,directory,knowledge,settings=None,desktop_factory=WindowDesktop,client_factory=OllamaClient):
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.knowledge=knowledge;self.settings=settings or Settings();self.desktop_factory=desktop_factory;self.client_factory=client_factory
        self.logs=EventStore(self.directory/'events.sqlite3');self.journal=MutationJournal(self.directory/'operation.json')
        from .autonomy import SaleJournal
        self.sale_journal=SaleJournal(self.directory/'sale-pending.json')
        self.lock=threading.RLock();self.input_lock=threading.Lock();self.health_lock=threading.Lock()
        self.cancel=threading.Event();self.thread=None;self.listener=None;self.closed=False
        self.session='';self.state='idle';self.note='Pronto para iniciar no Albion Online.';self.deadline=0;self.business_deadline=float('inf')
        self.actions=0;self.decisions=0;self.confirmed=0;self.latest=None;self.last_decision=None;self.report=None;self.latency=0;self.phase='work';self.auto_home='';self.work_area=''
        self.guard=HealthGuard();self.hp=None;self.last_heal=-1e9;self.heal_armed=False;self.interventions=0;self.emergency=False
        self.recovery=Recovery();self.tasks=TaskRuntime();self.zone_tracker=ZoneTracker(self.knowledge);self.business_confirmed=0;self.director=None;self.business=None;self.market_runner=None;self.critical={};self.mount_proof_at=0;self.mount_proof=None;self.nav_hint_cache=None;self.monitor=None;self.progress={};self._images=deque(maxlen=3);self.hotkey_ready=False
    def install_hotkey(self):
        try:
            from pynput.keyboard import Listener,Key
            def press(key):
                if key==Key.f12:self.stop('Parada de emergência pelo F12.',True)
            self.listener=Listener(on_press=press);self.listener.start();self.hotkey_ready=True
        except Exception:self.hotkey_ready=False
    def status(self):
        with self.lock:
            return {'version':__version__,'game':'Albion Online','server':self.settings.server,'state':self.state,'note':self.note,
                'active':bool(self.thread and self.thread.is_alive()),'session':self.session,
                'remaining_s':max(0,int(self.deadline-time.monotonic()+.999)) if self.state=='countdown' else 0,
                'task':self.tasks.dump(),'business_confirmed':self.business_confirmed,'director':self.director.context() if self.director else None,'critical':self.critical,'recovery_attempts':self.recovery.failures,'actions_sent':self.actions,'decisions':self.decisions,'results_reported_by_model':self.confirmed,
                'hp_fast':self.hp,'health_guard_ready':self.guard.armed,'health_guard_source':getattr(self.guard,'source',None),'health_guard_region':self.guard.box.model_dump() if self.guard.box else None,'inference_s':round(self.latency,2),
                'decision':self.last_decision,'pending_operation':self.journal.pending,'pending_sale':self.sale_journal.pending,'has_report':bool(self.report),
                'hotkey_ready':self.hotkey_ready,'progress':self.progress,'phase':self.phase,'home':self.auto_home or self.settings.home,'work_area':self.work_area or self.settings.destination}
    def _state(self,state,note):
        with self.lock:self.state=state;self.note=str(note)[:1500]
    def event(self,kind,note='',**data):self.logs.emit(self.session,kind,note,**data)
    def _idle(self):
        if self.closed:raise ValueError('aplicativo encerrado')
        if self.thread and self.thread.is_alive():raise ValueError('aguarde o encerramento da operação anterior; respostas canceladas não geram entradas')
    def configure(self,settings):
        with self.lock:self._idle();settings.save(self.directory/'settings.json');self.settings=settings
    def start(self,mode='continuous'):
        if mode not in ('continuous','test','capture'):raise ValueError('modo inválido')
        with self.lock:
            self._idle();cfg=self.settings.model_copy(deep=True)
            if mode=='test':cfg.activity='explore';cfg.max_actions=3;cfg.max_minutes=3;cfg.objective='Dar um pequeno passo em chão livre visível, longe do corpo do personagem e da interface. Não coletar nem combater neste teste.'
            if mode!='capture' and not cfg.observe_only:
                if self.journal.pending:raise ValueError('operação de inventário pendente: confira o registro antes de iniciar outra sessão')
                if cfg.activity not in EXECUTABLE:raise ValueError('atividade disponível para consulta e planejamento; execução específica ainda não habilitada. Use observação para analisar a tela.')
            self.session=secrets.token_hex(12);self.cancel=threading.Event();self.emergency=False;self.actions=0;self.decisions=0;self.confirmed=0
            self.tasks=TaskRuntime();self.zone_tracker=ZoneTracker(self.knowledge);self.business_confirmed=0;self.director=None;self.business=None;self.market_runner=None;self.critical={};self.mount_proof_at=0;self.mount_proof=None;self.nav_hint_cache=None;self.recovery=Recovery();self.latest=None;self.last_decision=None;self.report=None;self._images.clear();self.guard=HealthGuard();self.hp=None;self.heal_armed=False;self.interventions=0;self.phase='work';self.auto_home=cfg.home;self.work_area=cfg.destination
            self.deadline=time.monotonic()+cfg.startup_delay_s;self._state('countdown','Use Alt+Tab para deixar Albion Online em primeiro plano.')
            self.thread=threading.Thread(target=self._run,args=(mode,cfg,self.cancel),daemon=True,name='albion-agent');self.thread.start()
            return self.status()
    def stop(self,reason='Sessão interrompida pelo usuário.',emergency=False):
        self.cancel.set()
        with self.lock:
            self.emergency=self.emergency or emergency;self.state='emergency' if self.emergency else 'stopped';self.note=reason
        if self.session:self.event('stop',reason,emergency=emergency)
        return self.status()
    def pull(self):
        with self.lock:
            self._idle();self.cancel=threading.Event();cancel=self.cancel;client=self.client_factory(self.settings.model)
            self._state('downloading','Baixando modelo de visão pelo Ollama local.')
            def worker():
                try:
                    client.pull(lambda p:setattr(self,'progress',p),cancel)
                    self._state('stopped' if cancel.is_set() else 'ready','Download interrompido.' if cancel.is_set() else 'Modelo local disponível.')
                except Exception as exc:self._state('failed',str(exc))
            self.thread=threading.Thread(target=worker,daemon=True);self.thread.start();return self.status()
    def _monitor_frame(self,frame,desktop,cfg,cancel):
        if cancel.is_set():return
        if self.director:self.recovery.feed(frame)
        with self.health_lock:value=self.guard.read(frame)
        self.hp=value
        if value is None:return
        if value<cfg.retreat_hp and cfg.heal_key and self.heal_armed and time.monotonic()-self.last_heal>=cfg.heal_cooldown_s:
            with self.input_lock:
                if cancel.is_set() or time.monotonic()-self.last_heal<cfg.heal_cooldown_s:return
                desktop.press(frame,cfg.heal_key,cancel)
                self.last_heal=time.monotonic();self.interventions+=1
                self.event('heal_sent','Atalho de cura configurado acionado pela leitura rápida de vida.',key=cfg.heal_key,hp=value)
        if value<cfg.critical_hp and time.monotonic()-self.last_heal>2:
            self.event('critical_health','Vida crítica; execução interrompida.',hp=value);self.stop('Vida crítica. Confira o personagem antes de retomar.',True)
    def _keep_frame(self,frame):
        png=image_payload(frame.image);self._images.append(png)
        folder=self.directory/'frames';folder.mkdir(exist_ok=True)
        temp=folder/'latest.tmp';temp.write_bytes(png);temp.replace(folder/'latest.png')
        self.latest=frame;return png
    def _run(self,mode,cfg,cancel):
        desktop=None;source=None;client=None;history=[];began=time.monotonic();invalid=0;blocked=0;last_zone=None
        try:
            self.event('session_started','Nova sessão Albion.',mode=mode,settings=cfg.model_dump())
            if cancel.wait(max(0,self.deadline-time.monotonic())):raise InputCancelled('cancelado durante a contagem')
            began=time.monotonic();self.business_deadline=began+cfg.max_minutes*60
            desktop=self.desktop_factory();self._state('capturing','Localizando a janela do Albion.')
            source=FrameSource(desktop,cancel,lambda f:self._monitor_frame(f,desktop,cfg,cancel)).start();self.monitor=source
            client=None if mode=='capture' else self.client_factory(cfg.model)
            if client:
                self._state('checking_model','Verificando o modelo de visão local.')
                if not client.check().get('ready'):raise ValueError('Modelo local ausente. Use Baixar modelo no painel.')
            if mode=='continuous' and cfg.manage_session and not cfg.observe_only and cfg.activity in ('mixed','gather','pve','dungeon') and isinstance(client,OllamaClient):
                while not cancel.is_set():
                    try:source.get();break
                    except WaitingForGame as exc:
                        self._state('waiting_focus',str(exc))
                        if cancel.wait(.4):raise InputCancelled('avaliação cancelada')
                self.director=Director(cfg,self.knowledge);self.recovery=Recovery(require_motion=True);self.business=SessionOps(self,client,desktop,source,cancel)
                survey=self.business.survey();last_zone=survey['zone'];self.director.load(survey['critical']);self.zone_tracker.observe(last_zone,native=True)
                # Escolhe o objetivo com a evidência disponível ANTES de qualquer montaria.
                initial=Inventory(complete=False,load_percent=survey['critical'].get('load_percent'))
                goal=self.director.assess(initial,last_zone,survey['hp']);self.phase=goal.phase
                if goal.purpose in ('sell','recover'):self.auto_home=goal.destination or self.auto_home
                self.event('goal_selected',goal.reason,goal=goal.dump())
                if goal.phase not in ('returning','market','recover'):
                    self._refresh_inventory_goal(last_zone,survey['hp'])
                self.market_runner=MarketRunner(self.business,self.director,self.sale_journal)
                if not self.market_runner.reconcile_inventory(self.director.inventory):raise ValueError('Venda anterior sem retorno confirmado. Confira quantidade e prata no jogo; o registro está no painel e não será reenviado.')
            while not cancel.is_set() and time.monotonic()-began<cfg.max_minutes*60 and self.actions<cfg.max_actions:
                try:before,seq=source.get()
                except WaitingForGame as exc:
                    self._state('waiting_focus',str(exc))
                    if cancel.wait(.4):raise InputCancelled('sessão cancelada')
                    continue
                png=self._keep_frame(before)
                if mode=='capture':self._state('capture_ready','Imagem do Albion capturada. Confira a prévia ou o relatório.');break
                if self.director:
                    try:
                        handled,last_zone=self._managed_step(last_zone,cancel)
                        if handled:continue
                    except RecoverableTask as exc:
                        self.event('task_recovery',str(exc),task=exc.task)
                        self._state('recovering_task',str(exc))
                        if not self.tasks.retry(exc.task,str(exc)):
                            raise ValueError('Recuperação esgotada em '+exc.task+': '+str(exc)) from exc
                        if cancel.wait(.5):raise InputCancelled('recuperação cancelada')
                        continue
                self._state('thinking','Lendo a tela e escolhendo a próxima ação. A latência depende do modelo e do PC.')
                outcome=self.recovery.observe(before)
                if outcome:
                    self.event('action_unconfirmed' if outcome['result']=='unconfirmed' else 'world_observation','Sem progresso observável; procurando outro destino.' if outcome['result']=='unconfirmed' else 'Comparação visual após a entrada.',**outcome)
                    if self.director and outcome.get('evidence'):self.tasks.confirmed('navigation','Deslocamento do cenário confirmado em múltiplas regiões.',**outcome['evidence'])
                    if outcome['result']=='unconfirmed':history.append({'result':'A entrada anterior não teve progresso observável. Evitar esse ponto e procurar outro chão confirmado.'})
                    if self.recovery.failures>=5:raise ValueError('Cinco tentativas sem progresso observável, incluindo destinos alternativos. Confira foco, controles e caminho no relatório.')
                effective=self._effective_settings(cfg,last_zone,history)
                context=self.knowledge.context(effective,last_zone);context['pending_operation']=self.journal.pending;context['session_phase']=self.phase;context['recovery']=self.recovery.context()
                if self.director:
                    context['director']={**self.director.context(),'desired_mount':self.director.desired_mount(),'mount_managed':True}
                    if self.director.goal.phase in ('returning','outbound'):
                        route=self.director.goal.route
                        context['route']=[{'id':self.knowledge.resolve_zone(name)['id'],'name':name} for name in route]
                        context.pop('next_exit',None)
                        if len(route)>1:
                            current=self.knowledge.resolve_zone(route[0]);nxt=self.knowledge.resolve_zone(route[1])
                            edge=next(e for e in current['exits'] if e['to']==nxt['id'] and not e['restricted'])
                            context['next_exit']={'zone':nxt['name'],'static_position':edge.get('pos'),'instruction':'aproximar a saída nomeada e conferir o destino antes de atravessar'}
                    target=context.get('next_exit',{}).get('zone') if self.director.goal.phase in ('returning','outbound') else 'Mercado' if self.director.goal.phase=='market' else None
                    if target:
                        cache=self.nav_hint_cache;key=(last_zone,target,str(before.window))
                        if cache and cache[0]==key and time.monotonic()-cache[1]<12:hint=cache[2]
                        else:
                            try:hint=minimap_hint(self.business,target)
                            except (InputCancelled,InputFocusLost,WaitingForGame):raise
                            except ValueError as exc:self.event('navigation_hint_unavailable',str(exc));hint=None
                            self.nav_hint_cache=(key,time.monotonic(),hint)

                        if hint:context['navigation_hint']=hint
                        before,seq=source.get();png=self._keep_frame(before)

                intervention=self.interventions;start_read=time.monotonic()
                def stage_note(stage):
                    if not cancel.is_set():self._state('reading_scene' if stage in ('scene','status') else 'checking_target','Lendo personagem, vida e região…' if stage=='scene' else 'Lendo montaria, painéis e habilidades…' if stage=='status' else 'Conferindo se o destino está livre…' if stage=='verify_ground' else 'Conferindo o objeto e o tier do destino…' if stage in ('verify_target','verify_resource') else 'Localizando o destino da próxima ação…')
                def inspect_target(plan):
                    current,cseq=source.get(after=seq)
                    from .models import Rect
                    box=Rect(x=plan.box_left,y=plan.box_top,w=plan.box_width,h=plan.box_height)
                    if current.window!=before.window or time.monotonic()-before.captured_at>45 or distance(before.image,current.image)>.12 or distance(crop(before.image,box),crop(current.image,box))>.16:raise GroundingRejected('O alvo mudou antes da inspeção visual.')
                    self._state('inspecting_target','Conferindo o rótulo do recurso, sem clicar…')
                    with self.input_lock:desktop.hover(current,*current.client_point(plan.click_x,plan.click_y),cancel)
                    if cancel.wait(.7):raise InputCancelled('inspeção cancelada')
                    inspected,_=source.get(after=cseq);self._keep_frame(inspected)
                    self.event('target_inspected','Ponteiro posicionado para ler o recurso; nenhum clique enviado.',x=plan.click_x,y=plan.click_y)
                    return inspected
                if self.director:
                    def critical_probe(image):return self._read_critical(image)
                    def mount_probe(plan):
                        frame=inspect_target(plan);self.director.last_mount_box=__import__('autobot.models',fromlist=['Rect']).Rect(x=max(1,plan.click_x-5),y=max(1,plan.click_y-5),w=10,h=10)
                        return self._read_critical(frame.image,force=True).get('mounted')
                    def exit_probe(plan,name):
                        old=self.business.ui_text(before);frame=inspect_target(plan);text=self.business.ui_text(frame)
                        from .ocr import normal
                        from .models import Rect
                        box=Rect(x=plan.box_left,y=plan.box_top,w=plan.box_width,h=plan.box_height)
                        inside=self.business.read_box(frame,box)
                        return normal(name) in normal(inside) or normal(name) in normal(text) and normal(name) not in normal(old)
                    def native_resource_probe(frame,plan):
                        from .resource_identity import NamedResource
                        from .models import Rect
                        box=Rect(x=max(0,plan.click_x-220),y=max(0,plan.click_y-180),w=min(440,1000-max(0,plan.click_x-220)),h=min(300,1000-max(0,plan.click_y-180)))
                        return NamedResource(self.knowledge).resolve(self.business.read_box(frame,box))
                    client.zone_probe=self.business.read_zone
                    client.native_resource_probe=native_resource_probe
                    client.exit_probe=exit_probe
                    client.critical_probe=critical_probe;client.mount_probe=mount_probe
                client.inspect_target=inspect_target
                client.on_stage=stage_note
                try:d=client.decide(png,effective,context,history,before.image,cancel)
                except (ValidationError,GroundingRejected) as exc:
                    if cancel.is_set():raise InputCancelled('resposta cancelada')
                    invalid+=1;self.event('model_response_rejected','Resposta inválida; nenhuma entrada enviada.',errors=exc.errors(include_input=False,include_context=False,include_url=False)[:8] if isinstance(exc,ValidationError) else [{'msg':str(exc)}],model_steps=getattr(client,'last_trace',[]))
                    history.append({'result':'Resposta inválida. Uma ação exige cena playing, target compatível, caixa do destino e coordenadas dentro dela; dúvida exige wait.'})
                    if invalid>=2:raise ValueError('A IA não forneceu uma ação válida em duas leituras. '+(str(exc) if isinstance(exc,GroundingRejected) else 'Campos obrigatórios de observação/destino não foram preenchidos. Confira as etapas no relatório.'))
                    continue
                inspected=getattr(client,'inspection_frame',None)
                if inspected is not None:
                    # Mantém a idade da leitura original; só troca a imagem pela inspeção feita sem clique.
                    before=replace(before,image=inspected.image)
                self.latency=time.monotonic()-start_read
                if cancel.is_set():raise InputCancelled('resposta descartada após cancelamento')
                invalid=0;self.decisions+=1;self.last_decision=d.model_dump()
                previous_zone=last_zone
                if self.director:
                    native=getattr(self.business,'last_native_zone',None)==d.zone
                    last_zone=self.zone_tracker.observe(d.zone,native=native) or last_zone
                    if d.zone and last_zone!=d.zone:
                        self.tasks.stage('navigation','observing','Conferindo mudança de região em outra leitura.',candidate=d.zone)
                        continue
                    if previous_zone and previous_zone!=last_zone:self.tasks.confirmed('navigation','Nova região confirmada.',zone=last_zone,native=native)
                else:last_zone=d.zone or last_zone
                self._update_phase(cfg,d,last_zone)
                self.event('decision',d.reason,decision=d.model_dump(),latency_s=round(self.latency,3),model_steps=getattr(client,'last_trace',[]))
                if self.journal.pending:
                    if not self.journal.reconcile(d):raise ValueError('Retorno da operação de inventário não foi confirmado. Registro preservado; confira antes de repetir.')
                    self.event('operation_confirmed','Retorno de inventário conferido.');self.confirmed+=1;history.append({'result':'operação de inventário confirmada'});continue
                if d.operation_done is True and history:self.confirmed+=1
                if cfg.observe_only:
                    self._state('observing',d.reason);history.append({'observation':d.model_dump(),'result':'observação sem entradas'});history=history[-6:]
                    if cancel.wait(1):raise InputCancelled('observação cancelada')
                    continue
                if self.director and d.action=='wait' and self.director.mount_pending is not None:
                    self._state('awaiting_mount','Aguardando confirmação da montaria, sem repetir o botão.')
                    if cancel.wait(.5):raise InputCancelled('montaria cancelada')
                    continue
                if d.action=='wait' and d.gathering is True:

                    self.recovery=Recovery(require_motion=bool(self.director));blocked=0
                    self._state('gathering','Coleta em andamento; aguardando sem repetir clique.')
                    self.event('channel_wait','Canalização de coleta observada; nenhuma entrada enviada.')
                    if cancel.wait(.5):raise InputCancelled('sessão cancelada')
                    continue
                if mode=='test' and d.action not in ('move','wait'):
                    blocked+=1;history.append({'result':'Teste curto aceita apenas move ou wait.'})
                    if blocked>=3:raise ValueError('IA não forneceu movimento válido para o teste curto.')
                    continue
                fresh,fseq=source.get(after=seq)
                if intervention!=self.interventions:
                    history.append({'result':'houve intervenção de vida durante a leitura; reavaliar'});continue
                with self.health_lock:calibrated=self.guard.calibrate(d,before)
                if calibrated:
                    for _ in range(2):fresh,fseq=source.get(after=fseq)
                effective=self._effective_settings(cfg,last_zone,history)
                policy=getattr(self,'_policy',None)
                if policy is None or policy.settings.activity!=effective.activity:self._policy=policy=Policy(effective,self.knowledge)
                blocker=policy.check(d,before,fresh,self.hp if self.guard.armed else None)
                if not blocker and self.director:
                    wanted=self.director.desired_mount()
                    if d.action=='mount':
                        allowed,note=self.director.mount_allowed(d.mounted,d.mount_target)
                        if not allowed:blocker=note
                    elif self.director.goal.phase in ('returning','outbound') and d.action in ('move','travel') and d.mounted is not True and (d.hp_percent is None or d.hp_percent>=cfg.retreat_hp):blocker='Transporte: confirmar montaria antes de caminhar.'
                    elif d.action in ('gather','attack','harvest','cast') and (self.director.goal.phase!='work' or self.critical.get('load_percent') is None):blocker='Objetivo/equipamento/carga ainda sem confirmação para trabalhar.'
                if not blocker and self.recovery.rejects(d):blocker='destino recente sem efeito; precisa procurar outro ponto'
                if not blocker and context['recovery']['navigation_only'] and d.action not in ('move','retreat','wait'):blocker='recuperação exige outro passo confirmado antes de repetir interação'
                if blocker:
                    self._state('reassessing',blocker);self.event('blocked',blocker)
                    history.append({'result':blocker});history=history[-6:];blocked+=1
                    if blocked>=5:raise ValueError('Cinco leituras sem ação válida: '+blocker)
                    if cancel.wait(.5):raise InputCancelled('sessão cancelada')
                    continue
                blocked=0
                self._state('acting',d.reason)
                self.event('action_attempted',d.reason,action=d.action,target=d.target,x=d.x,y=d.y)
                with self.input_lock:
                    if cancel.is_set():raise InputCancelled('ação cancelada')
                    if d.action in ('deposit','equip'):self.journal.begin(d)
                    if d.action=='cast':
                        if d.target=='mob':
                            desktop.click(fresh,*fresh.client_point(d.x,d.y),cfg.attack_button,cancel)
                            self.event('target_click_sent','Clique no alvo antes da habilidade.',x=d.x,y=d.y)
                        desktop.press(fresh,d.key,cancel);policy.last_keys[d.key]=time.monotonic()
                        if d.target=='ui' and cfg.heal_key and d.key==cfg.heal_key and d.key_is_heal is True and d.confidence>=.95:
                            self.heal_armed=True;self.last_heal=time.monotonic()
                    elif d.action in ('deposit','equip'):
                        b=d.destination_box;end=fresh.client_point(b.x+b.w//2,b.y+b.h//2)
                        desktop.drag(fresh,fresh.client_point(d.x,d.y),end,cancel)
                    else:
                        button=cfg.movement_button if d.action in ('move','retreat','travel') else cfg.attack_button if d.action=='attack' else 'left'
                        desktop.click(fresh,*fresh.client_point(d.x,d.y),button,cancel)
                    self.actions+=1
                self.event('action_sent',d.reason,action=d.action,target=d.target,label=d.target_label,x=d.x,y=d.y)
                history.append({'action':d.model_dump(),'result':'entrada enviada; conclusão ainda não confirmada'});history=history[-6:]
                if self.director:
                    self.tasks.sent('navigation' if d.action in ('move','retreat','travel') else self.director.goal.purpose,'Entrada enviada; aguardando evidência do resultado.',action=d.action)
                    if d.action=='mount':self.director.mount_sent(d.mount_target)
                    if d.action in ('gather','harvest','loot') and self.director.inventory:self.director.inventory.fresh=False
                    if d.action in ('gather','harvest','attack','cast'):self.business.mount_checked_at=0
                if d.action in ('move','retreat','travel'):self.nav_hint_cache=None
                self.recovery.sent(d,fresh)

                if cancel.wait(1):raise InputCancelled('sessão cancelada')
            else:
                if not cancel.is_set():self._state('finished','Teste de movimento concluído: três passos. Use Iniciar sessão contínua para continuar jogando.' if mode=='test' and self.actions>=3 else 'Limite configurado de tempo ou ações atingido.')
        except InputFocusLost as exc:self._state('paused','Foco/posição da janela mudou: '+str(exc))
        except InputCancelled:
            if not self.emergency:self._state('stopped','Sessão interrompida; respostas pendentes descartadas.')
        except Exception as exc:
            if not cancel.is_set():self._state('blocked',str(exc));self.tasks.stage(self.tasks.current.name,'blocked',str(exc))
            self.event('failure',str(exc),model_steps=getattr(client,'last_trace',[]))
        finally:
            cancel.set()
            if source:source.close()
            self.monitor=None;self._policy=None
            self.event('session_finished',self.note,actions_sent=self.actions,state=self.state)
            self._save_report(cfg,desktop)
    def _managed_step(self,last_zone,cancel):
        goal=self.director.goal
        if goal.phase in ('audit','audit_load','audit_health'):
            survey=self.business.survey();self.director.load(survey['critical']);last_zone=survey['zone']
            self._refresh_inventory_goal(last_zone,survey['hp'])
            if self.director.goal.phase in ('audit','audit_load','audit_health'):
                raise RecoverableTask('assessment',self.director.goal.reason)
            return True,last_zone
        if goal.phase=='blocked':raise ValueError(goal.reason+(' Faltando: '+', '.join(goal.missing) if goal.missing else ''))
        if goal.phase=='reaudit':
            survey=self.business.survey();last_zone=survey['zone'];self.director.load(survey['critical']);self._refresh_inventory_goal(last_zone,survey['hp']);return True,last_zone
        if goal.phase=='recover':
            survey=self.business.survey();last_zone=survey['zone'];self.director.load(survey['critical'])
            if survey['hp'] is not None and survey['hp']>=90:self._refresh_inventory_goal(last_zone,survey['hp'])
            else:self._state('recovering','Na cidade, aguardando recuperação da vida.');self.business.pause(2)
            return True,last_zone
        if goal.phase=='equipping':
            self.business.close_inventory();self.business.ensure_mount(False,self.director)
            inventory=self.business.audit();self.director.assess(inventory,last_zone,self.hp if self.hp is not None else self.business.last_survey['hp'])
            for change in self.director.goal.equipment.get('changes',[]):self.business.equip(change)
            survey=self.business.survey();self.director.load(survey['critical']);self._refresh_inventory_goal(survey['zone'],survey['hp']);return True,survey['zone']
        if goal.phase=='market':
            try:return self.market_runner.step(last_zone),last_zone
            except (InputCancelled,InputFocusLost,WaitingForGame):raise
            except ValueError as exc:
                if self.sale_journal.pending:raise
                raise RecoverableTask('market',str(exc)) from exc
        wanted=self.director.desired_mount()
        if goal.purpose=='recover':wanted=None # prioriza recuo; não aguarda montaria em situação de vida baixa
        if wanted is not None:self.business.ensure_mount(wanted,self.director)
        self.tasks.stage('navigation' if goal.phase in ('returning','outbound') else goal.purpose,'planning',goal.reason,destination=goal.destination)
        return False,last_zone
    def _read_critical(self,image,force=False):
        value=self.business.critical_reader.read(image,read_mount=False)
        now=time.monotonic()
        if value['mounted'] is not None:
            self.mount_proof=value['mounted'];self.mount_proof_at=now
        elif not force and self.director.mount_pending is None and now-self.mount_proof_at<=20:
            value['mounted']=self.mount_proof;value['mount_confirmed']=self.mount_proof is not None;value['mount_cache_age_s']=round(now-self.mount_proof_at,2)
        self.critical=value;self.director.load(value);self.director.mount_observed(value['mounted'])
        if self.director.mount_pending is not None and now-(self.director.mount_started or now)>15:raise ValueError('Mudança da montaria sem confirmação textual. O botão não será repetido.')
        return {**value,'mount_pending':self.director.mount_pending}
    def _refresh_inventory_goal(self,zone,hp):
        try:inventory=self.business.audit()
        except (InputCancelled,InputFocusLost,WaitingForGame):raise
        except ValueError as exc:
            self.event('inventory_incomplete',str(exc));inventory=Inventory(complete=False,load_percent=self.critical.get('load_percent'))
        gains=resource_gains(self.director.inventory,inventory,self.knowledge)
        if gains:
            self.event('resource_gain_confirmed','Ganho de recursos conferido entre duas inspeções completas.',gains=gains)
            self.tasks.confirmed('inventory','Aumento de recursos confirmado no inventário.',gains=gains);self.business_confirmed+=1
        self.director.assess(inventory,zone,hp);self.phase=self.director.goal.phase
        if self.director.goal.purpose in ('sell','recover'):self.auto_home=self.director.goal.destination or self.auto_home
        elif self.director.goal.purpose in ('gather','pve'):self.work_area=self.director.goal.destination or self.work_area
        self.event('goal_selected',self.director.goal.reason,goal=self.director.goal.dump())
        if self.director.goal.phase!='equipping':self.business.close_inventory()
    def _update_phase(self,cfg,d,zone):
        if self.director:
            self.director.update_zone(zone)
            hp=self.hp if self.guard.armed else d.hp_percent if d.vitals_confidence>=.9 else None
            if self.director.goal.phase in ('work','outbound') and (hp is not None and hp<cfg.retreat_hp or self.critical.get('load_percent') is not None and self.critical['load_percent']>=cfg.return_load):
                self.director.assess(self.director.inventory,zone,hp)
            self.phase=self.director.goal.phase;return
        current=self.knowledge.resolve_zone(zone) if zone else None
        if current and not self.auto_home:
            city=self.knowledge.nearest_city(current['id'],cfg.allowed_zones)
            if city:self.auto_home=city['name'];self.event('home_selected','Cidade base escolhida pela conexão estática permitida.',zone=city['name'])
        if current and not self.work_area and cfg.activity in ('mixed','gather','pve','dungeon'):
            area=self.knowledge.recommend_area(current['id'],cfg.allowed_resources,cfg.max_resource_tier,cfg.allowed_zones)
            if area:self.work_area=area['name'];self.event('work_area_selected','Região de referência escolhida; nós/monstros ainda precisam ser vistos na tela.',zone=area['name'])
        hp=self.hp if self.guard.armed else d.hp_percent if d.vitals_confidence>=.9 else None
        loaded=d.load_percent is not None and d.vitals_confidence>=.9 and d.load_percent>=cfg.return_load
        if cfg.activity in ('mixed','gather','pve','dungeon'):
            if loaded or hp is not None and hp<cfg.retreat_hp:self.phase='returning'
            if self.phase=='returning' and current and 'CITY' in current['type']:
                self.phase='banking' if loaded else 'recovery'
            if self.phase=='banking' and d.load_percent is not None and d.vitals_confidence>=.9 and d.load_percent<cfg.return_load:
                self.phase='recovery'
            if self.phase=='recovery' and hp is not None and hp>=90:self.phase='work'
    def _effective_settings(self,cfg,zone,history):
        if self.director:
            effective=cfg.model_copy(deep=True);g=self.director.goal
            effective.allowed_zones=[z for z in cfg.allowed_zones if z in ('blue','yellow')]
            if g.phase in ('returning','recover'):
                effective.activity='return';effective.home=g.destination or '';effective.destination=g.destination or ''
                effective.objective='Levar a carga até '+str(g.destination)+' mantendo a montaria. Propósito: '+g.purpose+'. '+g.reason
            elif g.phase=='outbound':
                effective.activity='transport';effective.destination=g.destination
                effective.objective='Chegar à região de trabalho '+str(g.destination)+' com a montaria. Não coletar nem combater durante o transporte.'
            elif g.phase=='market':
                effective.activity='explore';effective.destination=g.destination or '';effective.objective='Na cidade '+str(g.destination)+', aproximar o NPC Mercado/Marketplace para vender matérias-primas. Não sair da cidade, não coletar nem caçar.'
            elif g.phase=='work':
                effective.activity=g.purpose;effective.destination=g.destination or '';effective.max_resource_tier=g.equipment.get('tool_tier') or cfg.max_resource_tier
                effective.objective='Set conferido. '+('Cortar árvores com a ferramenta própria.' if g.purpose=='gather' else 'Caçar somente criaturas comuns com o set próprio.')
            return effective
        effective=cfg.model_copy(deep=True);effective.home=self.auto_home or cfg.home
        effective.destination=self.work_area or cfg.destination
        if self.phase in ('returning','recovery'):
            effective.activity='return';effective.destination=effective.home
            effective.objective='Retornar à cidade base pela rota permitida e recuperar a vida. '+cfg.objective
        elif self.phase=='banking':
            effective.activity='bank';effective.destination=effective.home
            effective.objective='Localizar o banco na cidade e depositar apenas matérias-primas permitidas; conferir cada resultado. '+cfg.objective
        elif effective.destination and zone and cfg.activity in ('mixed','gather','pve','dungeon'):
            target=self.knowledge.resolve_zone(effective.destination);current=self.knowledge.resolve_zone(zone)
            if target and current and target['id']!=current['id']:
                effective.activity='transport';effective.objective='Chegar à região de trabalho '+target['name']+' antes de iniciar coleta/PvE. '+cfg.objective
        return effective
    def _save_report(self,cfg,desktop):
        try:
            folder=self.directory/'reports';folder.mkdir(exist_ok=True);path=folder/f'Albion-{self.session}.zip';temp=path.with_suffix('.tmp')
            report={'format':'autobot.albion.v1','app_version':__version__,'session':self.session,'status':{**self.status(),'active':False},'settings':cfg.model_dump(),
                    'events':self.logs.search(limit=500,session=self.session),'capture_diagnostics':getattr(desktop,'last_capture',{}),
                    'knowledge':self.knowledge.manifest,'verification':'Entradas enviadas e resultados relatados pelo modelo são contagens diferentes. Não comprovam sessão longa nem ausência de perda no jogo real.'}
            with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
                z.writestr('report.json',json.dumps(report,ensure_ascii=False,indent=2))
                for i,png in enumerate(self._images):z.writestr(f'frame-{i+1}.png',png)
            temp.replace(path);self.report=path
            owned=sorted((p for p in folder.glob('Albion-*.zip') if re.fullmatch(r'Albion-[0-9a-f]{24}\.zip',p.name)),key=lambda p:p.stat().st_mtime,reverse=True)
            for p in owned[10:]:p.unlink()
        except Exception as exc:self.event('report_error',str(exc))
    def close(self):
        self.closed=True;self.stop('Aplicativo encerrado.')
        if self.listener:self.listener.stop()
        if self.thread:self.thread.join(.3)
