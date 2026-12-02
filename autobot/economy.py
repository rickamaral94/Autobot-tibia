from __future__ import annotations
from datetime import datetime,timezone
import gzip
import io
import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request
import urllib.error

HOSTS={'americas':'west.albion-online-data.com','europe':'europe.albion-online-data.com','asia':'east.albion-online-data.com'}
CITIES=['Bridgewatch','Caerleon','Fort Sterling','Lymhurst','Martlock','Thetford','Brecilien']
class MarketClient:
    def __init__(self,opener=urllib.request.urlopen,clock=time.time):
        self.opener=opener;self.clock=clock;self.lock=threading.Lock();self.cache={};self.next_request=0
    def prices(self,ids,server='americas',cities=None):
        if server not in HOSTS or not ids or len(ids)>30 or any(not re.fullmatch('[A-Z0-9_@.-]{2,150}',x) for x in ids):raise ValueError('consulta de itens/servidor inválida')
        cities=cities or CITIES
        if any(c not in CITIES for c in cities):raise ValueError('cidade inválida')
        key=(server,tuple(sorted(ids)),tuple(cities));now=self.clock()
        with self.lock:
            cached=self.cache.get(key)
            if cached and now-cached[0]<60:return cached[1]
            if now<self.next_request:raise ValueError('aguarde o limite de consultas do serviço de preços')
            self.next_request=now+1
            path=urllib.parse.quote(','.join(sorted(set(ids))),safe=',@_')
            url=f'https://{HOSTS[server]}/api/v2/stats/prices/{path}.json?'+urllib.parse.urlencode({'locations':','.join(cities),'qualities':'1,2,3,4,5'})
            if len(url)>3900:raise ValueError('consulta longa; reduza a lista de itens')
            req=urllib.request.Request(url,headers={'Accept-Encoding':'gzip','User-Agent':'AutobotAlbion/1.0'})
            try:
                with self.opener(req,timeout=12) as r:
                    raw=r.read(2000001)
                    if len(raw)>2000000:raise ValueError('resposta de preços excessiva')
                    if r.headers.get('Content-Encoding')=='gzip':
                        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as z:raw=z.read(5000001)
                        if len(raw)>5000000:raise ValueError('resposta descomprimida excessiva')
            except urllib.error.HTTPError as exc:
                if exc.code==429:
                    try:self.next_request=max(now+300,float(exc.headers.get('RateLimit-Reset',now+300)))
                    except (TypeError,ValueError):self.next_request=now+300
                    raise ValueError('serviço limitou consultas; aguarde antes de consultar novamente') from exc
                raise ValueError(f'preços indisponíveis: HTTP {exc.code}') from exc
            data=json.loads(raw)
            if not isinstance(data,list):raise ValueError('formato de preços inválido')
            rows=[]
            for row in data[:5000]:
                if row.get('item_id') not in ids or row.get('city') not in cities:continue
                out={k:row.get(k) for k in ('item_id','city','quality','sell_price_min','buy_price_max','sell_price_min_date','buy_price_max_date')}
                for field in ('sell_price_min','buy_price_max'):
                    n=out[field];out[field]=n if isinstance(n,(int,float)) and math.isfinite(n) and n>0 else None
                rows.append(out)
            result={'server':server,'fetched_at':now,'rows':rows,'notice':'Preços de colaboradores; confira a data de cada ordem. Ausência não é zero. Nenhuma ordem será enviada ao jogo.'}
            self.cache[key]=(now,result)
            while len(self.cache)>50:self.cache.pop(next(iter(self.cache)))
            return result

def recipe_plan(knowledge,item_id,quantity=1,return_rate=0,station_fee=None,recipe_index=0):
    if item_id not in knowledge.by_id:raise ValueError('item ausente no catálogo')
    if isinstance(quantity,bool) or not isinstance(quantity,int) or not 1<=quantity<=10000:raise ValueError('quantidade inválida')
    if not isinstance(return_rate,(int,float)) or not math.isfinite(return_rate) or not 0<=return_rate<1:raise ValueError('retorno deve estar entre 0 e 1')
    if station_fee is not None and (not isinstance(station_fee,(int,float)) or not math.isfinite(station_fee) or station_fee<0):raise ValueError('taxa inválida')
    item=knowledge.by_id[item_id];recipes=item['recipes']
    if isinstance(recipe_index,bool) or not isinstance(recipe_index,int) or not 0<=recipe_index<len(recipes):raise ValueError('receita ausente ou alternativa inválida')
    recipe=recipes[recipe_index];batch=math.ceil(quantity/recipe.get('output_count',1));materials=[]
    for r in recipe['materials']:
        n=r.get('count');gross=n*batch if n is not None else None
        materials.append({'id':r['id'],'gross':gross,'expected_net':gross*(1-return_rate) if gross is not None else None})
    return {'item_id':item_id,'quantity_requested':quantity,'batches':batch,'materials':materials,'return_rate_input':return_rate,
            'station_fee_input':station_fee,'known_silver_requirement':recipe['silver']*batch if recipe['silver'] is not None else None,
            'source_date':knowledge.manifest['source_date'],'execution':False,'notice':'Retorno informado é uma expectativa, não reduz os materiais necessários para iniciar. Taxa ausente permanece desconhecida; lucro não é garantido.'}
