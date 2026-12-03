"""Inspeção de inventário e operações de interface com retorno observado."""
from __future__ import annotations
from dataclasses import asdict
import hashlib
import copy
import re
import time
import numpy as np
from pydantic import Field,model_validator
from .contracts import Wire,SceneRead
from .models import Rect
from .autonomy import Inventory,OwnedItem,ItemResolver
from .ocr import CriticalReader,normal,percentages
from .llm import image_payload
from .vision import crop,distance
from .errors import InputCancelled,InputFocusLost,WaitingForGame
from .tasks import RecoverableTask

class InventoryGeometry(Wire):
    header:Rect
    bag:Rect
    columns:int=Field(ge=1,le=12)
    rows:int=Field(ge=1,le=30)
    head:Rect|None
    armor:Rect|None
    shoes:Rect|None
    mainhand:Rect|None
    silver:Rect|None
    more_below:bool|None
    scrollbar:Rect|None

class ScrollState(Wire):
    track:Rect
    thumb:Rect
    confidence:float=Field(ge=0,le=1)
    @model_validator(mode='after')
    def contained(self):
        a,b=self.track,self.thumb
        if not(a.x<=b.x and a.y<=b.y and b.x+b.w<=a.x+a.w and b.y+b.h<=a.y+a.h):raise ValueError('marcador fora da barra de rolagem')
        if a.h<=b.h or a.w>70:raise ValueError('barra sem percurso de rolagem')
        return self
    @property
    def fraction(self):return (self.thumb.y-self.track.y)/(self.track.h-self.thumb.h)

class TextRegion(Wire):
    region:Rect
    confidence:float=Field(ge=0,le=1)


def grid_cells(geometry,image):
    b=geometry.bag;cells=[];h,w=image.shape[:2]
    if geometry.columns<3 or geometry.rows<3:raise ValueError('grade sem repetição suficiente para conferir')
    if b.w*w/1000/geometry.columns<18 or b.h*h/1000/geometry.rows<18:raise ValueError('grade de inventário pequena/incoerente')
    for row in range(geometry.rows):
        for col in range(geometry.columns):
            x0=b.x+round(col*b.w/geometry.columns);x1=b.x+round((col+1)*b.w/geometry.columns)
            y0=b.y+round(row*b.h/geometry.rows);y1=b.y+round((row+1)*b.h/geometry.rows)
            cells.append(Rect(x=x0,y=y0,w=x1-x0,h=y1-y0))
    # Confere linhas nas mesmas posições repetidas; textura aleatória não é uma grade.
    a=crop(image,b).astype(float).mean(axis=2)
    vertical=np.abs(np.diff(a,axis=1)).mean(axis=0);horizontal=np.abs(np.diff(a,axis=0)).mean(axis=1)
    def periodic(values,count,length):
        step=length/count;radius=max(1,round(step*.12));peaks=[]
        for i in range(1,count):
            pos=round(i*step);band=values[max(0,pos-radius):min(len(values),pos+radius+1)]
            if len(band):peaks.append(float(band.max()))
        return bool(peaks) and float(np.mean(peaks))>max(1.2,float(values.mean())*1.15)
    if not periodic(vertical,geometry.columns,a.shape[1]) or not periodic(horizontal,geometry.rows,a.shape[0]):raise ValueError('as bordas propostas não formam uma grade regular visível')
    return cells


def literal_integer(text):
    if re.search(r'[%/]|\d[.,]?\d*\s*[kmb]\b',text,re.I):return None
    values=re.findall(r'(?<![\w/])(\d[\d .\u00a0]*)(?![\w/])',text)
    nums=[int(re.sub(r'\D','',x)) for x in values if re.sub(r'\D','',x)]
    return nums[0] if len(nums)==1 else None

