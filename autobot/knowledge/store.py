from collections import deque
import json
import gzip
import hashlib
from pathlib import Path
import unicodedata

ROOT=Path(__file__).parent/'data'
def normalize(text):return ''.join(c for c in unicodedata.normalize('NFKD',str(text).casefold()) if not unicodedata.combining(c)).strip()

class Knowledge:
    def __init__(self,root=ROOT):
        self.root=Path(root);self.manifest=json.loads((self.root/'manifest.json').read_text(encoding='utf-8'))
        self.items=self._load('items')
        self.zones=self._load('zones')
        self.mobs=self._load('mobs')
        self.abilities=self._load('abilities')
        self.guides=json.loads((self.root/'guides.json').read_text(encoding='utf-8'))
        self.by_id={x['id']:x for x in self.items};self.zone_ids={x['id']:x for x in self.zones}
        self.zone_names={}
        for z in self.zones:self.zone_names.setdefault(normalize(z['name']),[]).append(z)
    def _load(self,name):
        path=self.root/(name+'.json.gz')
        expected=self.manifest.get('dataset_sha256',{}).get(path.name)
        if not expected or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('catálogo com integridade inválida: '+name)
        with gzip.open(path,'rb') as stream:raw=stream.read(40000001)
        if len(raw)>40000000:raise ValueError('catálogo excede limite')
        return json.loads(raw)
    def search(self,kind,q='',limit=30,offset=0):
        if kind not in ('items','zones','mobs','guides','abilities'):raise ValueError('categoria desconhecida')
        rows=getattr(self,kind);needle=normalize(q)
        found=[r for r in rows if needle in normalize(' '.join(str(r.get(k,'')) for k in ('id','name','en','faction','biome','title','text')))]
        limit=min(100,max(1,int(limit)));offset=max(0,int(offset))
        return {'total':len(found),'rows':found[offset:offset+limit],'source_date':self.manifest['source_date']}
    def resolve_zone(self,value):
        if value in self.zone_ids:return self.zone_ids[value]
        matches=self.zone_names.get(normalize(value),[])
        return matches[0] if len(matches)==1 else None
    def route(self,start,end,allowed=('blue','yellow')):
        a=self.resolve_zone(start);b=self.resolve_zone(end)
        if not a or not b:raise ValueError('zona ausente ou nome ambíguo no atlas')
        allowed=set(allowed);queue=deque([a['id']]);parents={a['id']:None}
        while queue:
            current=queue.popleft()
            if current==b['id']:
                ids=[]
                while current is not None:ids.append(current);current=parents[current]
                return [self.zone_ids[x] for x in reversed(ids)]
            for e in self.zone_ids[current]['exits']:
                z=self.zone_ids[e['to']]
                if z['id'] not in parents and not e['restricted'] and not z['dynamic'] and z['zone_color'] in allowed:
                    parents[z['id']]=current;queue.append(z['id'])
        raise ValueError('sem rota estática permitida; conexões dinâmicas ou perigosas não serão inventadas')
    def context(self,settings,zone=None):
        current=self.resolve_zone(zone) if zone else None
        out={'activity':settings.activity,'guidance':[g for g in self.guides if settings.activity in g.get('activities',[])][:2],
             'source_date':self.manifest['source_date']}
        if current:
            out['zone']={k:current[k] for k in ('id','name','zone_color','biome','dynamic','resources')}
            out['neighbor_zones']=[{'name':self.zone_ids[e['to']]['name'],'zone_color':self.zone_ids[e['to']]['zone_color']} for e in current['exits'] if not e['restricted']]
        destination=settings.destination or (settings.home if settings.activity=='return' else '')
        if current and destination:
            try:
                out['route']=[{'id':z['id'],'name':z['name']} for z in self.route(current['id'],destination,settings.allowed_zones)]
                if len(out['route'])>1:
                    nxt=out['route'][1];edge=next((e for e in current['exits'] if e['to']==nxt['id'] and not e['restricted']),None)
                    if edge:out['next_exit']={'zone':nxt['name'],'static_position':edge.get('pos'),'instruction':'aproximar a saída nomeada e conferir o destino antes de atravessar'}
            except ValueError as exc:out['route_blocker']=str(exc)
        return out
    def nearest_city(self,start,allowed=('blue','yellow')):
        origin=self.resolve_zone(start)
        if not origin:return None
        queue=deque([(origin['id'],0)]);seen={origin['id']}
        while queue:
            ident,hops=queue.popleft();z=self.zone_ids[ident]
            if 'CITY' in z['type'] and z['zone_color'] in allowed:return z
            if hops>=12:continue
            for e in z['exits']:
                n=self.zone_ids[e['to']]
                if n['id'] not in seen and not e['restricted'] and not n['dynamic'] and n['zone_color'] in allowed:seen.add(n['id']);queue.append((n['id'],hops+1))
        return None
    def recommend_area(self,start,resources,max_tier=3,allowed=('blue','yellow')):
        origin=self.resolve_zone(start)
        if not origin:return None
        wanted={r.upper() for r in resources};queue=deque([(origin['id'],0)]);seen={origin['id']}
        while queue:
            ident,hops=queue.popleft();z=self.zone_ids[ident]
            matches=[r for r in z['resources'] if r['type'] in wanted and r['tier'] is not None and r['tier']<=max_tier and (r['template_count'] or 0)>0]
            if matches and 'CITY' not in z['type'] and not z['dynamic'] and z['zone_color'] in allowed:return z
            if hops>=6:continue
            for e in z['exits']:
                n=self.zone_ids[e['to']]
                if n['id'] not in seen and not e['restricted'] and not n['dynamic'] and n['zone_color'] in allowed:seen.add(n['id']);queue.append((n['id'],hops+1))
        return None
