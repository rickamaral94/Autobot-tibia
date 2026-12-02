"""Extrai fatos do dump público do cliente; revisão fixada para reprodução."""
from pathlib import Path
import argparse
import hashlib
import gzip
import json
import re
import urllib.request

REVISION='d277a5cf8a76535f1dccadbf35b36350ae2665aa'
FILES={'items':'items.json','names':'formatted/items.json','locations':'formatted/world.json','world':'cluster/world.json','rules':'worldsettings.json','mobs':'mobs.json','resources':'resources.json','abilities':'spells.json'}
EXPECTED={'items':'f131d5784d00c4015d6c819ba1a9949fc11159b1','names':'f27a59d59b49f0dd41afbe5b98aadc1f84f78871','locations':'fe26ea52199d0400ca3e160d6355d8ebe6e521e6','world':'93b582f110cae0eb52e18fb91c1b2c2e2fcffd67','rules':'d1a55cde2f7887a14087997d4df01063946776ec','mobs':'4e687cbcea5c78b9f5b59a984548fa2762693257','resources':'16e4644ddbb4d95a1e325c64b9ad902ef45e2a1a','abilities':'5fb8ade378de24af6972094a3b330715b52276de'}
ROOT=Path(__file__).resolve().parents[1]

def many(value):return value if isinstance(value,list) else [value] if isinstance(value,dict) else []
def number(v):
    try:return float(v)
    except (TypeError,ValueError):return None

