"""Fixtures explícitas de interface; não representam desempenho ou mecânicas completas do jogo."""
import threading
import time
import numpy as np
from .models import Decision,Rect
from .visual.desktop import Frame
from .errors import InputCancelled

class SimulatedDesktop:
    def __init__(self):self.count=0;self.lock=threading.Lock();self.last_capture={'selected':'simulator'}
    def capture(self):
        with self.lock:
            image=np.full((600,800,3),[50+self.count%3*20,80,60],dtype=np.uint8)
            image[6:18,8:168]=[200,20,20]
            image[270:330,360:440]=[70+self.count%5*20,130,60]
            image[450:500,100:200]=[110+self.count%6*15,90,50]
        return Frame(image,{'handle':0,'title':'Albion Online','x':0,'y':0,'w':800,'h':600,'monitor_scale_percent':100},time.monotonic())
    def click(self,frame,x,y,button,cancel):
        if cancel.is_set():raise InputCancelled('cancelado')
        with self.lock:self.count+=1
    def press(self,frame,key,cancel):self.click(frame,0,0,'left',cancel)
    def drag(self,frame,start,end,cancel):self.click(frame,0,0,'left',cancel)

class SimulatedModel:
    def __init__(self,model='simulation'):self.model=model;self.count=0
    def check(self):return {'ready':True,'model':'Simulador local — sem IA real'}
    def pull(self,progress,cancel):progress({'status':'success'})
    def decide(self,png,settings,context,history,raw_frame=None,cancel=None):
        time.sleep(.02);self.count+=1
        action='move' if settings.activity in ('explore','return','transport') else 'attack' if settings.activity in ('pve','dungeon') else 'gather'
        target={'move':'terrain','attack':'mob','gather':'resource'}[action]
        return Decision(scene='playing',action=action,target=target,x=500,y=500,confidence=.99,reason='Ação sintética de teste, sem jogo real.',
            zone='Swamp Cross',zone_color='blue',hp_percent=100,vitals_confidence=.99,hp_bar=Rect(x=10,y=10,w=200,h=20),
            dead=False,hostile_players=False,target_is_player=False,target_label='Recurso de teste',target_rank='normal',
            target_verified=True,target_box=Rect(x=450,y=450,w=100,h=100),resource_type='wood',resource_tier=2,mounted=False,in_combat=False,gathering=False,
            operation_done=True if history else None)
