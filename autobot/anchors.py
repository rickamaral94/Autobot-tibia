"""Candidatos de controles por geometria. Um candidato nunca autoriza um clique."""
from dataclasses import dataclass
import numpy as np
from PIL import Image
from .models import Rect

@dataclass
class ControlCandidate:
    region:Rect
    score:float
    source:str='ability_ring'


def ability_controls(image,limit=14):
    h0,w0=image.shape[:2];width=min(640,w0);height=round(h0*width/w0)
    a=np.asarray(Image.fromarray(image).resize((width,height)),dtype=float)
    gray=a.mean(axis=2);edge=np.hypot(np.gradient(gray,axis=0),np.gradient(gray,axis=1))
    # A área é uma busca ampla; posições finais vêm das bordas observadas.
    x0,x1=round(width*.12),round(width*.87);y0,y1=round(height*.73),height-8
    yy,xx=np.mgrid[y0:y1,x0:x1];best=np.zeros(xx.shape);radii=np.zeros(xx.shape,int)
    angles=np.arange(32)*2*np.pi/32
    for radius in range(max(7,round(height*.025)),max(9,round(height*.048))+1,2):
        score=np.zeros(xx.shape);coverage=np.zeros(xx.shape)
        for angle in angles:
            x=np.clip(xx+round(np.cos(angle)*radius),0,width-1);y=np.clip(yy+round(np.sin(angle)*radius),0,height-1)
            sample=edge[y,x];score+=sample;coverage+=sample>12
        score/=len(angles);score*=(coverage/len(angles))**2
        better=score>best;best[better]=score[better];radii[better]=radius
    found=[]
    for _ in range(90):
        pos=np.unravel_index(np.argmax(best),best.shape);score=float(best[pos])
        if score<7:break
        cy,cx=pos[0]+y0,pos[1]+x0;r=int(radii[pos]);found.append((cx,cy,r,score))
        best[(xx-cx)**2+(yy-cy)**2<(r*.9)**2]=0
    # Um botão isolado na paisagem não forma uma barra de habilidades.
    rows=[]
    for x,y,r,score in found:
        support=sum(abs(y-by)<max(r,br)*.65 and abs(r-br)<max(r,br)*.45 for bx,by,br,bs in found)
        if support>=4:rows.append((x,y,r,score,support))
    # Concentra a inspeção na barra mais baixa, ordenada da esquerda para a direita.
    if not rows:return []
    bottom=max(y for x,y,r,s,n in rows)
    rows=[v for v in rows if abs(v[1]-bottom)<max(v[2]*1.4,height*.03)]
    selected=[]
    for v in sorted(rows,key=lambda v:v[3],reverse=True):
        if not any((v[0]-u[0])**2+(v[1]-u[1])**2<min(v[2],u[2])**2 for u in selected):selected.append(v)
    rows=sorted(selected,key=lambda v:(v[3]<14,v[0]));out=[]
    for x,y,r,score,support in rows:
        if not (18<=x*w0/width<w0-18 and 18<=y*h0/height<h0-18):continue
        if len(out)>=limit:break
        left=max(0,round((x-r)*1000/width));top=max(0,round((y-r)*1000/height))
        right=min(1000,round((x+r)*1000/width));bottom=min(1000,round((y+r)*1000/height))
        out.append(ControlCandidate(Rect(x=left,y=top,w=right-left,h=bottom-top),round(score,3)))
    return out
