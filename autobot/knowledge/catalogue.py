from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import gzip
import hashlib
import io
import json
from pathlib import Path
import unicodedata
from urllib.parse import quote

DATA = Path(__file__).parent / 'data'


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold()) if not unicodedata.combining(c)).strip()


class Catalogue:
    def __init__(self, directory=DATA):
        self.directory = Path(directory)
        self.manifest = json.loads((self.directory/'manifest.json').read_text(encoding='utf-8'))
        raw = (self.directory/'catalogue.json.gz').read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.manifest['catalogue_sha256']:
            raise ValueError('base de conhecimento corrompida')
        self.data = json.loads(gzip.decompress(raw))
        if self.data['schema'] != 1:
            raise ValueError('versão da base de conhecimento não suportada')
        self.tables = {}
        for kind, key in [('equipment','items'),('creatures','creatures'),('hunts','hunts'),('imbuements','imbuements'),('proficiency','proficiency')]:
            rows = self.data[key].get(key, [])
            if isinstance(rows, dict):
                rows = list(rows.values())
            self.tables[kind] = {normalized(r['name']):r for r in rows}
        self.tables['items'] = {normalized(name):{'name':name, 'coverage':'name_only'} for name in self.data['item_index']}
        self.tables['potions'] = {normalized(r['name']):r for r in self.data['potions']}
        self.tables['markers'] = {str(i):dict(r, name=r.get('description') or r['icon']) for i,r in enumerate(self.data['markers'])}
        for kind in ('equipment','potions'):
            for key,r in self.tables[kind].items():
                self.tables['items'][key] = dict(r, coverage=kind)

    def summary(self):
        return {**deepcopy(self.manifest), 'counts':{**self.manifest['counts'],
            'items_searchable':len(self.tables['items']), 'imbuements':len(self.tables['imbuements'])},
            'advisory_only':True, 'basis':'Tibia oficial; diferenças de versão e OT precisam ser confirmadas',
            'prices':'Referência de NPC não é cotação de market. Zero e desconhecido são distintos.',
            'licenses':['TibiaWiki e contribuidores: CC BY-SA; veja ATTRIBUTION.txt', 'TibiaMaps: MIT'],
            'map_bounds':deepcopy(self.data['bounds'])}

    def _annotate(self, kind, row):
        result = deepcopy(row)
        result['advisory_only'] = True
        result['kind'] = kind
        dataset={'equipment':'items','items':'names'}.get(kind,kind)
        if kind=='items' and row.get('coverage')=='equipment':dataset='items'
        result['data_source']=deepcopy(row.get('source') or self.data['sources'].get(dataset,{}))
        if row.get('wikiUrl'):
            result['wiki_url']=row['wikiUrl']
        elif row.get('wiki') or row.get('rev'):
            title=row.get('wiki') or row['name']
            result['wiki_url']='https://tibia.fandom.com/wiki/'+quote(title.replace(' ','_'),safe='')
        if row.get('rev'):
            result['wiki_revision_url']='https://tibia.fandom.com/index.php?oldid='+str(row['rev'])
        if kind == 'creatures':
            loot = row.get('loot')
            result['npc_loot_estimate'] = sum(d[1]*d[2] for d in loot['drops']) if loot else None
            result['loot_sample_kills'] = loot.get('kills') if loot else None
            result['estimate_limits'] = 'Estimativa das estatísticas da wiki; não inclui custos, market, buffs nem todo loot.'
        return result

    def search(self, kind='items', text='', limit=30, offset=0):
        if kind not in self.tables:
            raise ValueError('categoria de conhecimento inválida')
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000 or len(text)>120:
            raise ValueError('limite/filtro inválido')
        q = normalized(text)
        found = [r for r in self.tables[kind].values() if q in normalized(r['name'])]
        found.sort(key=lambda r:(normalized(r['name'])!=q,normalized(r['name'])))
        return {'total':len(found),'offset':offset,'limit':limit,
                'results':[self._annotate(kind,r) for r in found[offset:offset+limit]],
                'next_offset':offset+limit if offset+limit<len(found) else None}

    def get(self, kind, name):
        if kind not in self.tables:
            raise ValueError('categoria de conhecimento inválida')
        row=self.tables[kind].get(normalized(name))
        return self._annotate(kind,row) if row is not None else None

    def nearby(self, x, y, z, radius=100, limit=30):
        if not (0<=x<=65535 and 0<=y<=65535 and 0<=z<=15 and 1<=radius<=1000 and 1<=limit<=100):
            raise ValueError('coordenadas/raio inválidos')
        rows=[]
        for row in self.tables['markers'].values():
            distance=max(abs(row['x']-x),abs(row['y']-y))
            if row['z']==z and distance<=radius:
                rows.append(dict(row,distance=distance))
        rows.sort(key=lambda r:(r['distance'],r['name']))
        return {'results':rows[:limit], 'total':len(rows), 'advisory_only':True,
                'warning':'Marcadores e mapa não comprovam acesso, PZ, passagem livre ou rota segura.'}

    def map_png(self, x, y, z, size=256, scale=2):
        from PIL import Image
        if not(0<=x<=65535 and 0<=y<=65535 and 0<=z<=15 and 64<=size<=512 and 1<=scale<=3):
            raise ValueError('recorte de mapa inválido')
        bounds=self.data['bounds']
        path=self.directory/f'floor-{z:02d}-map.png'
        with Image.open(path) as img:
            px,py=x-bounds['xMin'],y-bounds['yMin']
            if not(0<=px<img.width and 0<=py<img.height):
                raise ValueError('coordenada fora do mapa de referência')
            crop=img.crop((px-size//2,py-size//2,px+size//2,py+size//2)).convert('RGB')
            crop=crop.resize((size*scale,size*scale),Image.Resampling.NEAREST)
            out=io.BytesIO();crop.save(out,format='PNG');return out.getvalue()


@lru_cache(maxsize=1)
def catalogue():
    return Catalogue()
