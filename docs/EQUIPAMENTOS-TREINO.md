# Equipamentos e treino de skills — 0.3.0

Abra `python -m autobot painel`. Com a sessão pausada, configure as abas **Equipamentos**
e **Treino de skills**. Os recursos ficam desligados nos perfis antigos até serem ativados.
As integrações com teclado, mouse e captura ainda precisam ser calibradas e validadas no cliente.

## Seleção do set

O otimizador compara combinações completas dos itens possuídos, incluindo os já equipados:
weapon, shield, helmet, armor, legs, boots, amulet, ring, backpack e ammo. Respeita
nível, vocação, cargas mínimas, slots fixos, itens fixados, duas mãos/escudo,
compatibilidade de munição e quantidade disponível. Uma unidade não ocupa dois slots.

Os objetivos `balanced`, `damage`, `survival` e `mana_efficiency` usam pesos ajustáveis.
`incoming_damage` pondera resistências contra os elementos recebidos; `target_resistances`
reduz o dano elemental declarado da arma. A habilidade observada participa da pontuação.
É uma heurística configurável, sem cálculo exato de DPS, taxa de ataque, imbuements,
resistências acumuladas ou retorno financeiro. Não consulta preços nem compra equipamentos.
Ela encontra a maior pontuação no catálogo conhecido se a busca terminar; ao atingir
`max_search_nodes`, informa busca incompleta e não aplica o resultado.

No perfil do personagem, por exemplo:

```yaml
equipment_optimizer:
  enabled: true
  auto_equip: true
  objective: balanced
  primary_skill: axe
  incoming_damage: {physical: 0.7, fire: 0.3}
  locked_slots: [backpack]
  pinned_items: {}
  min_improvement: 0.5
  safe_zone_only: true
  max_search_nodes: 50000
```

Cadastre os atributos em **Perfil e regras → Perfil do servidor → items**. Exemplo
**fictício**, a substituir por dados conferidos no servidor; não é uma ficha de item do Tibia:

```yaml
items:
  axe_teste:
    verified: true
    weight: 10
    gear:
      slots: [weapon]
      weapon_skill: axe
      two_handed: false
      required_level: 1
      vocations: [knight]
      stats: {attack: 5, defense: 3}
      resistances: {}
  shield_teste:
    verified: true
    weight: 10
    gear:
      slots: [shield]
      stats: {defense: 12}
      resistances: {physical: 2}
```

Somente itens com `verified: true` e `gear` são candidatos. Equipamento atual sem
metadados é mantido no lugar com diagnóstico. Itens conhecidos mas inelegíveis são
substituídos por alternativas válidas quando possível. A troca acontece na preparação,
por padrão em zona de proteção, e cada slot precisa ser confirmado antes do próximo.
Arma de duas mãos remove o escudo primeiro. Sem confirmação, pausa sem repetir o arraste.
Os equipamentos do catálogo, quando o otimizador está ativo, e as ferramentas/consumíveis
da fila ativa são reservados contra venda e depósito automáticos.

## Fila de treino

Adicione tarefas no painel, salve e use **Iniciar treino** em zona segura. O botão usa
a sessão existente e exige modo `ciclo`; após uma fila concluída, reinicie a sessão
para começar outra. Também é possível ativar a fila para o início normal da sessão.
Com `tasks: []`, o treino legado permanece disponível.

| Skill | Método | Dados necessários |
|---|---|---|
| axe, sword, club, distance | combat | Arma do skill equipada, criaturas permitidas e leitura de modo de combate/movimento |
| shielding | combat | Escudo equipado e criatura permitida capaz de atacar; progresso é medido, não presumido |
| fist | combat | Mão sem arma e criaturas permitidas |
| magic | magic | Hotkey da magia, custo real de mana e reserva para emergência |
| fishing | fishing | Vara, hotkey de usar no alvo, tiles de água e isca quando exigida |
| Skills aceitos pelo servidor | exercise | Ferramenta, cargas observadas, hotkey de usar no alvo e tile de dummy |
| Skills aceitos pelo servidor | offline | Treino offline confirmado no perfil e tile da estátua correta |

Fishing não usa treino offline. Modo defensivo é a postura de combate e não substitui
o uso da vara ou o gasto de mana. Cada método precisa existir no servidor escolhido.
Para offline, configure a estátua correspondente ao skill: o programa usa esse tile e
espera o logout; não seleciona uma skill por menu nem faz login para continuar a fila.
Coloque a tarefa offline por último. Seu tempo/meta não controla o ganho após logout.

Exemplo de fila no perfil do personagem — nomes, posições e hotkeys são ilustrativos:

