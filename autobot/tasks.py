"""Tarefas observáveis: envio é diferente de resultado; recuperação tem limite."""
from dataclasses import dataclass,asdict,field
import time

class RecoverableTask(ValueError):
    def __init__(self,task,reason):super().__init__(reason);self.task=task

@dataclass
class TaskStatus:
    name:str='startup'
    stage:str='observing'
    note:str='Aguardando avaliação inicial.'
    attempts:int=0
    sent:int=0
    confirmed:int=0
    started:float=field(default_factory=time.monotonic)
    updated:float=field(default_factory=time.monotonic)
    evidence:dict=field(default_factory=dict)

class TaskRuntime:
    def __init__(self):self.current=TaskStatus();self.failures={};self.last_confirmed=None
    def stage(self,name,stage,note,**evidence):
        now=time.monotonic()
        if self.current.name!=name:self.current=TaskStatus(name=name,started=now)
        self.current.stage=stage;self.current.note=note;self.current.updated=now
        self.current.evidence=evidence
    def sent(self,name,note,**evidence):
        self.stage(name,'awaiting_result',note,**evidence);self.current.sent+=1
    def confirmed(self,name,note,**evidence):
        self.stage(name,'confirmed',note,**evidence);self.current.confirmed+=1
        self.last_confirmed={'task':name,'note':note,'evidence':evidence};self.failures.pop(name,None)
    def retry(self,name,reason,limit=3):
        count=self.failures.get(name,0)+1;self.failures[name]=count
        self.stage(name,'recovering' if count<limit else 'blocked',reason,remaining=max(0,limit-count))
        self.current.attempts=count
        return count<limit
    def dump(self):
        value=asdict(self.current);value['elapsed_s']=round(time.monotonic()-value.pop('started'),1)
        value['age_s']=round(time.monotonic()-value.pop('updated'),1)
        return {**value,'last_confirmed':self.last_confirmed}
