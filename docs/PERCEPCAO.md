# Percepção, calibração e fontes de estado

## Antes de integrar: identificar o ambiente

Rode `python -m autobot ambiente` e preencha no perfil do servidor (`client.*`):

- sistema operacional;
- cliente (oficial, OTClient ou outro) e versão exata;
- nome do servidor, e se as regras dele **permitem automação** (`automation_allowed`).

Só marque `client.verified: true` depois de conferir as leituras e as hotkeys no cliente.

## Fontes disponíveis

| Fonte | O que fornece | Confiança |
|---|---|---|
| `ScreenPerception` (tela + calibração) | % de vida/mana; valores absolutos **estimados** se `vitals.hp_max/mana_max` estiverem configurados; interface reconhecida (âncora); tela de login (offline); diálogo de morte; condições por ícones (`pz`, `combate` e outros); linhas da battle list com % de vida e nome por template; barras de criaturas na tela de jogo (tiles relativos ao personagem) | Calculada por leitura (fração de pixels reconhecidos, continuidade da barra, correlação do template) |
| `FileStatePerception` (JSON) | Campos que uma fonte externa permitida pelo servidor escrever. Ex.: módulo do próprio cliente em servidor de teste | Fixa (0,95); arquivo com mais de 1 s = desconhecido |
| `CompositePerception` | Combina as anteriores, campo a campo, ficando com a observação conhecida de maior confiança. Se qualquer fonte disser que a interface está inválida, essa leitura prevalece | — |

**Não lido da tela nesta versão** (fica *desconhecido*, nunca zero): posição absoluta,
capacidade, inventário/quantidades, dinheiro, cooldowns, janelas de NPC/comércio, mensagens.
Sem posição, a navegação e o combate posicional ficam suspensos pelo validador. Sem inventário,
o loot e o comércio ficam suspensos. Para esses recursos, use uma fonte JSON ou valide as leituras
adicionais antes (veja [STATUS.md](STATUS.md)).

Ataques em área ficam **bloqueados** sempre que a percepção não distingue jogadores
(`players_detectable: false`).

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
  "wall_ts": 1764500000.123,
  "online": true, "dead": false,
  "hp": 450, "hp_max": 500, "mana": 120, "mana_max": 300,
  "pos": [32000, 31000, 7],
  "cap": 350.5, "money": 1200, "level": 30, "experience": 123456,
  "supplies": {"nome do item": 20},
  "skills": {"magic": 10}, "stamina_min": 2400,
  "target": "id-da-criatura-ou-vazio",
  "conditions": ["pz"], "pz": true, "combat_lock": false,
  "creatures": [{"id": "123", "name": "nome", "is_player": false, "hp_pct": 100, "pos": [32001, 31000, 7]}],
  "players_detectable": true,
  "messages": []
}
```

Campos ausentes ficam desconhecidos. `wall_ts` é o horário Unix de escrita. O arquivo deve ser
regravado continuamente; se ficar com mais de 1 s, todos os campos dele são descartados.