def build(source,output):
    data={};provenance={}
    for key,file in FILES.items():
        p=source/file.replace('/','-')
        # A cópia local pode usar world.json para o world completo.
        if not p.exists() and key=='world':p=source/'world.json'
        raw=p.read_bytes()
        blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        if blob!=EXPECTED[key]:raise ValueError('fonte não corresponde à revisão fixada: '+file)
        data[key]=json.loads(raw)
        provenance[key]={'path':file,'sha256':hashlib.sha256(raw).hexdigest(),'url':f'https://github.com/ao-data/ao-bin-dumps/blob/{REVISION}/{file}'}
    names={r['UniqueName']:r for r in data['names']}
    definitions={}
    for kind,rows in data['items']['items'].items():
        for row in many(rows):
            if '@uniquename' in row:definitions[row['@uniquename']]=(kind,row)
    ids=set(names)
    def recipes(value):
        out=[]
        for req in many(value):
            materials=[]
            for mat in many(req.get('craftresource')):
                ident=mat.get('@uniquename');level=mat.get('@enchantmentlevel')
                if level and f'{ident}@{level}' in ids:ident=f'{ident}@{level}'
                if ident:materials.append({'id':ident,'count':number(mat.get('@count'))})
            out.append({'materials':materials,'silver':number(req.get('@silver')),'seconds':number(req.get('@time')),'focus':number(req.get('@craftingfocus')),'output_count':number(req.get('@amountcrafted')) or 1})
        return out
    items=[]
    for ident,row in names.items():
        base,_,ench=ident.partition('@');kind,raw=definitions.get(base,('unknown',{}));props=raw
        if ench:
            for e in many(raw.get('enchantments',{}).get('enchantment')):
                if e.get('@enchantmentlevel')==ench:props={**raw,**e};break
        n=row.get('LocalizedNames') or {}
        items.append({'id':ident,'name':n.get('PT-BR') or n.get('EN-US') or ident,'en':n.get('EN-US') or ident,'kind':kind,
            'tier':number(raw.get('@tier')),'enchantment':int(ench) if ench.isdigit() else 0,
            'category':raw.get('@shopcategory'),'subcategory':raw.get('@shopsubcategory1'),
            'slot':raw.get('@slottype'),'item_power':number(props.get('@itempower')),
            'weight':number(raw.get('@weight')),'max_stack':number(raw.get('@maxstacksize')),
            'stats':{k[1:]:props[k] for k in ('@physicalarmor','@magicresistance','@hitpointsmax','@energymax','@attackdamage','@attackspeed','@attackrange','@healbonus','@magiccooldownreduction','@movespeedbonus','@hitpointsregenerationbonus','@energyregenerationbonus') if k in props},
            'recipes':recipes(props.get('craftingrequirements')),'harvests':raw.get('canharvest',{}).get('@resourcetype') if isinstance(raw.get('canharvest'),dict) else None})
    rules=data['rules']['AO-WorldSettings']
    types={r['@name']:r.get('@archetype') for r in rules['clustertypes']['clustertype']}
    archetypes={r['@name']:r for r in rules['archetypes']['archetype']}
    world=data['world']['world']['clusters']['cluster']
    zones=[]
    for c in world:
        if c.get('@enabled')!='true' or 'DEBUG' in c.get('@type','').upper() or c.get('@id')=='Debug':continue
        ct=c.get('@type','');arch=archetypes.get(types.get(ct),{});risk=arch.get('@pvpwarningtype','unknown');risk='blue' if risk=='safe' else risk
        match=re.search(r'_(FR|SW|ST|MN|HL)_',c.get('@file',''));biome={'FR':'forest','SW':'swamp','ST':'steppe','MN':'mountain','HL':'highlands'}.get(match.group(1)) if match else None
        pos=c.get('@worldmapposition');pos=[float(v) for v in pos.split()] if pos else None
        exits=[]
        for e in many((c.get('exits') or {}).get('exit')):
            target=e.get('@targetid','').rsplit('@',1)
            if e.get('@targettype')=='Cluster' and len(target)==2:
                exits.append({'to':target[1],'exit_id':e.get('@id'),'pos':e.get('@pos'),'restricted':e.get('@restricted')=='true'})
        resources=[{'type':r.get('@name'),'tier':number(r.get('@tier')),'template_count':number(r.get('@count'))} for r in many((c.get('distribution') or {}).get('resource'))]
        dynamic=any(v in ct.upper() for v in ('MIST','AVALON','RANDOM','EXPEDITION','ARENA','HELL')) or not pos and bool(re.search('DUNGEON|ISLAND|HIDEOUT',ct,re.I))
        zones.append({'id':c['@id'],'name':c.get('@displayname') or c['@id'],'type':ct,'zone_color':risk,'biome':biome,'position':pos,'dynamic':dynamic,
            'exits':exits,'resources':resources,'markers':[{'type':m.get('@type'),'pos':m.get('@pos')} for m in many((c.get('minimapmarkers') or {}).get('marker'))]})
    valid={z['id'] for z in zones}
    for z in zones:z['exits']=[e for e in z['exits'] if e['to'] in valid]
    mobs=[]
    for m in data['mobs']['Mobs']['Mob']:
        mobs.append({'id':m.get('@uniquename'),'tier':number(m.get('@tier')),'rank':m.get('@mobtypecategory'),'faction':m.get('@faction'),'hp':number(m.get('@hitpointsmax'))})
    abilities=[]
    for kind,rows in data['abilities']['spells'].items():
        for row in many(rows):
            if '@uniquename' not in row:continue
            abilities.append({'id':row['@uniquename'],'kind':kind,'target':row.get('@target'),'category':row.get('@category'),
                'casting_time':number(row.get('@castingtime')),'recast_delay':number(row.get('@recastdelay')),'energy_usage':number(row.get('@energyusage')),'cast_range':number(row.get('@castrange'))})
    output.mkdir(parents=True,exist_ok=True)
    for name,rows in [('items',items),('zones',zones),('mobs',mobs),('abilities',abilities)]:
        raw=json.dumps(rows,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        (output/(name+'.json.gz')).write_bytes(gzip.compress(raw,mtime=0))
    summary={'revision':REVISION,'source_date':'2026-11-26','compiled_at':'2026-12-02','server':'americas','counts':{'items':len(items),'zones':len(zones),'mobs':len(mobs),'abilities':len(abilities),'recipes':sum(bool(x['recipes']) for x in items),'exits':sum(len(z['exits']) for z in zones)},'sources':provenance,
        'dataset_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in output.glob('*.json.gz')},'notice':'Metadados factuais do cliente, direitos do jogo de Sandbox Interactive. Sem imagens, descrições ou código do cliente. Recursos e posições são referência de template; não representam estado ao vivo. Conexões dinâmicas não são rotas permanentes.'}
    (output/'manifest.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');return summary['counts']

def main():
    p=argparse.ArgumentParser();p.add_argument('--source-dir',type=Path,required=True);a=p.parse_args()
    a.source_dir.mkdir(parents=True,exist_ok=True)
    for file in FILES.values():
        path=a.source_dir/file.replace('/','-')
        if not path.exists() and not (file=='cluster/world.json' and (a.source_dir/'world.json').exists()):
            with urllib.request.urlopen(f'https://raw.githubusercontent.com/ao-data/ao-bin-dumps/{REVISION}/{file}',timeout=60) as r:raw=r.read(40*1024*1024)
            path.write_bytes(raw)
    print(json.dumps(build(a.source_dir,ROOT/'autobot/knowledge/data')))
if __name__=='__main__':main()
