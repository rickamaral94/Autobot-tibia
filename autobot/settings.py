from __future__ import annotations
import json
import re
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ACTIVITIES = {
    'mixed': 'Coleta e PvE', 'gather': 'Coleta', 'pve': 'Caça PvE',
    'dungeon': 'Masmorras solo', 'explore': 'Exploração', 'return': 'Retornar à cidade',
    'transport': 'Transporte', 'fishing': 'Pesca', 'farming': 'Cultivo e criação',
    'craft': 'Fabricação', 'refine': 'Refino', 'market': 'Mercado',
    'bank': 'Banco e inventário', 'equipment': 'Equipamentos e progressão',
    'mists': 'Brumas', 'roads': 'Estradas de Avalon', 'faction': 'Facções',
    'arena': 'Arena', 'guild': 'Guildas e territórios',
}
# O executor só habilita ações com contrato e verificação implementados.
EXECUTABLE = {'mixed','gather','pve','dungeon','explore','return','transport','bank','equipment','farming'}
KEYS = {'q','w','e','r','d','f','1','2','space'}

class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    server: Literal['americas','europe','asia'] = 'americas'
    model: str = Field(default='qwen3-vl:2b-instruct',min_length=1,max_length=160)
    activity: str = 'mixed'
    objective: str = Field(default='Coletar recursos acessíveis e lutar contra criaturas comuns. Evitar jogadores, chefes, grupos e portais desconhecidos. Retornar à cidade com carga alta ou vida baixa.',max_length=1000)
    startup_delay_s: float = Field(default=8,ge=5,le=30)
    max_minutes: float = Field(default=60,ge=1,le=480)
    max_actions: int = Field(default=1000,ge=1,le=20000)
    movement_button: Literal['left','right'] = 'right'
    attack_button: Literal['left','right'] = 'right'
    observe_only: bool = False
    manage_session: bool = True
    allowed_zones: list[Literal['blue','yellow','red','black','orange']] = Field(default_factory=lambda:['blue','yellow'])
    allowed_resources: list[Literal['wood','ore','hide','fiber','rock','crop']] = Field(default_factory=lambda:['wood','ore','hide','fiber','rock'])
    max_resource_tier: int = Field(default=3,ge=1,le=8)
    home: str = Field(default='',max_length=100)
    destination: str = Field(default='',max_length=100)
    retreat_hp: float = Field(default=45,ge=20,le=90)
    critical_hp: float = Field(default=25,ge=5,le=40)
    return_load: float = Field(default=85,ge=30,le=100)
    heal_key: Literal['','q','w','e','r','d','f','1','2'] = ''
    heal_cooldown_s: float = Field(default=30,ge=2,le=300)
    allowed_keys: list[str] = Field(default_factory=lambda:['q','w','e','r','d','f','1','2','space'])
    item_allowlist: list[str] = Field(default_factory=list,max_length=100)
    @field_validator('activity')
    @classmethod
    def valid_activity(cls,v):
        if v not in ACTIVITIES:raise ValueError('atividade desconhecida')
        return v
    @field_validator('model')
    @classmethod
    def local_model(cls,v):
        if any(c in v for c in ('/','\\','@')) or 'cloud' in v.lower():raise ValueError('escolha um modelo de visão local')
        return v
    @field_validator('allowed_keys')
    @classmethod
    def keys(cls,v):
        if any(k not in KEYS for k in v):raise ValueError('atalho fora da lista de habilidades')
        return list(dict.fromkeys(v))
    @field_validator('item_allowlist')
    @classmethod
    def items(cls,v):
        if any(not re.fullmatch(r'[A-Z0-9_@.-]{2,150}',x) for x in v):raise ValueError('ID de item inválido')
        return v
    @model_validator(mode='after')
    def consistent(self):
        if self.critical_hp>=self.retreat_hp:raise ValueError('vida crítica deve ser menor que vida de retorno')
        if self.heal_key and self.heal_key not in self.allowed_keys:raise ValueError('atalho de cura precisa estar nas teclas permitidas')
        return self
    @classmethod
    def load(cls,path):
        return cls.model_validate_json(Path(path).read_text(encoding='utf-8')) if Path(path).exists() else cls()
    def save(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.tmp');temp.write_text(self.model_dump_json(indent=2),encoding='utf-8');temp.replace(path)
