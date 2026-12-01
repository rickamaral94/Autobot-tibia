"""Importa fatos de fontes públicas; nunca é executado pelo laço de jogo.

Snapshots ficam fixados por commit. A API adicional é capturada com data e SHA256.
Sem imagens de itens, descrições de wiki ou código externo executável.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
GEAR_COMMIT = 'a29fd487263159ad300c6ea6c0ee892860935e94'
MAP_COMMIT = '3cf5dff5791dee70fda70525b05cf928fe20bafd'
GEAR = f'https://raw.githubusercontent.com/adamgalon/tibia-equipment-optimizer/{GEAR_COMMIT}/data/'
MAPS = f'https://raw.githubusercontent.com/tibiamaps/tibia-map-data/{MAP_COMMIT}/'
API = 'https://tibiadata.bytewizards.de/api/v1/items/'


def fetch(url, cache):
    p = cache / hashlib.sha256(url.encode()).hexdigest()
    if p.exists():
        return p.read_bytes()
    request = urllib.request.Request(url, headers={'User-Agent': 'AutobotTibia-Knowledge/0.3.7 (offline snapshot importer)'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(20_000_001)
            break
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2: raise
            time.sleep(1 + attempt)
    if len(raw) > 20_000_000:
        raise ValueError('fonte excede 20 MB: ' + url)
    p.write_bytes(raw)
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'autobot/knowledge/data')
    parser.add_argument('--cache', type=Path, default=ROOT/'build/knowledge-cache')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True); args.cache.mkdir(parents=True, exist_ok=True)
    fetched = datetime.now(timezone.utc).isoformat()
    urls = {key: GEAR+key+'.json' for key in ('items','creatures','hunts','imbuements','proficiency')}
    urls.update(markers=MAPS+'data/markers.json', bounds=MAPS+'data/bounds.json', names=API+'list')
    def load(kv):
        key,url=kv;raw=fetch(url,args.cache)
        print(f'{key}: {len(raw)} bytes',flush=True)
        return key, json.loads(raw), {'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'captured_at':fetched}
    with ThreadPoolExecutor(max_workers=4) as pool:
        loaded=list(pool.map(load,urls.items()))
    values={k:v for k,v,_ in loaded};sources={k:s for k,_,s in loaded}
    names=values['names']
    if not isinstance(names,list) or not all(isinstance(n,str) for n in names):
        raise ValueError('índice de itens inválido')
    potion_names=[n for n in names if 'potion' in n.lower()]
    if len(potion_names)>150: raise ValueError('quantidade de poções inesperada')
    def potion(name):
        url=API+urllib.parse.quote(name,safe='');raw=fetch(url,args.cache);d=json.loads(raw)
        fields=('name','actualName','itemIds','primaryType','secondaryType','levelRequired','vocation','weight','npcPrice','npcValue','stackable','marketable','wikiUrl','lastUpdated')
        out={k:d[k] for k in fields if d.get(k) is not None}
        # Apenas intervalos numéricos de restauração, sem copiar o texto dos artigos.
        notes=' '.join(e['value'] for e in d.get('additionalAttributes',{}).get('entries',[]) if e.get('key')=='notes')
        clean=re.sub(r"'{2,}",'',notes)
        ranges=re.findall(r'(?:restores|between)\s+(\d+)\s+(?:and|to|-)\s+(\d+)\s+(Hit Points|Mana)',clean,re.I)
        out['restores']={('hp' if unit.lower()=='hit points' else 'mana'):[int(a),int(b)] for a,b,unit in ranges}
        out['source']={'url':url,'sha256':hashlib.sha256(raw).hexdigest(),'captured_at':fetched}
        print('poção: '+name,flush=True)
        return out
    with ThreadPoolExecutor(max_workers=2) as pool:
        potions=list(pool.map(potion,potion_names))
    catalogue={'schema':1,'captured_at':fetched,'sources':sources,'items':values['items'],
               'creatures':values['creatures'],'hunts':values['hunts'],
               'imbuements':values['imbuements'],'proficiency':values['proficiency'],
               'item_index':names,'potions':potions,'markers':values['markers'],'bounds':values['bounds']}
    encoded=json.dumps(catalogue,ensure_ascii=False,separators=(',',':')).encode()
    packed=gzip.compress(encoded,mtime=0)
    (args.output/'catalogue.json.gz').write_bytes(packed)
    def floor(z):
        name=f'floor-{z:02d}-map.png'; raw=fetch(MAPS+'data/'+name,args.cache)
        (args.output/name).write_bytes(raw)
        return name,hashlib.sha256(raw).hexdigest()
    with ThreadPoolExecutor(max_workers=4) as pool: floors=dict(pool.map(floor,range(16)))
    license_raw=fetch(MAPS+'LICENSE-MIT.txt',args.cache)
    (args.output/'LICENSE-TIBIAMAPS.txt').write_bytes(license_raw)
    manifest={'schema':1,'captured_at':fetched,'catalogue_sha256':hashlib.sha256(packed).hexdigest(),
              'sources':sources,'map_commit':MAP_COMMIT,'equipment_commit':GEAR_COMMIT,'map_files':floors,
              'counts':{'item_index':len(names),'equipment':len(values['items']['items']),
                        'creatures':len(values['creatures']['creatures']),'hunts':len(values['hunts']['hunts']),
                        'potions':len(potions),'markers':len(values['markers']),'floors':len(floors)}}
    (args.output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(manifest['counts']),flush=True)

if __name__=='__main__':main()
