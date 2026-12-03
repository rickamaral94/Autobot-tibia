"""Objetivos persistentes baseados em evidência do personagem e do inventário."""
from __future__ import annotations
from dataclasses import dataclass,field
import heapq
import json
from pathlib import Path
import re
import time
from .knowledge.store import normalize
from .models import Rect

ROYAL_CITIES={'Lymhurst','Bridgewatch','Martlock','Thetford','Fort Sterling'}

@dataclass
class OwnedItem:
    family:str
    exact_id:str|None
    name:str
    box:Rect
    count:int|None=None
    equipped_slot:str|None=None
    usable:bool|None=None
    durability:float|None=None
    item_power:float|None=None
    confirmed:bool=False
    page:int=0
    bag_index:int|None=None

@dataclass
class Inventory:
    items:list[OwnedItem]=field(default_factory=list)
    equipment_slots:dict[str,Rect]=field(default_factory=dict)
    complete:bool=False
    silver:int|None=None
    load_percent:float|None=None
    fingerprint:str=''
    fresh:bool=True


def resource_stock(inventory,knowledge):
    if inventory is None or not inventory.complete:return None
    result={}
    for o in inventory.items:
        item=knowledge.by_id.get(o.family,{})
        if item.get('subcategory')!='resources':continue
        if not o.confirmed or o.count is None:return None
        result[o.family]=result.get(o.family,0)+o.count
    return result


def resource_gains(before,after,knowledge):
    old,new=resource_stock(before,knowledge),resource_stock(after,knowledge)
    if old is None or new is None or not after.fresh:return {}
    return {item:count-old.get(item,0) for item,count in new.items() if count>old.get(item,0)}

@dataclass
class Goal:
    purpose:str
    phase:str
    reason:str
    destination:str|None=None
    route:list=field(default_factory=list)
    equipment:dict=field(default_factory=dict)
    missing:list=field(default_factory=list)
    def dump(self):return {k:v for k,v in self.__dict__.items()}

class ItemResolver:
    def __init__(self,knowledge):
        self.knowledge=knowledge;self.names={};self.prefixes={}
        for item in knowledge.items:
            for name in (item.get('name'),item.get('en')):
                if name:
                    key=normalize(name);self.names.setdefault(key,[]).append(item)
                    self.prefixes.setdefault(key.split()[0],set()).add(key)
    def resolve(self,text):
        # Não aproxima nomes em operações econômicas.
        matches={}
        lines=text.splitlines()
        for index,line in enumerate(lines):
            for raw in (line,' '.join(lines[index:index+2]),' '.join(lines[index:index+3])):
                key=normalize(raw.strip());first=key.split()[0] if key.split() else ''
                aliases=[key] if key in self.names else [name for name in self.prefixes.get(first,()) if key.startswith(name+' ') and re.fullmatch(r'[0-9 .,:()%xiv]+',key[len(name):].strip())]
                for name in aliases:
                    for item in self.names[name]:matches[item['id']]=item
        families={x['id'].split('@')[0] for x in matches.values()}
        if len(families)!=1:return None
        family=next(iter(families));rows=list(matches.values())
        return {'family':family,'exact_id':rows[0]['id'] if len(rows)==1 else None,'name':rows[0]['name'],'catalogue':self.knowledge.by_id.get(family,rows[0])}


def safe_city_route(knowledge,start,allowed,destination=None):
    origin=knowledge.resolve_zone(start)
    if not origin:raise ValueError('região atual não confirmada')
    allowed=set(allowed)&{'blue','yellow'}
    if origin['zone_color'] not in allowed:raise ValueError('região atual fora da malha de transporte permitida')
    # Evita mais zonas amarelas antes de minimizar o número de travessias.
    queue=[(0,0,origin['id'],[])];cost={}
    while queue:
        yellow,hops,ident,path=heapq.heappop(queue)
        if ident in cost and cost[ident]<=(yellow,hops):continue
        cost[ident]=(yellow,hops);z=knowledge.zone_ids[ident];path=path+[ident]
        if z['name'] in ROYAL_CITIES and 'CITY' in z['type'] and (destination is None or z['name']==destination):
            return [knowledge.zone_ids[i] for i in path]
        for e in z['exits']:
            n=knowledge.zone_ids[e['to']]
            if e['restricted'] or n['dynamic'] or n['zone_color'] not in allowed or n['id'] in path:continue
            heapq.heappush(queue,(yellow+(n['zone_color']=='yellow'),hops+1,n['id'],path))
    raise ValueError('nenhuma cidade com mercado alcançável por zonas azuis/amarelas estáticas')

