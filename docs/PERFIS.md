# Perfis: o que configurar e por quê

Os perfis são três arquivos YAML, editáveis no painel:

- **Servidor** (`profiles/servers/*.yaml`): mecânicas que dependem da versão ou do servidor, como
  grupos de cooldown, itens (peso e preços), diálogos de NPC, método de comércio, permissão de
  automação e treino offline.
- **Personagem** (`profiles/characters/*.yaml`): vocação, nível, skills, equipamentos, hotkeys,
  limites, regras, locais, rotas, orçamento e sessão.
- **Rotas** (`profiles/routes/*.yaml`): `to_hunt`, `to_town` e `hunt_loop`.

Não existem valores universais. Os exemplos `sim_cavaleiro.yaml` (simulador) e `exemplo_real.yaml`
(modelo genérico para servidor real) trazem comentários explicando cada escolha.
No modo real, o painel usa por padrão `tibia_oficial.yaml` e o servidor
`tibia_oficial_base.yaml`, tomando a interface oficial como referência para os OTs.
Controles e adaptação: [CLIENTE-OFICIAL.md](CLIENTE-OFICIAL.md).

## Vida e mana (`vitals`)

- `hp_emergency_pct < hp_min_pct ≤ hp_desired_pct`: a validação recusa outra ordem.
- **Emergência**: escolha um valor que cubra pelo menos duas rodadas do pior dano observado,
  considerando que uma cura pode falhar. Use o histórico do painel (dano por tick) para ajustar.
- **Mínimo/desejado**: abaixo do mínimo, em local seguro, o robô vai para `RECUPERAR` e só sai ao
  atingir o desejado. A diferença entre os dois é a histerese que evita alternar entre estados.
- `emergency_exit_margin_pct`: margem para sair da emergência (entra em X%, sai em X + margem).
- `hp_max`/`mana_max`: necessários quando só o percentual é legível (tela). Regras com
  `below_abs` passam a usar valores **estimados**.

## Regras de cura (`healing`)

Cada regra tem: `resource` (hp/mana), gatilho (`below_pct` e/ou `below_abs`), `hotkey`,
`min_mana`, `mana_cost` (custo real, usado na confirmação), `keep_mana_for_emergency`,
`consumes`, `cooldown_group`, `emergency`, `vocations` e `min_level`.

- Em emergência, as regras `emergency: true` vêm primeiro. Fora dela, as regras normais vêm
  primeiro (mais econômicas).
- Com uma cura aguardando confirmação, nenhuma outra cura do mesmo recurso é enviada. A exceção
  é a emergência, que permite empilhar uma ação de **outro** grupo de cooldown (por exemplo,
  magia + poção). Assim não se gasta poção quando a magia já resolve.
- Mana crítica nunca tem precedência sobre vida crítica.
- Sem o item de uma regra, um alerta é emitido e a próxima regra aplicável é usada.

## Combate (`attacks`, `targeting`)

- Alvo: maior `priority`, depois menor distância, depois quem está atacando e menor vida.
  Criaturas `avoid` disparam emergência. Criaturas fora da lista só são atacadas se
  `attack_unknown: true`.
- Os limites `max_enemies`/`max_enemies_exit` e `max_danger_sum` definem a emergência com
  histerese.
- `max_chase_distance`/`max_chase_seconds`: ao estourar, o alvo é ignorado por 30 s.
- Ataques em área exigem `min_monsters` no raio e **nenhum jogador** em `player_safety_radius`
  (padrão: raio + 1). São bloqueados se a percepção não distinguir jogadores.
- Zonas de perigo (`danger_zones`): o robô não ataca alvos nelas, não se posiciona nelas e não
  permite rotas que passem por zonas `forbidden`.

## Suprimentos, capacidade e loot

- `desired` (estoque ao sair) ≥ `min_to_leave` (não sai abaixo) ≥ `return_below` (volta abaixo).
- A reposição é calculada como `max(desired, consumo projetado para a próxima rota)`, limitada
  por `max_buy_per_trip`, orçamento por operação, orçamento da sessão, dinheiro e capacidade.
- `capacity.min_free`: margem que o loot comum não consome. `return_below` define a volta à
  cidade.
- `loot.protected` e os equipamentos nunca são vendidos, depositados nem descartados. Itens
  protegidos na lista de venda são rejeitados na validação.

## Comércio

- O preço exibido pelo NPC é comparado ao configurado (`price_tolerance_pct`). Se divergir, o
  item não é comprado e um alerta é emitido.
- Cada compra, venda ou depósito é confirmado por diferença de inventário e dinheiro. Qualquer
  divergência gera `PAUSADO` crítico.
- O market fica desligado por padrão. Ativá-lo exige `max_unit_price`, `max_quantity` e
  `max_total`. Nesta versão, o market só autoriza ou recusa ordens (`MarketGuard`) e não executa
  nenhuma ordem.

## Treino e descanso

- Treino `mana` usa a hotkey quando a mana está acima de `min_mana_pct`. Para ao ver criatura ou
  jogador (configurável), ao passar do tempo máximo ou quando falta o item consumido.
- Treino `offline` exige `offline_training.available: true` no servidor e `locations.training`.
- `RECUPERAR` **não presume** regeneração. Se a soma de vida e mana não subir por
  `no_regen_timeout_s`, o robô pausa e emite alerta (por exemplo: sem comida).
- Stamina: `stamina_stop_below_min` só funciona se a stamina for legível. Não há regra de
  regeneração fixa no código.

## Sessão e segurança

- `session.max_duration_min`, `max_hunt_minutes_without_kill`, `stop_on_player_seen` e
  `end_action` (rest | logout | stop).
- `safety.client_window_title`: regex do título da janela. Vazio = o backend real nunca envia.
- `safety.max_state_seconds`: tempo máximo por estado antes de pausar.
