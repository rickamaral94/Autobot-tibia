"""Região observada e mudanças de zona separadas do objetivo persistente."""
import re
from .ocr import normal


def zone_from_text(text,knowledge):
    found={}
    for line in text.splitlines():
        line=re.sub(r'\b\d{1,2}:\d{2}\b','',line).strip(' ▽▼vV<>[]| ')
        z=knowledge.resolve_zone(line)
        if z:found[z['id']]=z['name']
    return next(iter(found.values())) if len(found)==1 else None

class ZoneTracker:
    def __init__(self,knowledge):self.k=knowledge;self.current=None;self.candidate=None;self.count=0
    def observe(self,name,native=False):
        z=self.k.resolve_zone(name) if name else None
        if not z:return self.current
        name=z['name']
        if self.current is None or name==self.current or native:
            self.current=name;self.candidate=None;self.count=0;return name
        if name!=self.candidate:self.candidate=name;self.count=0
        self.count+=1
        if self.count>=2:self.current=name;self.candidate=None;self.count=0
        return self.current