class SessionOps:
    def __init__(self,agent,client,desktop,source,cancel,reader=None):
        self.agent=agent;self.client=client;self.desktop=desktop;self.source=source;self.cancel=cancel
        self.critical_reader=CriticalReader(reader);self.reader=self.critical_reader.reader;self.resolver=ItemResolver(agent.knowledge)
        self.client.last_trace=[];self.item_cache={};self.geometry=None;self.last_survey=None;self.inventory_open=False;self.mount_control=None;self.mount_window=None;self.mount_state=None;self.mount_checked_at=0;self.page_positions=[];self.last_native_zone=None
    def state(self,phase,note):
        self.agent._state(phase,note)
        name={'assessing':'assessment','auditing_inventory':'inventory','selling':'market','checking_mount':'mount'}.get(phase)
        if name:self.agent.tasks.stage(name,'observing',note)
    def frame(self):
        if self.cancel.is_set():raise InputCancelled('operação de interface cancelada')
        if time.monotonic()>=self.agent.business_deadline or self.agent.actions>=self.agent.settings.max_actions:raise ValueError('Limite configurado de tempo ou ações atingido durante a operação de interface.')
        f,seq=self.source.get();self.agent._keep_frame(f);return f,seq
    def pause(self,seconds):
        if self.cancel.wait(seconds):raise InputCancelled('operação de interface cancelada')
    def hover(self,box,wait=.5):
        f,seq=self.frame()
        with self.agent.input_lock:self.desktop.hover(f,*f.client_point(box.x+box.w//2,box.y+box.h//2),self.cancel)
        self.pause(wait)
        # Uma captura em voo pode publicar seq nova com pixels anteriores ao hover.
        # Exige que o início da captura seja posterior ao tempo de estabilização.
        not_before=time.monotonic()
        for _ in range(8):
            f,seq=self.source.get(after=seq)
            if f.captured_at>=not_before:self.agent._keep_frame(f);return f
        raise RecoverableTask('perception','Nenhum quadro capturado após o hover; renovar a observação sem clicar.')
    def key(self,key,note):
        f,_=self.frame()
        with self.agent.input_lock:self.desktop.press(f,key,self.cancel);self.agent.actions+=1
        self.agent.event('business_action_sent',note,action='key',key=key);self.pause(.7)
    def click(self,box,label=None,note='Clique de interface conferido.',reference=None,before_input=None):
        f,_=self.frame()
        if reference is not None and (f.window!=reference.window or time.monotonic()-reference.captured_at>45 or distance(crop(f.image,box),crop(reference.image,box))>.12):raise InputFocusLost('interface mudou antes da confirmação')
        if label:
            text=self.read_box(f,box)
            if normal(label)!=normal(text):raise ValueError('o texto do botão mudou antes do clique')
        with self.agent.input_lock:
            if self.cancel.is_set():raise InputCancelled('clique de interface cancelado')
            if before_input:before_input()
            self.desktop.click(f,*f.client_point(box.x+box.w//2,box.y+box.h//2),'left',self.cancel);self.agent.actions+=1
        self.agent.event('business_action_sent',note,action='click',region=box.model_dump());self.pause(.6)
    def ui_text(self,frame):
        a=frame.image.copy();h,w=a.shape[:2];a[int(h*.55):,:int(w*.28)]=[30,30,30]
        return self.reader.read(a).text
    def _inspect_mount(self,box):
        from .ocr import mount_state
        # A posição do tooltip depende da interface: lê apenas o texto novo após hover.
        base=self.hover(Rect(x=100,y=200,w=20,h=20),.1)
        old={normal(line) for line in self.ui_text(base).splitlines()}
        current=self.hover(box,.45)
        added='\n'.join(line for line in self.ui_text(current).splitlines() if normal(line) not in old)
        state=mount_state(added)
        self.agent.event('control_probe','Texto comparado em capturas posteriores ao hover.',region=box.model_dump(),before='\n'.join(sorted(old))[:600],added=added[:600],mounted=state)
        if state is not None:
            self.mount_control=box;self.mount_window=current.window;self.mount_state=state;self.mount_checked_at=time.monotonic()
            self.agent.mount_proof=state;self.agent.mount_proof_at=self.mount_checked_at
            self.agent.critical.update(mounted=state,mount_confirmed=True,mount_text=added,mount_source='hover_text')
            self.agent.event('control_observed','Montaria identificada por tooltip novo após hover.',region=box.model_dump(),mounted=state,text=added[:300],source='fresh_hover_ocr')
        return state,current
    def ensure_mount(self,target,director):
        from .anchors import ability_controls
        self.state('checking_mount','Conferindo o estado da montaria por texto, sem alternar às cegas…')
        runtime=self.agent.tasks;runtime.stage('mount','observing','Localizando e inspecionando o controle da montaria.',desired=target)
        f,_=self.frame()
        if self.mount_window==f.window and self.mount_state==target and director.mount_pending is None and time.monotonic()-self.mount_checked_at<12:
            director.mount_observed(target);return True
        candidates=[]
        if self.mount_control and self.mount_window==f.window:candidates.append(self.mount_control)
        candidates.extend(c.region for c in ability_controls(f.image) if c.region not in candidates)
        if not candidates:
            # O modelo só localiza uma região; não decide montar/desmontar.
            try:candidates.append(self.region('the visible horse/saddle mount control at the ability bar; include its center, not the player or a weapon','mount_region'))
            except (InputCancelled,InputFocusLost,WaitingForGame):raise
            except ValueError:pass
        observed=None;reference=None;box=None
        for box in candidates[:14]:
            try:observed,reference=self._inspect_mount(box)
            except (InputCancelled,InputFocusLost,WaitingForGame,RecoverableTask):raise
            except ValueError:continue
            if observed is not None:break
        if observed is None:
            raise RecoverableTask('mount','Nenhum tooltip Montar/Desmontar confirmado; renovar captura e procurar os controles novamente.')
        director.load(self.agent.critical);director.mount_observed(observed)
        if observed==target:
            runtime.confirmed('mount','Montaria já está no estado necessário.',mounted=target);return True
        if director.mount_pending is not None:
            # Pode ter havido animação, mas uma tentativa anterior nunca vira outro toggle.
            raise RecoverableTask('mount','Mudança anterior da montaria ainda sem confirmação. Apenas observar; não reenviar.')
        allowed,note=director.mount_allowed(observed,target)
        if not allowed:raise RecoverableTask('mount',note)
        director.last_mount_box=box
        f,_=self.frame()
        if f.window!=reference.window or distance(crop(f.image,box),crop(reference.image,box))>.12:raise RecoverableTask('mount','Controle mudou antes da entrada; reler.')
        with self.agent.input_lock:
            self.desktop.click(f,*f.client_point(box.x+box.w//2,box.y+box.h//2),'left',self.cancel);self.agent.actions+=1;director.mount_sent(target)
        runtime.sent('mount','Uma mudança enviada; aguardando tooltip do estado desejado.',desired=target)
        self.agent.event('mount_transition_sent','Solicitar uma única mudança de montaria.',mounted_before=observed,desired=target)
        for _ in range(10):
            self.pause(.35);observed,_=self._inspect_mount(box);director.mount_observed(observed)
            if observed==target:
                runtime.confirmed('mount','Estado desejado confirmado pelo tooltip.',mounted=target)
                self.agent.event('mount_state_confirmed','Estado desejado confirmado pelo tooltip.',mounted=target);return True
        raise RecoverableTask('mount','Mudança da montaria sem retorno confirmado. Continuar observando, sem repetir o clique.')
    def read_box(self,frame,box):
        a=crop(frame.image,box);im=__import__('PIL.Image',fromlist=['Image']).fromarray(a)
        return self.reader.read(np.asarray(im.resize((max(128,a.shape[1]*3),max(64,a.shape[0]*3))))).text.strip()
    def region(self,purpose,stage='locate_field'):
        f,_=self.frame()
        plan=self.client._generate([image_payload(f.image)],'Locate ONLY '+purpose+'. Return the tight observed rectangle in 0..1000 whole-image coordinates and confidence; no invented region.',TextRegion,stage,self.cancel)
        if plan.confidence<.9:raise ValueError('campo de interface sem localização confiável: '+purpose)
        return plan.region
    def read_zone(self,image):
        from .navigation import zone_from_text
        h,w=image.shape[:2];area=image[int(h*.58):,int(w*.64):]
        value=zone_from_text(self.reader.read(area).text,self.agent.knowledge)
        self.last_native_zone=value
        return value
    def survey(self):
        f,_=self.frame();self.state('assessing','Lendo carga e situação atual antes de escolher uma atividade…')
        critical=self.critical_reader.read(f.image,read_mount=False);self.agent.critical=critical
        scene=self.client._generate([image_payload(f.image)],'Read connected player, current/max HP, region name and zone diamond. Unknown=null. Do not infer energy or load. No actions.',SceneRead,'startup_scene',self.cancel)
        if scene.scene!='playing' or scene.player_alive is not True or scene.confidence<.9:raise ValueError('personagem conectado/vivo não confirmado na avaliação inicial')
        from .contracts import NavigationPlan,compose
        observation=compose(scene,NavigationPlan(action='wait',click_x=0,click_y=0,box_left=0,box_top=0,box_width=1,box_height=1,confidence=scene.confidence,reason='Avaliação inicial.'))
        with self.agent.health_lock:self.agent.guard.calibrate(observation,f)
        zone=self.read_zone(f.image) or scene.zone_name
        self.last_survey={'zone':zone,'hp':100*scene.hp_current/scene.hp_max if scene.hp_current is not None and scene.hp_max is not None and scene.vitals_confidence>=.9 else None,'critical':critical}
        self.agent.event('startup_survey','Situação inicial lida; ainda sem escolha de trabalho.',survey=self.last_survey)
        return self.last_survey
    def audit(self):
        self.state('auditing_inventory','Abrindo e inspecionando inventário e equipamentos…')
        f,_=self.frame();initial=self.ui_text(f)
        if not re.search(r'\b(inventario|inventory)\b',normal(initial)):
            self.key('i','Abrir inventário para avaliação inicial.')
            f,_=self.frame();initial=self.ui_text(f)
        if not re.search(r'\b(inventario|inventory)\b',normal(initial)):raise ValueError('O inventário não foi confirmado após abrir. Nenhum segundo toggle foi enviado.')
        self.inventory_open=True
        g=self.client._generate([image_payload(f.image)],
            'Read the OPEN INVENTORY geometry. All coordinates 0..1000 whole image. header is its title area, bag is EXACTLY the rectangular visible item-slot grid, with actual columns/rows. '
            'Return equipment slot rectangles for head, armor, shoes, mainhand and silver amount; null when not visible. scrollbar is the visible scrollbar track or null if there is none. more_below=true if more rows are below, false only when confirmed. '
            'Do not identify items from icons. No narration.',InventoryGeometry,'inventory_geometry',self.cancel)
        self.geometry=g;self.page_positions=[]
        scroll=None
        if g.scrollbar is not None or g.more_below is not False:
            scroll=self.scroll_state()
            for _ in range(4):
                if scroll.fraction<=.02:break
                self.scroll(12);scroll=self.scroll_state()
            if scroll.fraction>.02:raise RecoverableTask('inventory','Não foi possível confirmar o topo da mochila.')
        from .paging import BagPages,PageOverlapError
        pages=BagPages();merged=Inventory(complete=True);known={};at_bottom=g.scrollbar is None and g.more_below is False
        for page in range(24):
            f=self.hover(g.header,.15);part=self._audit_page(g,f)
            self.page_positions.append(scroll.fraction if scroll else 0)
            cells=grid_cells(g,f.image);by_box={tuple(o.box.model_dump().values()):o for o in part.items if o.equipped_slot is None}
            rows=[]
            for row in range(g.rows):
                items=[by_box.get(tuple(b.model_dump().values())) for b in cells[row*g.columns:(row+1)*g.columns]]
                rows.append(tuple((o.family,o.exact_id,o.count) if o else None for o in items))
            try:offset=pages.append(rows)
            except PageOverlapError as exc:
                merged.complete=False;self.agent.event('inventory_page_uncertain',str(exc));break
            if page==0:merged.items=[o for o in part.items if o.equipped_slot];merged.equipment_slots=part.equipment_slots
            for row in range(g.rows):
                for col in range(g.columns):
                    box=cells[row*g.columns+col];o=by_box.get(tuple(box.model_dump().values()))
                    if o:
                        index=(offset+row)*g.columns+col
                        if index not in known:o.page=page;o.bag_index=index;known[index]=o
            merged.complete=merged.complete and part.complete;merged.silver=part.silver;merged.load_percent=part.load_percent
            if scroll is None:break
            scroll=self.scroll_state();at_bottom=scroll.fraction>=.98
            if at_bottom:break
            old=scroll.fraction;self.scroll(-1);scroll=self.scroll_state()
            if scroll.fraction<=old:
                merged.complete=False;self.agent.event('inventory_page_uncertain','A rolagem não avançou até a próxima página.');break
        merged.items.extend(known.values());merged.complete=merged.complete and at_bottom
        self.agent.event('inventory_audit','Inventário inspecionado com páginas sobrepostas.',complete=merged.complete,pages=len(self.page_positions),
            items=[{**asdict(o),'box':o.box.model_dump()} for o in merged.items],silver=merged.silver)
        return merged
    def scroll(self,ticks):
        if not self.geometry:raise ValueError('mochila ainda sem região identificada')
        box=self.geometry.bag;f,_=self.frame()
        with self.agent.input_lock:self.desktop.scroll(f,*f.client_point(box.x+box.w//2,box.y+box.h//2),ticks,self.cancel);self.agent.actions+=1
        self.agent.event('business_action_sent','Rolar a mochila para inspecionar itens.',action='scroll',ticks=ticks);self.pause(.35)
    def scroll_state(self):
        f,_=self.frame()
        value=self.client._generate([image_payload(f.image)],
            'Locate the vertical scrollbar TRACK and its movable THUMB belonging ONLY to the open bag item grid. Whole-image coordinates 0..1000. Do not invent a track from a minimap, item or equipment slot. All fields required.',ScrollState,'inventory_scroll',self.cancel)
        if value.confidence<.95:raise RecoverableTask('inventory','Barra de rolagem da mochila não confirmada.')
        bag=self.geometry.bag
        if not bag.x+bag.w-50<=value.track.x<=bag.x+bag.w+100:raise RecoverableTask('inventory','Barra de rolagem fora da lateral da mochila.')
        return value
    def reveal_page(self,page):
        if len(self.page_positions)<=1:return
        if not 0<=page<len(self.page_positions):raise ValueError('página do equipamento desconhecida')
        target=self.page_positions[page]
        for _ in range(40):
            current=self.scroll_state().fraction
            if abs(current-target)<=.015:return
            self.scroll(1 if current>target else -1)
        raise RecoverableTask('inventory','Página de origem não reencontrada; nenhum equipamento foi arrastado.')
    def _audit_page(self,g,f):
        cells=grid_cells(g,f.image)
        slots={s:getattr(g,s) for s in ('head','armor','shoes','mainhand') if getattr(g,s) is not None}
        result=Inventory(equipment_slots=slots,complete=True)
        targets=[(slot,box) for slot,box in slots.items()]+[(None,box) for box in cells]
        unknown=[]
        for index,(slot,box) in enumerate(targets):
            self.state('auditing_inventory',f'Inspecionando item {index+1}/{len(targets)}; sem equipar nem vender…')
            base=self.hover(g.header,.2)
            if base.window!=f.window:raise InputFocusLost('janela mudou durante a inspeção do inventário')
            signature=hashlib.sha256(crop(base.image,box).tobytes()).hexdigest();cache_key=(slot,tuple(box.model_dump().values()),str(base.window))
            cached=self.item_cache.get(cache_key)
            if cached and cached[0]==signature:
                if cached[1] is not None:result.items.append(copy.copy(cached[1]))
                continue
            base_text=set(self.ui_text(base).splitlines())
            inspected=self.hover(box,.55);text=self.ui_text(inspected)
            added='\n'.join(line for line in text.splitlines() if line not in base_text)
            resolved=self.resolver.resolve(added)
            if resolved:
                item=resolved['catalogue'];tip=normal(added)
                durability=None
                match=re.search(r'(?:durabilidade|durability)[^\d]{0,25}(\d+(?:[.,]\d+)?)\s*%',tip)
                if match:durability=float(match[1].replace(',','.'))
                o=OwnedItem(resolved['family'],resolved['exact_id'],resolved['name'],box,
                    count=1 if item.get('max_stack') is None else self.stack_count(inspected,box,item),equipped_slot=slot,
                    usable=False if any(t in tip for t in ('nao pode equipar','cannot equip','requisitos nao atendidos')) else None,
                    durability=durability,confirmed=True)
                result.items.append(o);self.item_cache[cache_key]=(signature,copy.copy(o))
            else:
                # Ausência de nome não comprova slot vazio; só aceita interior uniforme.
                a=crop(base.image,box);inner=a[a.shape[0]//5:-max(1,a.shape[0]//5),a.shape[1]//5:-max(1,a.shape[1]//5)]
                if slot or float(inner.astype(float).std(axis=(0,1)).mean())>12:unknown.append({'slot':slot,'box':box.model_dump()})
                else:self.item_cache[cache_key]=(signature,None)
        f=self.hover(g.header,.2);result.fingerprint=hashlib.sha256(crop(f.image,g.bag).tobytes()).hexdigest()
        result.complete=result.complete and not unknown
        if g.silver:result.silver=literal_integer(self.read_box(f,g.silver))
        result.load_percent=self.agent.critical.get('load_percent')
        return result
    def stack_count(self,frame,box,item):
        q=Rect(x=box.x+round(box.w*.3),y=box.y+round(box.h*.6),w=max(1,round(box.w*.7)),h=max(1,round(box.h*.4)))
        value=literal_integer(self.read_box(frame,q))
        if value is None or not 0<value<=(item.get('max_stack') or 1):return None
        again,_=self.frame()
        return value if literal_integer(self.read_box(again,q))==value else None
    def close_inventory(self):
        if not self.inventory_open:return
        if self.geometry:self.hover(self.geometry.header,.15)
        f,_=self.frame()
        if re.search(r'\b(inventario|inventory)\b',normal(self.ui_text(f))):self.key('i','Fechar inventário após inspeção.')
        self.inventory_open=False
    def equip(self,change):
        self.reveal_page(change.get('source_page',0))
        source=Rect.model_validate(change['source']);dest=Rect.model_validate(change['destination'])
        inspected=self.hover(source);r=self.resolver.resolve(self.ui_text(inspected))
        if not r or r['family']!=change['family']:raise ValueError('o equipamento de origem não foi reconfirmado')
        f,_=self.frame()
        if f.window!=inspected.window or distance(crop(f.image,source),crop(inspected.image,source))>.12:raise InputFocusLost('equipamento/janela mudou antes do arraste')
        from types import SimpleNamespace
        self.agent.journal.begin(SimpleNamespace(action='equip',item_id=change['family'],item_count=1,destination_item_count=None))
        with self.agent.input_lock:self.desktop.drag(f,f.client_point(source.x+source.w//2,source.y+source.h//2),f.client_point(dest.x+dest.w//2,dest.y+dest.h//2),self.cancel);self.agent.actions+=1
        self.agent.event('business_action_sent','Equipar peça própria identificada.',action='equip',family=change['family'],slot=change['slot'])
        self.pause(.7);f=self.hover(dest);observed=self.resolver.resolve(self.ui_text(f))
        if not observed or observed['family']!=change['family']:raise ValueError('equipamento não confirmado no slot; não repetir arraste')
        self.agent.journal.acknowledge()
        self.agent.tasks.confirmed('equipment','Peça própria confirmada no slot correto.',family=change['family'],slot=change['slot'])
        self.agent.event('equipment_confirmed','Peça confirmada no slot de destino.',family=change['family'],slot=change['slot'])

class MinimapMarker(Wire):
    region:Rect
class MinimapRead(Wire):
    player:Rect|None
    markers:list[MinimapMarker]=Field(max_length=12)
    confidence:float=Field(ge=0,le=1)


def minimap_hint(ops,target):
    """Associa um marcador a um nome observado; não converte atlas em clique de mundo."""
    from PIL import Image
    f,_=ops.frame();h,w=f.image.shape[:2];left,top=int(w*.68),int(h*.60)
    detail=f.image[top:h,left:w]
    plan=ops.client._generate([image_payload(detail)],
        'Inspect only this MINIMAP CROP. Locate the controlled player arrow and visible ZONE EXIT / SERVICE markers. '
        'Do not include compass letters, zoom/settings controls or random terrain. Return player rectangle or null, up to 12 marker rectangles, confidence. '
        'Coordinates 0..1000 of this crop. Do not name or invent unseen destinations.',MinimapRead,'route_markers',ops.cancel)
    if plan.player is None or plan.confidence<.9:return None
    def transform(box):
        x0=round((left+box.x*detail.shape[1]/1000)*1000/w);x1=round((left+(box.x+box.w)*detail.shape[1]/1000)*1000/w)
        y0=round((top+box.y*detail.shape[0]/1000)*1000/h);y1=round((top+(box.y+box.h)*detail.shape[0]/1000)*1000/h)
        return Rect(x=x0,y=y0,w=max(1,x1-x0),h=max(1,y1-y0))
    player=transform(plan.player);a=crop(f.image,player).astype(float)
    blue=(a[:,:,2]>a[:,:,0]*1.2)&(a[:,:,1]>a[:,:,0]*1.1)&(a[:,:,2]>90)
    if blue.mean()<.025:return None
    before=normal(ops.ui_text(f))
    for marker in plan.markers:
        box=transform(marker.region);after=ops.hover(box,.4);text=normal(ops.ui_text(after))
        needle=normal(target)
        if needle in text and needle not in before:
            dx=box.x+box.w/2-player.x-player.w/2;dy=box.y+box.h/2-player.y-player.h/2
            hint={'target':target,'player_map_box':player.model_dump(),'target_map_box':box.model_dump(),'direction_on_minimap':[round(dx,2),round(dy,2)],'label_verified':True}
            ops.agent.event('navigation_hint','Destino do minimapa identificado por tooltip.',hint=hint)
            return hint
    return None
