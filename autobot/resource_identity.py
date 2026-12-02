"""Identidade de árvores por nome literal, derivada do catálogo de materiais."""
from .knowledge.store import normalize

class NamedResource:
    def __init__(self,knowledge):
        self.aliases={}
        for tier in range(1,9):
            item=knowledge.by_id.get(f'T{tier}_WOOD')
            if not item:continue
            names={normalize(item['name']),normalize(item['en'])}
            pt=normalize(item['name']);en=normalize(item['en'])
            if pt.startswith('troncos de '):names.add(pt[len('troncos de '):])
            if tier>=2 and en.endswith(' logs'):names.add(en[:-5]);names.add(en[:-5]+' tree')
            for name in names:self.aliases.setdefault(name,[]).append(tier)
    def resolve(self,text):
        found={}
        for line in text.splitlines():
            key=normalize(line)
            tiers=self.aliases.get(key,[])
            if len(tiers)==1:found[tiers[0]]=key
        if len(found)!=1:return None
        tier,label=next(iter(found.items()))
        return {'resource_type':'wood','tier':tier,'label':label,'source':'literal_catalogue_node_name'}