class GearPlanner:
    def __init__(self,knowledge):self.k=knowledge
    def plan(self,inventory,activity,resource='wood',tier=3):
        eligible=[o for o in inventory.items if o.confirmed and o.usable is not False and (o.durability is None or o.durability>20)]
        selected={};missing=[]
        def choose(slot,predicate):
            choices=[o for o in eligible if predicate(self.k.by_id[o.family])]
            choices.sort(key=lambda o:(o.usable is True,o.item_power or self.k.by_id[o.family].get('item_power') or 0,o.equipped_slot==slot),reverse=True)
            if choices:selected[slot]=choices[0]
            else:missing.append(slot)
        if activity=='gather':
            tools=[o for o in eligible if (self.k.by_id[o.family].get('harvests') or '').lower()==resource and (self.k.by_id[o.family].get('tier') or 0)>=1]
            if not tools:missing.append('ferramenta '+resource+' tier '+str(tier))
            else:selected['tool']=max(tools,key=lambda o:self.k.by_id[o.family].get('tier') or 0)
        else:
            choose('mainhand',lambda x:x.get('slot')=='mainhand' and x['kind']=='weapon' and not x.get('harvests'))
        for slot in ('head','armor','shoes'):
            matching=[o for o in eligible if self.k.by_id[o.family].get('slot')==slot and self.k.by_id[o.family].get('category')=='gathering' and self.k.by_id[o.family].get('subcategory')==resource]
            if activity=='gather' and matching:selected[slot]=max(matching,key=lambda o:self.k.by_id[o.family].get('tier') or 0)
            else:choose(slot,lambda x,s=slot:x.get('slot')==s and x.get('category')!='gathering')
        changes=[]
        for slot,item in selected.items():
            if slot=='tool':continue # Ferramenta na mochila basta; não troca a arma por um machado de guerra.
            if item.equipped_slot!=slot:
                dest=inventory.equipment_slots.get(slot)
                if dest:changes.append({'family':item.family,'source_page':item.page,'source':item.box.model_dump(),'destination':dest.model_dump(),'slot':slot})
                else:missing.append('slot de equipamento '+slot)
        return {'tool_tier':min(tier,int(self.k.by_id[selected['tool'].family]['tier'])) if 'tool' in selected else None,'selected':{s:o.family for s,o in selected.items()},'changes':changes,'missing':missing,'ready':not missing and not changes}

class Director:
    def __init__(self,settings,knowledge):
        self.settings=settings;self.k=knowledge;self.goal=Goal('assess','audit','Inspecionar carga, inventário e equipamentos antes de trabalhar.');self.inventory=None
        self.critical={};self.protected=set();self.sold=[];self.mount_pending=None;self.mount_started=None;self.last_mount_box=None;self.last_mount_observed=None
    def load(self,critical):
        self.critical=critical
        if critical.get('mounted') is not None:self.last_mount_observed=critical['mounted']
    def sale_candidates(self,inventory=None):
        inventory=inventory or self.inventory
        if inventory is None:return []
        out=[]
        for o in inventory.items:
            item=self.k.by_id.get(o.family,{})
            if not o.confirmed or o.equipped_slot or o.family in self.protected:continue
            if item.get('subcategory')=='resources' and item.get('slot') is None and not item.get('harvests'):out.append(o)
        return out
    def assess(self,inventory,zone,hp):
        self.inventory=inventory
        load=self.critical.get('load_percent')
        if inventory.load_percent is not None:load=max(load,inventory.load_percent) if load is not None else inventory.load_percent
        if load is None:
            self.goal=Goal('assess','audit_load','Carga não confirmada; não desmontar nem iniciar atividade.');return self.goal
        if hp is None:
            self.goal=Goal('assess','audit_health','Vida não confirmada.');return self.goal
        if hp<self.settings.retreat_hp:
            route=safe_city_route(self.k,zone,self.settings.allowed_zones);self.goal=Goal('recover','returning','Recuperar a vida na cidade.',route[-1]['name'],[z['name'] for z in route]);return self.goal
        if (load>=self.settings.return_load or self.goal.purpose=='sell') and (self.sale_candidates() or not inventory.complete or not inventory.fresh):
            route=safe_city_route(self.k,zone,self.settings.allowed_zones)
            self.goal=Goal('sell','market' if len(route)==1 else 'returning',f'Carga de {load:g}%; vender matérias-primas antes de sair para trabalhar.',route[-1]['name'],[z['name'] for z in route]);return self.goal
        if load>=self.settings.return_load:
            self.goal=Goal('assess','blocked','Carga alta sem matérias-primas identificadas para venda; equipamentos serão preservados.');return self.goal
        if not inventory.complete or not inventory.fresh:
            self.goal=Goal('assess','audit','A inspeção ainda tem slots não identificados; não iniciar coleta/caça.');return self.goal
        requested=self.settings.activity
        roles=['gather'] if requested=='gather' else ['pve'] if requested in ('pve','dungeon') else ['gather','pve']
        planner=GearPlanner(self.k);plans={role:planner.plan(inventory,role,self.settings.allowed_resources[0] if self.settings.allowed_resources else 'wood',self.settings.max_resource_tier) for role in roles}
        role=next((r for r in roles if not plans[r]['missing']),None)
        if role is None:
            missing=sorted(set(m for p in plans.values() for m in p['missing']));self.goal=Goal('assess','blocked','Não há set/ferramenta próprios confirmados para a atividade.',missing=missing);return self.goal
        plan=plans[role];self.protected.update(plan['selected'].values())
        area=self.k.recommend_area(zone,self.settings.allowed_resources,plan.get('tool_tier') or self.settings.max_resource_tier,set(self.settings.allowed_zones)&{'blue','yellow'})
        current=self.k.resolve_zone(zone)
        if not area:
            self.goal=Goal('assess','blocked','Nenhuma região de trabalho estática permitida foi encontrada.',equipment=plan);return self.goal
        outbound=current['id']!=area['id']
        self.goal=Goal(role,'equipping' if plan['changes'] else 'outbound' if outbound else 'work',
            'Preparar e conferir o set antes da atividade.' if plan['changes'] else 'Ir à região de trabalho com o set conferido.' if outbound else 'Set e ferramenta conferidos; iniciar atividade.',
            destination=area['name'],equipment=plan)
        if outbound:self.goal.route=[z['name'] for z in self.k.route(zone,area['name'],set(self.settings.allowed_zones)&{'blue','yellow'})]
        return self.goal
    def update_zone(self,zone):
        if self.goal.phase=='outbound':
            route=self.k.route(zone,self.goal.destination,set(self.settings.allowed_zones)&{'blue','yellow'})
            self.goal.route=[z['name'] for z in route]
            if len(route)==1:self.goal.phase='work'
            return
        if self.goal.phase!='returning':return
        route=safe_city_route(self.k,zone,self.settings.allowed_zones,self.goal.destination)
        # Mantém o propósito original: chegar à cidade não vira automaticamente coleta.
        self.goal.route=[z['name'] for z in route]
        if self.k.resolve_zone(zone)['name']==self.goal.destination:self.goal.phase='market' if self.goal.purpose=='sell' else 'recover'
    def desired_mount(self):
        if self.goal.phase in ('returning','outbound'):return True
        if self.goal.phase in ('market','audit','audit_load','equipping'):return None
        if self.goal.phase=='work' and self.goal.purpose in ('gather','pve'):return False
        return None
    def mount_allowed(self,observed,target):
        if observed is None: return False,'Montaria sem confirmação textual.'
        if observed==target:self.mount_pending=None;return False,'Montaria já está no estado necessário.'
        if self.mount_pending is not None:return False,'Aguardando confirmação da mudança da montaria; não repetir o botão.'
        return True,''
    def mount_sent(self,target):self.mount_pending=bool(target);self.mount_started=time.monotonic()
    def mount_observed(self,observed):
        self.last_mount_observed=observed
        if self.mount_pending is not None and observed==self.mount_pending:self.mount_pending=None;self.mount_started=None
    def context(self):
        return {'goal':self.goal.dump(),'critical':{k:self.critical.get(k) for k in ('load_percent','on_foot_load','current_load','mounted','load_confirmed','mount_confirmed')},
                'inventory_fresh':bool(self.inventory and self.inventory.fresh),'inventory_complete':bool(self.inventory and self.inventory.complete),'protected_items':sorted(self.protected),'mount_pending':self.mount_pending}

