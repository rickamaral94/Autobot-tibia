"""Usa fatos do catálogo numa análise separada, sem habilitar troca de set."""
from copy import copy

from ..config.models import GearSpec, ItemInfo
from .catalogue import catalogue

SLOT={'head':'helmet','body':'armor','legs':'legs','feet':'boots','neck':'amulet',
      'finger':'ring','ring':'ring','amulet':'amulet','shield':'shield','weapon':'weapon','ammo':'ammo'}
SKILL={'Sword Weapons':'sword','Axe Weapons':'axe','Club Weapons':'club',
       'Distance Weapons':'distance','Wands':'magic','Rods':'magic','Fist Fighting Weapons':'fist'}


def reference_gear(row):
    """Projeção parcial para o modelo atual. Estados especiais ficam fora da busca."""
    if row.get('status') or row.get('duration') or row.get('charges') or row['slot'] not in SLOT:
        return None
    # Munição e armas à distância exigem associação ao projétil ainda não disponível nesta fonte.
    if row['type'] in ('Ammunition','Distance Weapons','Quivers'):
        return None
    stats={key:row[key] for key in ('attack','defense','armor','speed') if key in row}
    stats.update(row.get('skills',{}))
    damage={}
    if row.get('elementAttack'):
        damage={'physical':row.get('attack',0),row['elementAttack']['element']:row['elementAttack']['value']}
    if row.get('damage'):
        g=row['damage'];damage={g['element']:(g['min']+g['max'])/2}
    return GearSpec(slots=[SLOT[row['slot']]],weapon_skill=SKILL.get(row['type']),
                    required_level=max(1,row['level']),vocations=row['vocations'],
                    two_handed=row.get('hands')==2,stats=stats,resistances=row['resist'],damage=damage)


def preview_loadout(ctx,task=None):
    from ..modules.equipment import optimize_loadout
    if ctx.snap is None:return {'advisory_only':True,'complete':False,'reasons':['sem inventário lido']}
    cat=catalogue();shadow=copy(ctx);items=dict(ctx.server.items)
    owned=set(ctx.snap.supplies.value or {})|set((ctx.snap.equipment.value or {}).values())
    references=[];omitted=[]
    for name in owned:
        if not name or name in items:continue
        row=cat.get('equipment',name)
        if row is None:continue
        gear=reference_gear(row)
        if gear is None:
            omitted.append(name);continue
        # verified só na cópia local da análise; não sai dela como configuração executável.
        items[name]=ItemInfo(gear=gear,verified=True,category='reference')
        references.append({'item':name,'revision':row.get('rev')})
    shadow.server=ctx.server.model_copy(update={'items':items})
    result=optimize_loadout(shadow,task)
    result.update(advisory_only=True,reference_items=references,omitted_items=sorted(omitted),
                  limits='Pontuação parcial. Não modela todos os efeitos, imbuements, proficiency, tier e cargas. Não executa trocas nem compras.',
                  source='TibiaWiki; atributos de referência precisam ser conferidos no servidor.')
    return result
