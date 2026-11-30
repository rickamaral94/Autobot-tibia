# Percepção, calibração e fontes de estado

## Antes de integrar: identificar o ambiente

Rode `python -m autobot ambiente` e preencha no perfil do servidor (`client.*`):

- sistema operacional;
- cliente (oficial, OTClient ou outro) e versão exata;
- nome do servidor. `automation_allowed` permanece como informação legada; não é uma trava
  de execução. Não existe lista de clientes/servidores autorizados no código.

Só marque `client.verified: true` depois de conferir as leituras e as hotkeys no cliente.

## Fontes disponíveis

| Fonte | O que fornece | Confiança |
|---|---|---|
| `ScreenPerception` (tela + calibração) | % de vida/mana; valores absolutos **estimados** se `vitals.hp_max/mana_max` estiverem configurados; interface reconhecida (âncora); tela de login (offline); diálogo de morte; condições por ícones (`pz`, `combate` e outros); linhas da battle list com % de vida e nome por template; barras de criaturas na tela de jogo (tiles relativos ao personagem) | Calculada por leitura (fração de pixels reconhecidos, continuidade da barra, correlação do template) |
| `FileStatePerception` (JSON) | Campos do contrato validado em `autobot/perception/state.py`: vitais, posição, inventário, corpos, recipientes, banco, NPC/ofertas, cooldowns e outros | Fixa (0,98); preserva a idade original; arquivo antigo, inválido ou no futuro é desconhecido |
| `CompositePerception` | Descarta observações antigas, escolhe por confiança e recência; alertas confiáveis de interface inválida, morte e desconexão prevalecem | — |

**Sem leitores avançados calibrados**, ficam desconhecidos: posição absoluta,
capacidade, inventário/quantidades, dinheiro, cooldowns, janelas de NPC/comércio e mensagens.
Os novos leitores numéricos/grades cobrem números e recipientes visíveis, e templates cobrem
janelas e respostas conhecidas. Cooldowns e localização não exibida pelo cliente dependem de
outra fonte; não existe reconhecimento universal de coordenadas pelo minimapa.
Sem posição, a navegação e o combate posicional ficam suspensos pelo validador. Sem inventário,
o loot e o comércio ficam suspensos. Desde a 0.2.0, números, grades de inventário e ofertas
também podem ser lidos da tela com templates calibrados. Comandos de movimentação e comércio
exigem seus próprios bindings e confirmação visual. Veja [CLIENTE-CALIBRADO.md](CLIENTE-CALIBRADO.md).

Ataques em área ficam **bloqueados** sempre que a fonte escolhida para criaturas não distingue
jogadores. A fonte de tela atual não os classifica; marcar `players_detectable: true` na
calibração não altera isso. Um adaptador JSON precisa informar explicitamente essa capacidade.

## Calibração (painel > Calibração)

1. Abra o cliente na resolução e no layout que serão usados e clique em **Capturar tela**. Outra
   opção é capturar com `python -m autobot capturar --saida tela.png` e carregar o arquivo.
2. Para cada campo:
   - `hp_bar` / `mana_bar`: arraste sobre a barra inteira. Depois, no modo "amostrar cor", clique
     na parte cheia. Se a parte vazia não for escura, adicione cores em `empty`.
   - `ui_anchor`: escolha um elemento da interface que nunca muda e clique em **Recortar região
     como template**. Se essa âncora sumir, a interface é considerada inválida e o robô pausa.
   - `login_screen` / `death_dialog`: recorte de capturas dessas telas.
   - `battle_list`: região da lista. Ajuste `row_height`, `bar_y`, `bar_x0` e `bar_x1` no JSON e
     amostre a cor da barra. Templates de nome (`name_templates`) são opcionais.
   - `game_view`: região da tela de jogo. Informe `tiles_x`/`tiles_y` conforme o cliente,
     `bar_full_len` (px da barra cheia) e a cor das barras.
   - `minimap`: região e `pixels_per_tile`, usados para clicar e andar (exige posição conhecida).
   - `liveness_region` (opcional): região de uma animação contínua visível enquanto online;
     `liveness_timeout_s` (padrão 10 s) é o limite sem mudanças. Não use barras, mapas ou
     outros elementos que possam ficar imóveis normalmente. Sem essa região, o robô não
     presume que pixels iguais significam captura congelada.
   - `condition_icons`: `{nome: {file, region, threshold}}`. Os nomes `pz` e `combate` alimentam
     zona de proteção e trava de combate.
3. Clique em **Testar leitura** e compare o resumo (vida %, mana %, interface, battle list) com o
   que o cliente mostra. Repita com vida e mana em níveis diferentes.
4. Clique em **Salvar**. Se a resolução da captura mudar, a leitura é recusada (`ui_ok=false`) até
   você recalibrar.

Na CLI: `python -m autobot calibrar --calibracao calibration/calibracao.yaml --imagem tela.png --hp-max 500`.

## Formato do arquivo de estado (JSON)

```json
{
  "schema_version": 1,
  "wall_ts": 0,
  "online": true, "dead": false,
  "hp": 450, "hp_max": 500, "mana": 120, "mana_max": 300,
  "pos": [32000, 31000, 7],
  "cap": 350.5, "money": 1200, "bank": 5000, "level": 30, "experience": 123456,
  "supplies": {"nome do item": 20},
  "skills": {"magic": 10}, "stamina_min": 2400,
  "target": "id-da-criatura-ou-vazio",
  "conditions": ["pz"], "pz": true, "combat_lock": false,
  "creatures": [{"id": "123", "name": "nome", "is_player": false, "hp_pct": 100, "pos": [32001, 31000, 7], "battle_row": 0, "attacking_me": true}],
  "corpses": [{"ref": "c1", "pos": [32002, 31000, 7]}],
  "open_containers": [{"ref": "backpack", "kind": "backpack", "items": [["gold", 100]], "capacity_slots": 8, "slots": [{"index": 0, "item": "gold", "count": 100}]}],
  "npc_window": {"kind": "trade", "npc": "Nome do NPC", "offers": [["nome do item", 50, 10]]},
  "cooldowns": {"healing": 0.5},
  "players_detectable": true,
  "messages": [],
  "walkable_tiles": [[32000, 31000, 7], [32001, 31000, 7]],
  "blocked_tiles": []
}
```

O exemplo é estrutural e contém dados fictícios: não o utilize para controlar uma conta.
O adaptador deve publicar somente o estado observado do cliente. `wall_ts` deve receber o
horário Unix real da observação (por exemplo, `time.time()` no produtor), nunca o horário em
que uma leitura antiga foi copiada. O exemplo usa zero e será rejeitado por estar velho.

Campos ausentes ficam desconhecidos. `online`, `dead`, `pz`, `combat_lock` e `is_player`
precisam ser booleanos JSON (`true`/`false`), não texto. Quantidades não podem ser negativas.
Versões desconhecidas, JSON parcial e valores inválidos são recusados sem derrubar o runtime.
Publique por substituição atômica de arquivo para evitar leituras durante uma escrita parcial.
Se o frame tiver mais de 1 s ou horário mais de 250 ms no futuro, seus campos são descartados.
Mensagens devem conter somente os eventos daquele frame; reler o mesmo `wall_ts` não os repete.

`battle_row` é a linha **atual** da criatura na battle list, começando em zero. Não é o ID do
jogo: o produtor precisa atualizar essa associação quando a lista mudar. Sem associação
explícita (ou ID no formato `bl:N`), o backend não tenta adivinhar onde clicar. A lista exige
calibração. Recipientes de corpos usam `ref: "corpse:<ref-do-corpo>"`; o depósito usa `"depot"`.