class SaleJournal:
    def __init__(self,path):
        self.path=Path(path)
        try:self.pending=json.loads(self.path.read_text()) if self.path.exists() else None
        except (ValueError,OSError):self.pending={'invalid':True}
        if self.pending is not None and not isinstance(self.pending,dict):self.pending={'invalid':True}
        # prepared é persistido antes das conferências finais; sem mark_sent não houve chamada de entrada.
        if self.pending and self.pending.get('phase')=='prepared':self.pending=None;self.save()
    def save(self):
        tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(self.pending,ensure_ascii=False),encoding='utf-8');tmp.replace(self.path)
    def begin(self,quote):
        if self.pending:raise ValueError('venda anterior ainda sem retorno confirmado')
        required=('item_id','quantity','source_count','unit_price','net_silver','silver_before')
        if any(quote.get(k) is None for k in required):raise ValueError('cotação/quantidade/prata incompleta')
        if quote['quantity']<=0 or quote['source_count']<quote['quantity'] or quote['unit_price']<=0 or quote['net_silver']<=0:raise ValueError('cotação inválida')
        self.pending={k:quote[k] for k in required};self.pending['source_family_count']=quote.get('source_family_count');self.pending['exact_variant']=quote.get('exact_variant');self.pending['phase']='prepared';self.save()
    def mark_sent(self):
        if not self.pending or self.pending.get('phase')!='prepared':raise ValueError('venda não preparada ou já enviada')
        self.pending['phase']='sent_pending';self.save()
    def cancel_prepared(self):
        if self.pending and self.pending.get('phase')=='prepared':self.pending=None;self.save();return True
        return False
    def reconcile(self,item_id,count,silver,scope='dialog'):
        p=self.pending
        if not p:return True
        if not {'item_id','quantity','silver_before','net_silver'}<=p.keys():return False
        if item_id!=p['item_id'] or count is None or silver is None:return False
        before=p.get('source_family_count') if scope=='family' else p.get('source_count')
        if before is None:return False
        if before-count!=p['quantity'] or silver-p['silver_before']!=p['net_silver']:return False
        self.pending=None;self.save();return True
    def acknowledge(self):
        self.pending=None;self.save()
