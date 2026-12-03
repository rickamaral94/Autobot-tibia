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
        if decision.vitals_confidence<.9 or decision.hp_percent is None:return False
        box=decision.hp_bar;source='model_region'
        found=red_percent(frame.image,box) if box is not None else None
        if found is None or abs(found-decision.hp_percent)>12:
            if decision.hp_percent<98:return False
            box=locate_full_player_bar(frame.image);source='pixel_header'
            found=red_percent(frame.image,box) if box is not None else None
        if box is None or found is None or abs(found-decision.hp_percent)>12:return False
        self.box=box;self.source=source;self.window=frame.window;self.samples=0;self.last=found;self.armed=False;return True
    def read(self,frame):
        if self.box is None or frame.window!=self.window:self.armed=False;return None
        value=red_percent(frame.image,self.box)
        if value is None:self.armed=False;self.samples=0;return None
        self.samples+=1;self.last=value;self.armed=self.samples>=2
        return value if self.armed else None

def locate_full_player_bar(image):
    """Aprende somente barra cheia no HUD superior esquerdo, com energia azul abaixo."""
    from .models import Rect
    h,w=image.shape[:2];limit_h=max(1,int(h*.2));limit_w=max(1,int(w*.32))
    a=image[:limit_h,:limit_w,:3].astype(np.float32)
    red=(a[:,:,0]>85)&(a[:,:,0]>1.35*a[:,:,1])&(a[:,:,0]>1.25*a[:,:,2])
    blue=(a[:,:,2]>70)&(a[:,:,2]>1.2*a[:,:,0])&(a[:,:,2]>1.05*a[:,:,1])
    minimum=max(40,int(w*.04));candidates={}
    for y in range(1,limit_h-2):
        cols=red[y-1:y+2].any(axis=0);indices=np.flatnonzero(cols)
        if not len(indices):continue
        breaks=np.flatnonzero(np.diff(indices)>max(3,int(w*.003)))
        chunks=np.split(indices,breaks+1)
        for chunk in chunks:
            left,right=int(chunk[0]),int(chunk[-1])+1;width=right-left
            if width<minimum or width>w*.22 or left<w*.035:continue
            rows=red[:,left:right].mean(axis=1)>.35
            if not rows[y]:continue
            top=y;bottom=y+1
            while top>0 and rows[top-1]:top-=1
            while bottom<limit_h and rows[bottom]:bottom+=1
            height=bottom-top
            if not 2<=height<=max(5,h*.04) or width/height<5:continue
            below=blue[bottom:min(limit_h,bottom+max(12,height*3)),left:right]
            strength=float(below.mean(axis=1).max()) if below.size else 0
            if strength<.2:continue
            fill=float(red[top:bottom,left:right].mean())
            if fill<.55:continue
            candidates[(left,top,right,bottom)]=width*fill*strength
    if not candidates:return None
    left,top,right,bottom=max(candidates,key=candidates.get)
    return Rect(x=round(left*1000/w),y=round(top*1000/h),w=round((right-left)*1000/w),h=round((bottom-top)*1000/h))


def terrain_translation(before,after):
    """Deslocamento coerente em várias áreas, excluindo avatar, chat e HUD."""
    if before.shape!=after.shape:return None
    matches=[];h,w=before.shape[:2]
    for x,y,rw,rh in ((.12,.23,.24,.23),(.60,.23,.21,.23),(.12,.48,.22,.17),(.63,.48,.18,.17)):
        left,top,right,bottom=round(x*w),round(y*h),round((x+rw)*w),round((y+rh)*h)
        arrays=[]
        for image in (before,after):
            a=np.asarray(Image.fromarray(image[top:bottom,left:right]).convert('L').resize((96,64)),float)
            arrays.append(a)
        a,b=arrays
        if min(a.std(),b.std())<6:continue
        window=np.outer(np.hanning(64),np.hanning(96));a=(a-a.mean())*window;b=(b-b.mean())*window
        cross=np.fft.fft2(b)*np.fft.fft2(a).conj();cross/=np.maximum(np.abs(cross),1e-9)
        corr=np.abs(np.fft.ifft2(cross));py,px=np.unravel_index(np.argmax(corr),corr.shape);peak=corr[py,px]
        other=corr.copy();ys=(np.arange(py-2,py+3)%64);xs=(np.arange(px-2,px+3)%96);other[np.ix_(ys,xs)]=0
        if peak<.06 or peak<other.max()*2:continue
        dx=(px if px<=48 else px-96)*(right-left)/96;dy=(py if py<=32 else py-64)*(bottom-top)/64
        if 2<=np.hypot(dx,dy)<=min(w,h)*.15:matches.append((dx,dy))
    for dx,dy in matches:
        agreeing=[v for v in matches if np.hypot(v[0]-dx,v[1]-dy)<=max(4,np.hypot(dx,dy)*.25)]
        if len(agreeing)>=2:
            return {'dx':round(float(np.median([v[0] for v in agreeing])),2),'dy':round(float(np.median([v[1] for v in agreeing])),2),'patches':len(agreeing),'source':'terrain_translation'}
    return None
