from __future__ import annotations
import json
from pathlib import Path
import time
from .settings import EXECUTABLE
from .vision import crop,distance

class Policy:
    def __init__(self,settings,knowledge):self.settings=settings;self.knowledge=knowledge;self.last_keys={}
    def check(self,d,before,fresh,health=None):
        s=self.settings
        if d.scene!='playing' or d.dead is not False:return 'personagem conectado/vivo não confirmado'
        if d.action=='wait':return d.reason or 'IA pediu espera'
        if (d.action in ('move','retreat','gather','harvest','attack','loot','mount','travel') or d.action=='cast' and d.target=='mob') and not d.target_verified:return 'objeto do destino não foi confirmado separadamente'
        if d.confidence<.9:return 'confiança insuficiente para ação'
        if s.activity not in EXECUTABLE:return 'atividade com conhecimento e planejamento; executor específico ainda não validado'
        if before.window!=fresh.window:return 'janela ou escala mudou'
        if time.monotonic()-before.captured_at>45:return 'decisão da IA excedeu 45 segundos; solicitar nova leitura'
        if time.monotonic()-fresh.captured_at>1.5:return 'captura atual ficou antiga'
        if distance(before.image,fresh.image)>.12:return 'cenário mudou durante a inferência'
        if not d.target_box or distance(crop(before.image,d.target_box),crop(fresh.image,d.target_box))>.16:return 'destino visual mudou durante a inferência'
        if d.destination_box and distance(crop(before.image,d.destination_box),crop(fresh.image,d.destination_box))>.12:return 'slot de destino mudou'
        if d.hostile_players is True and d.action!='retreat':return 'jogador hostil observado; nenhuma nova interação será enviada'
        current=self.knowledge.resolve_zone(d.zone) if d.zone else None
        risk=current['zone_color'] if current else d.zone_color
        if current and d.zone_color!='unknown' and risk!=d.zone_color:return 'regra da zona diverge entre tela e atlas'
        if risk not in s.allowed_zones:
            # Movimento local curto continua possível para validar a captura, sem autorizar travessias.
            if not (d.action=='move' and s.activity=='explore' and 300<=d.x<=700 and 300<=d.y<=700 and risk=='unknown'):
                return 'zona desconhecida ou fora das zonas permitidas'
        if d.action=='travel':
            target=self.knowledge.resolve_zone(d.next_zone) if d.next_zone else None
            if not current or not target or target['dynamic'] or target['zone_color'] not in s.allowed_zones or not any(e['to']==target['id'] and not e['restricted'] for e in current['exits']):return 'saída não corresponde a uma conexão estática permitida'
        if d.gathering is True and d.action not in ('wait','retreat') and not (d.action=='cast' and d.key_is_heal is True):return 'coleta/canalização em andamento'
        hp=health if health is not None else d.hp_percent if d.vitals_confidence>=.9 else None
        if hp is not None and hp<s.retreat_hp and d.action not in ('retreat','cast','wait') and not (d.action in ('move','travel') and s.activity=='return'):return 'vida abaixo do limiar de retorno'
        if d.load_percent is not None and d.vitals_confidence>=.9 and d.load_percent>=s.return_load and d.action not in ('travel','move','retreat','open','close','deposit','mount','wait'):return 'carga alta: priorizar retorno e venda'
        if d.action in ('attack','cast','gather','harvest','loot') and hp is None:return 'vida não foi lida com confiança'
        allowed={
            'mixed':{'move','gather','attack','cast','loot','mount','retreat','open','close'},
            'gather':{'move','gather','loot','mount','retreat','open','close','cast'},
            'pve':{'move','attack','cast','loot','mount','retreat','open','close'},
            'dungeon':{'move','mount','attack','cast','loot','retreat','open','close'},
            'explore':{'move','mount','retreat','open','close'},
            'return':{'travel','move','mount','retreat','open','close','deposit','cast'},
            'transport':{'travel','move','mount','retreat','open','close'},
            'bank':{'move','open','close','deposit'},'equipment':{'open','close','equip'},
            'farming':{'move','harvest','mount','retreat','open','close'},
        }
        if d.action not in allowed.get(s.activity,set()):return 'ação não pertence à atividade selecionada'
        if d.action in ('attack','cast'):
            if d.mounted is not False:return 'combate exige personagem confirmado sem montaria'
            if health is None:return 'calibrando leitura rápida de vida antes do combate'
            if d.action=='attack' or d.target=='mob':
                if d.target_is_player is not False or not d.target_label or d.target_rank!='normal':return 'alvo não confirmado como criatura comum, não jogador'
                if d.hostile_players is not False:return 'presença de jogadores hostis não foi avaliada'
            if d.action=='cast':
                if s.activity=='gather' and d.key_is_heal is not True:return 'coleta não autoriza habilidade ofensiva'
                if d.key not in s.allowed_keys or d.key not in d.ready_keys:return 'habilidade/atalho não confirmado como pronto'
                if d.target!='mob' and d.key_is_heal is not True:return 'habilidade fora de alvo só pode ser cura identificada'
                if hp<s.retreat_hp and d.key_is_heal is not True:return 'vida baixa: habilidade proposta não é cura'
                if time.monotonic()-self.last_keys.get(d.key,-1e9)<1:return 'intervalo mínimo entre habilidades'
        if d.action=='mount' and (d.mount_target is None or d.mount_target==d.mounted):return 'montaria sem transição desejada; não alternar botão'
        if d.action=='mount' and d.mounted is None:return 'estado de montaria desconhecido; não alternar o controle'
        if d.action in ('gather','harvest'):
            if d.mounted is not False:return 'coleta exige personagem confirmado sem montaria'
            resources=set(s.allowed_resources)|({'crop'} if s.activity=='farming' else set())
            if d.resource_type not in resources or d.resource_tier is None or d.resource_tier>s.max_resource_tier:return 'recurso/tier fora do perfil ou não confirmado'
            if d.in_combat is not False or d.gathering is not False:return 'estado de coleta/combate não confirmado'
        if d.action in ('open','close') and d.panel not in ('inventory','bank','equipment','map'):return 'painel sem contrato de interação'
        if d.action in ('deposit','equip'):
            if d.item_id not in self.knowledge.by_id or d.item_count is None or d.item_count<=0 or not d.destination_box:return 'item, quantidade ou slot ausente'
            item=self.knowledge.by_id[d.item_id]
            implicit=d.action=='deposit' and item.get('subcategory')=='resources' and item.get('tier') is not None and item['tier']<=s.max_resource_tier
            if d.item_id not in s.item_allowlist and not implicit:return 'item fora da lista de mutações permitidas'
            if d.action=='deposit' and (d.panel!='bank' or d.destination_item_count is None):return 'depósito exige banco e contagens das duas regiões'
            if d.action=='equip' and d.panel not in ('equipment','inventory'):return 'painel de equipamento não confirmado'
        return None

