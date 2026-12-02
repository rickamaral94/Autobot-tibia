from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Rect(BaseModel):
    model_config=ConfigDict(extra='forbid')
    x:int=Field(ge=0,le=999,strict=True)
    y:int=Field(ge=0,le=999,strict=True)
    w:int=Field(ge=1,le=1000,strict=True)
    h:int=Field(ge=1,le=1000,strict=True)
    @model_validator(mode='after')
    def fits(self):
        if self.x+self.w>1000 or self.y+self.h>1000:raise ValueError('região fora da imagem')
        return self

class Decision(BaseModel):
    """Uma única ação. Campos desconhecidos permanecem null, nunca suposições."""
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    scene:Literal['playing','menu','login','loading','unreadable']
    action:Literal['wait','move','gather','attack','cast','loot','mount','retreat','open','close','deposit','equip','harvest','travel']
    target:Literal['none','terrain','resource','mob','loot','ui']
    x:int=Field(ge=0,le=1000,strict=True)
    y:int=Field(ge=0,le=1000,strict=True)
    confidence:float=Field(ge=0,le=1)
    reason:str=Field(max_length=700)
    zone:str|None=Field(default=None,max_length=100)
    zone_color:Literal['blue','yellow','red','black','orange','unknown']='unknown'
    hp_percent:float|None=Field(default=None,ge=0,le=100)
    energy_percent:float|None=Field(default=None,ge=0,le=100)
    load_percent:float|None=Field(default=None,ge=0,le=10000)
    vitals_confidence:float=Field(default=0,ge=0,le=1)
    hp_bar:Rect|None=None
    in_combat:bool|None=None
    gathering:bool|None=None
    mounted:bool|None=None
    mount_target:bool|None=None
    next_zone:str|None=None
    dead:bool|None=None
    hostile_players:bool|None=None
    target_is_player:bool|None=None
    target_rank:Literal['normal','veteran','champion','boss','unknown']='unknown'
    destination_box:Rect|None=None
    item_equipped:bool|None=None
    target_label:str|None=Field(default=None,max_length=150)
    target_verified:bool=False
    target_box:Rect|None=None
    resource_type:Literal['wood','ore','hide','fiber','rock','crop']|None=None
    resource_tier:int|None=Field(default=None,ge=1,le=8)
    key:Literal['q','w','e','r','d','f','1','2','space']|None=None
    ready_keys:list[Literal['q','w','e','r','d','f','1','2','space']]=Field(default_factory=list,max_length=9)
    key_is_heal:bool|None=None
    panel:Literal['none','inventory','bank','equipment','market','crafting','farming','map','other','unknown']='none'
    item_id:str|None=Field(default=None,max_length=150)
    item_count:int|None=Field(default=None,ge=0,le=1000000)
    destination_item_count:int|None=Field(default=None,ge=0,le=1000000)
    operation_done:bool|None=None
    @model_validator(mode='after')
    def consistency(self):
        required={'travel':'terrain','move':'terrain','retreat':'terrain','gather':'resource','attack':'mob','loot':'loot','mount':'ui','open':'ui','close':'ui','deposit':'ui','equip':'ui','harvest':'resource'}
        if self.action!='wait' and self.scene!='playing':raise ValueError('ação exige cena de jogo conectada')
        if self.action in required and self.target!=required[self.action]:raise ValueError('destino incompatível com a ação')
        if self.action=='cast' and (self.key is None or self.target not in ('mob','ui','terrain')):raise ValueError('habilidade sem tecla/destino')
        if self.action!='wait' and not self.target_box:raise ValueError('ação sem região visual do destino')
        if self.target_box and self.action!='wait':
            b=self.target_box
            if not b.x<=self.x<=b.x+b.w or not b.y<=self.y<=b.y+b.h:raise ValueError('ponto fora da região do destino')
        return self
