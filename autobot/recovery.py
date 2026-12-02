"""Memória curta de destinos sem efeito; nunca fabrica um clique de recuperação."""
from .models import Rect
from .vision import crop,distance


def near_rejected(x,y,targets):
    return any((x-t['x'])**2+(y-t['y'])**2<=90**2 for t in targets)


def world_distance(a,b):
    # Exclui HUD, relógio e minimapa: animação de interface não comprova movimento.
    region=Rect(x=80,y=230,w=650,h=540)
    return distance(crop(a,region),crop(b,region))


class Recovery:
    def __init__(self):self.pending=None;self.avoided=[];self.failures=0
    def sent(self,d,frame):
        if d.action in ('move','retreat','gather','harvest','attack','loot','mount'):
            self.pending=(d,frame.image.copy(),dict(frame.window))
    def observe(self,frame):
        if self.pending is None:return None
        d,image,window=self.pending;self.pending=None
        if window!=frame.window:
            self.avoided=[];self.failures=0;return {'result':'geometry_changed'}
        delta=world_distance(image,frame.image)
        if delta>=.012:
            self.avoided=[];self.failures=0;return {'result':'world_changed','distance':round(delta,5)}
        self.failures+=1
        self.avoided.append({'x':d.x,'y':d.y,'action':d.action,'label':d.target_label})
        self.avoided=self.avoided[-8:]
        return {'result':'unconfirmed','distance':round(delta,5),'failed_action':d.action,'x':d.x,'y':d.y,'attempt':self.failures}
    def context(self):
        return {'navigation_only':bool(self.avoided),'avoid_targets':list(self.avoided),'failures':self.failures}
    def rejects(self,d):
        return d.action!='wait' and near_rejected(d.x,d.y,self.avoided)
