from pathlib import Path
from .settings import Settings,ACTIVITIES,EXECUTABLE
from .knowledge import Knowledge
from .economy import MarketClient
from .engine import Agent

class Application:
    def __init__(self,directory,mode='real'):
        if mode not in ('real','sim'):raise ValueError('modo inválido')
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True);self.mode=mode
        self.settings_path=self.directory/'settings.json'
        self.settings=Settings.load(self.settings_path);self.knowledge=Knowledge();self.market=MarketClient()
        if mode=='sim':
            from .simulator import SimulatedDesktop,SimulatedModel
            self.agent=Agent(self.directory,self.knowledge,self.settings,SimulatedDesktop,SimulatedModel)
        else:self.agent=Agent(self.directory,self.knowledge,self.settings)
    def configure(self,data):
        cfg=Settings.model_validate(data);self.agent.configure(cfg);self.settings=cfg;return cfg.model_dump()
    def status(self):
        return {**self.agent.status(),'mode':self.mode,'knowledge_counts':self.knowledge.manifest['counts'],
            'capabilities':[{'id':k,'name':v,'execution':k in EXECUTABLE,'scope':'execução visual com validações' if k in EXECUTABLE else 'conhecimento e planejamento; executor específico pendente'} for k,v in ACTIVITIES.items()]}
    def shutdown(self):self.agent.close()
