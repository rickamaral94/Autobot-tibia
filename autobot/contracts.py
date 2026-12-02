"""Contratos pequenos para o modelo; a decisão interna mantém as validações completas."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator
from .models import Decision,Rect

class Wire(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)

class SceneRead(Wire):
    scene:Literal['playing','menu','login','loading','unreadable']
    player_alive:bool|None
    confidence:float=Field(ge=0,le=1)
    zone_name:str|None=Field(max_length=100)
    zone_color:Literal['blue','yellow','red','black','orange','unknown']
    hp_current:int|None=Field(ge=0,strict=True)
    hp_max:int|None=Field(ge=1,strict=True)
    vitals_confidence:float=Field(ge=0,le=1)
    hostile_players:bool|None
    @model_validator(mode='after')
    def consistent(self):
        if self.hp_current is not None and self.hp_max is not None and self.hp_current>self.hp_max:raise ValueError('vida atual maior que máxima')
        if self.player_alive is True and self.hp_current==0:raise ValueError('vida zero contradiz personagem vivo')
        return self

class GameplayFacts(Wire):
    energy_current:int|None=Field(ge=0,strict=True)
    energy_max:int|None=Field(ge=1,strict=True)
    load_percent:float|None=Field(ge=0,le=10000)
    in_combat:bool|None
    gathering:bool|None
    mounted:bool|None
    panel:Literal['none','inventory','bank','equipment','market','crafting','farming','map','other','unknown']
    ready_keys:list[Literal['q','w','e','r','d','f','1','2','space']]=Field(max_length=9)

class GameplayRead(SceneRead,GameplayFacts):
    pass

class GroundCheck(Wire):
    kind:Literal['ground','player','mount','mob','resource','ui','unknown']
    clear_ground:bool
    confidence:float=Field(ge=0,le=1)

class TargetCheck(Wire):
    kind:Literal['ground','player','mount','mob','resource','loot','mount_control','exit','ui','unknown']
    confidence:float=Field(ge=0,le=1)

class MountControlCheck(Wire):
    icon:Literal['mount','weapon','boots','potion','food','lightning','other','unknown']
    key_label:str|None=Field(max_length=5)
    confidence:float=Field(ge=0,le=1)

class ResourceCheck(Wire):
    resource_type:Literal['wood','ore','hide','fiber','rock','crop']|None
    tier:int|None=Field(ge=1,le=8)
    tier_text:str|None=Field(max_length=20)
    confidence:float=Field(ge=0,le=1)
    @model_validator(mode='after')
    def visible_tier(self):
        if self.tier is not None:
            roman=['I','II','III','IV','V','VI','VII','VIII'][self.tier-1]
            if self.tier_text not in (roman,str(self.tier),'T'+str(self.tier)):raise ValueError('tier sem texto observado correspondente')
        return self

class GroundingRejected(ValueError):
    pass

class NavigationPlan(Wire):
    action:Literal['wait','move','retreat']
    click_x:int=Field(ge=0,le=1000,strict=True)
    click_y:int=Field(ge=0,le=1000,strict=True)
    box_left:int=Field(ge=0,le=999,strict=True)
    box_top:int=Field(ge=0,le=999,strict=True)
    box_width:int=Field(ge=1,le=1000,strict=True)
    box_height:int=Field(ge=1,le=1000,strict=True)
    confidence:float=Field(ge=0,le=1)
    reason:str=Field(max_length=120)
    @model_validator(mode='after')
    def point_inside(self):
        box=Rect(x=self.box_left,y=self.box_top,w=self.box_width,h=self.box_height)
        if self.action!='wait' and not (box.x<=self.click_x<=box.x+box.w and box.y<=self.click_y<=box.y+box.h):raise ValueError('clique fora da caixa observada')
        return self

class ExitPlan(NavigationPlan):
    action:Literal['wait','move','retreat','travel']
    next_zone:str|None=Field(max_length=100)

class MountPlan(NavigationPlan):
    action:Literal['wait','mount']

class GameplayPlan(NavigationPlan):
    action:Literal['wait','move','gather','attack','cast','loot','mount','retreat','open','close','harvest']
    target:Literal['none','terrain','resource','mob','loot','ui']
    target_label:str|None=Field(max_length=100)
    target_is_player:bool|None
    target_rank:Literal['normal','veteran','champion','boss','unknown']
    resource_type:Literal['wood','ore','hide','fiber','rock','crop']|None
    resource_tier:int|None=Field(ge=1,le=8)
    key:Literal['q','w','e','r','d','f','1','2','space']|None
    key_is_heal:bool|None

class InventoryPlan(GameplayPlan):
    action:Literal['wait','move','open','close','deposit','equip']
    destination_left:int|None=Field(ge=0,le=999,strict=True)
    destination_top:int|None=Field(ge=0,le=999,strict=True)
    destination_width:int|None=Field(ge=1,le=1000,strict=True)
    destination_height:int|None=Field(ge=1,le=1000,strict=True)
    item_id:str|None=Field(max_length=150)
    item_count:int|None=Field(ge=0,le=1000000)
    destination_item_count:int|None=Field(ge=0,le=1000000)
    item_equipped:bool|None
    operation_done:bool|None

def compose(scene,plan,target_verified=False,mount_target=None,next_zone=None):
    """Mapeia campos fornecidos; não completa prova ausente nem fabrica uma caixa."""
    box=Rect(x=plan.box_left,y=plan.box_top,w=plan.box_width,h=plan.box_height) if plan.action!='wait' else None
    percent=100*scene.hp_current/scene.hp_max if scene.hp_current is not None and scene.hp_max is not None else None
    data=dict(scene=scene.scene,action=plan.action,target='none' if plan.action=='wait' else 'terrain',x=plan.click_x,y=plan.click_y,
        confidence=min(scene.confidence,plan.confidence),reason=plan.reason,zone=scene.zone_name,zone_color=scene.zone_color,
        hp_percent=percent,vitals_confidence=scene.vitals_confidence,hp_bar=None,energy_percent=None,load_percent=None,
        dead=not scene.player_alive if scene.player_alive is not None else None,hostile_players=scene.hostile_players,target_box=box,target_verified=target_verified,mount_target=mount_target,next_zone=next_zone)
    if isinstance(scene,GameplayRead):
        data.update(in_combat=scene.in_combat,gathering=scene.gathering,mounted=scene.mounted,panel=scene.panel,ready_keys=scene.ready_keys,load_percent=scene.load_percent,
            energy_percent=100*scene.energy_current/scene.energy_max if scene.energy_current is not None and scene.energy_max is not None and scene.energy_current<=scene.energy_max else None)
    if isinstance(plan,MountPlan) and plan.action=='mount':data.update(target='ui',target_label='mount control')
    if isinstance(plan,GameplayPlan):
        for field in ('target','target_label','target_is_player','target_rank','resource_type','resource_tier','key','key_is_heal'):data[field]=getattr(plan,field)
    if isinstance(plan,InventoryPlan):
        for field in ('item_id','item_count','destination_item_count','item_equipped','operation_done'):data[field]=getattr(plan,field)
        dest=(plan.destination_left,plan.destination_top,plan.destination_width,plan.destination_height)
        if all(v is not None for v in dest):data['destination_box']=Rect(x=dest[0],y=dest[1],w=dest[2],h=dest[3])
    return Decision.model_validate(data)
