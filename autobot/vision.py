from __future__ import annotations
import numpy as np
from PIL import Image

def crop(image,box):
    h,w=image.shape[:2];x,y=int(box.x*w/1000),int(box.y*h/1000)
    right,bottom=min(w,int((box.x+box.w)*w/1000)),min(h,int((box.y+box.h)*h/1000))
    return image[y:bottom,x:right,:3]

def distance(a,b):
    if a.shape!=b.shape:return 1.
    a=np.asarray(Image.fromarray(a).resize((64,64)),dtype=np.float32)
    b=np.asarray(Image.fromarray(b).resize((64,64)),dtype=np.float32)
    return float(np.abs(a-b).mean()/255)

def red_percent(image,box):
    im=crop(image,box)
    if im.shape[0]<2 or im.shape[1]<40:return None
    a=im.astype(np.float32);mask=(a[:,:,0]>85)&(a[:,:,0]>1.35*a[:,:,1])&(a[:,:,0]>1.25*a[:,:,2])
    cols=mask.mean(axis=0)>.3
    # Barra horizontal preenchida a partir da esquerda, com tolerância para bordas.
    occupied=np.flatnonzero(cols)
    if not len(occupied) or occupied[0]>im.shape[1]*.12:return None
    end=occupied[-1]+1
    if cols[:end].mean()<.7:return None
    return round(100*end/len(cols),1)

class HealthGuard:
    def __init__(self):self.box=None;self.window=None;self.samples=0;self.last=None;self.armed=False
    def calibrate(self,decision,frame):
        if decision.vitals_confidence<.9 or decision.hp_bar is None or decision.hp_percent is None:return False
        found=red_percent(frame.image,decision.hp_bar)
        if found is None or abs(found-decision.hp_percent)>12:return False
        self.box=decision.hp_bar;self.window=frame.window;self.samples=0;self.last=found;self.armed=False;return True
    def read(self,frame):
        if self.box is None or frame.window!=self.window:self.armed=False;return None
        value=red_percent(frame.image,self.box)
        if value is None:self.armed=False;self.samples=0;return None
        self.samples+=1;self.last=value;self.armed=self.samples>=2
        return value if self.armed else None
