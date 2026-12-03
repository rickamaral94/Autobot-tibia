"""Exporta metadados factuais existentes; não inclui imagens nem código do jogo."""
from pathlib import Path
import gzip,json,hashlib,argparse
ROOT=Path(__file__).resolve().parents[2]
def export(out):
    source=ROOT/'autobot/knowledge/data';manifest=json.loads((source/'manifest.json').read_text())
    def read(name):
        p=source/(name+'.json.gz')
        if hashlib.sha256(p.read_bytes()).hexdigest()!=manifest['dataset_sha256'][p.name]:raise ValueError('catálogo inválido: '+name)
        return json.loads(gzip.decompress(p.read_bytes()))
    items=read('items');zones=read('zones')
    data={'source':manifest,'items':[{k:i.get(k) for k in ('id','name','en','kind','tier','slot','harvests','category','subcategory')} for i in items],
          'zones':[{k:z.get(k) for k in ('id','name','zone_color','dynamic','exits')} for z in zones]}
    out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(gzip.compress(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode(),mtime=0))
    print(json.dumps({'items':len(items),'zones':len(zones),'file':str(out),'bytes':out.stat().st_size}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);export(p.parse_args().output)