```yaml
training:
  enabled: true
  restore_equipment: true
  restore_fight_mode: true
  repeat_tasks: false
  min_hp_pct: 70
  tasks:
    - skill: axe
      method: combat
      fight_mode: defensive
      stand_still: true
      training_weapon: axe_teste
      shield_item: shield_teste
      target_names: [criatura_treino_teste]
      max_enemies: 2
      min_target_hp_pct: 20
      max_minutes: 30
      target_level: 60
      no_progress_seconds: 300
    - skill: magic
      method: magic
      fight_mode: defensive
      hotkey: F8
      mana_cost: 20
      interval_s: 3
      max_minutes: 10
    - skill: fishing
      method: fishing
      tool_item: vara_teste
      hotkey: F9
      consumes: isca_teste
      reserve: 5
      target_tiles: [[10, 4, 7]]
      location: [9, 4, 7]
      interval_s: 3
      max_minutes: 10
```

Para trocar automaticamente a arma de treino, ative também `equipment_optimizer.enabled`
e `auto_equip`. Ele prioriza uma arma do skill com ataque próximo de
`training_attack_target` (padrão 5, ajustável), preservando as restrições do set.
Sem o otimizador, equipe a arma/escudo apropriados manualmente antes de iniciar.

Treino de combate usa autoataque comum, sem magias de caça. `stand_still` exige confirmar
o modo de não perseguir antes de atacar. Só escolhe alvos permitidos e interrompe o ataque
quando o alvo sai da distância ou atinge o limite de vida configurado; não busca outro spawn.
Magic espera mana suficiente; fishing confirma progresso ou consumo de isca; exercício
inicia uma única vez e acompanha cargas. Metas por nível, tempo, reserva de consumível,
cargas e ausência de progresso limitam a tarefa. Cada tarefa pode ter `location` própria.

No encerramento normal ou no limite global da sessão, para o treino ativo, volta a
`locations.rest`, espera a trava de combate, restaura o set inicial e os modos de combate
e movimento quando habilitados. Depois segue para a próxima tarefa ou encerra.
Uma interrupção de segurança pausa o controlador; não tenta restaurar o set em perigo.
Pausa ou emergência cancela novos envios, mas não desfaz entradas já entregues ao jogo.

## Leituras e interface do cliente

JSON externo v1 aceita os novos campos, além dos demais de [PERCEPCAO.md](PERCEPCAO.md):

```json
{
  "schema_version": 1,
  "wall_ts": 0,
  "equipment": {"weapon": "axe_teste", "shield": "shield_teste"},
  "fight_mode": "defensive",
  "movement_mode": "stand",
  "skills": {"axe": 40, "shielding": 35},
  "skill_progress": {"axe": 25.5, "shielding": 10},
  "item_charges": {"exercise_axe_teste": 50},
  "supplies": {"vara_teste": 1, "isca_teste": 25}
}
```

Substitua `wall_ts` pela hora Unix atual a cada frame. `equipment` é um mapa **completo**:
slot ausente/vazio significa desequipado; omita o campo inteiro se desconhecido.
`supplies` conta itens carregados **fora dos slots equipados** para não duplicar a posse.
`skills` são níveis; `skill_progress` é progresso acumulado de 0 a 100, não percentual
restante. Adaptadores que mostram percentual restante precisam convertê-lo.
`conditions` deve incluir `training` enquanto o exercício estiver ativo, para confirmar a parada.

Na calibração de tela, configure:

- `equipment_slots`: cada slot com `point` e `anchor`; grades de mochila com espaço livre
  para guardar o item anterior. Não abre automaticamente recipientes fechados.
- `equipment_reads`: região, template de vazio e templates por item. Marque
  `equipment_complete: true` apenas quando cobrir todos os slots relevantes. Item não
  reconhecido deixa a leitura desconhecida.
- `fight_modes` / `movement_modes`: hotkey **ou** ponto para cada modo; `fight_mode_reads`
  / `movement_mode_reads`: templates que distinguem o modo ativo. Movimento usa `stand`/`chase`.
- `skill_fields`, `skill_progress_fields`, `charge_fields`: leitores numéricos por skill/item.
- `tool_hotkeys`: item → hotkey de **usar com alvo**, igual à tarefa; `game_view` e posição
  conhecida convertem o tile visível em clique. Não use um atalho que consome diretamente.
- `input.stop_attack_key` e ícone/estado `training` para interromper exercício e confirmar.

O painel indica capacidades configuradas. Ferramentas em outro andar ou fora da tela são
recusadas antes de pressionar a hotkey. Não existe reconhecimento genérico de qualquer
equipamento, água ou dummy sem calibração.

## Verificação

`python -m pytest -q` cobre seleção conjunta, requisitos, munição, cargas, preservação de
itens, arraste com entrada falsa, fila, métodos, restauração e falha de confirmação.
As taxas de treino, dano e cargas do simulador são fictícias; não estimam ganho por hora real.

Referências para conferir as regras no cliente oficial, sem presumir que se aplicam aos OTs:
[personagem e skills](https://www.tibia.com/gameguides/?subtopic=manual&section=characters),
[combate](https://www.tibia.com/gameguides/?subtopic=manual&section=combat) e
[magia](https://www.tibia.com/gameguides/?subtopic=manual&section=magic).