class MutationJournal:
    def __init__(self,path):
        self.path=Path(path);self.pending=None
        if self.path.exists():
            try:
                data=json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(data,dict) or 'pending' not in data:raise ValueError('registro inválido')
                if data['pending'] is not None:
                    if not isinstance(data['pending'],dict):raise ValueError('registro inválido')
                    self.pending=data['pending']
            except (ValueError,OSError):self.pending={'action':'unknown','note':'registro de operação ilegível; conferir inventário'}
    def _save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True);p=self.path.with_suffix('.tmp')
        p.write_text(json.dumps({'pending':self.pending},ensure_ascii=False),encoding='utf-8');p.replace(self.path)
    def begin(self,d):
        if self.pending:raise ValueError('operação anterior ainda não conferida')
        self.pending={'action':d.action,'item_id':d.item_id,'source_count':d.item_count,'destination_count':d.destination_item_count,'created':time.time()};self._save()
    def reconcile(self,d):
        p=self.pending
        if not p:return True
        if d.scene!='playing' or d.dead is not False or d.item_id!=p.get('item_id') or d.confidence<.95 or d.operation_done is not True:return False
        if p['action']=='deposit':
            if d.panel!='bank':return False
            if d.item_count is None or d.destination_item_count is None:return False
            lost=p['source_count']-d.item_count;gained=d.destination_item_count-p['destination_count']
            if lost<=0 or lost!=gained:return False
        elif p['action']=='equip':
            if d.panel not in ('inventory','equipment'):return False
            if d.item_equipped is not True:return False
        else:return False
        self.pending=None;self._save();return True
    def acknowledge(self):self.pending=None;self._save()
