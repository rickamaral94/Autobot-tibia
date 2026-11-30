# Arquitetura

```
 percepção ──► validador ──► controlador (FSM) ──► módulos propõem comandos ──► ÁRBITRO ──► backend
 (tela/JSON/sim)  (confiança,      │   estados explícitos     (cura, combate, loot,       (único que     (sim ou
                  consistência)    │   + salvaguardas globais  navegação, comércio...)    envia ações)   teclado/mouse)
                                   └───────────── registro: observação → decisão → comando → resultado
```

## Percepção

Cada campo do `Snapshot` é um `Obs(value, confidence, ts, source, note)`. `value=None`
significa **desconhecido**, o que é diferente de `0`. O `PerceptionValidator` agrupa os campos
(`vitals`, `position`, `creatures`, `inventory`, `ui`, `connection`) e marca um grupo como inválido
nos seguintes casos:

- o campo é desconhecido, tem confiança abaixo de `safety.min_confidence` ou passou de
  `safety.max_observation_age_s`;
- o valor é impossível (vida acima da máxima, salto de posição implausível);
- a interface não foi reconhecida ou o mesmo timestamp foi repetido. Na captura de tela,
  uma região animada opcional permite verificar atividade independentemente do timestamp;
  uma cena estática, sozinha, não prova congelamento.

Ações que dependem de um grupo inválido são suspensas e o motivo é registrado. Se a leitura de
vida/mana, posição ou interface ficar inconsistente, o controlador entra em `PAUSADO` (tipo
`percepcao`). Ele só retoma após `perception_recover_frames` leituras consecutivas válidas, e
apenas se `auto_resume_after_perception` estiver ligado. A retomada passa sempre por `PREPARAR`.

## Controlador (máquina de estados)

Estados: `PREPARAR, IR_PARA_CACA, CACAR, COLETAR, TREINAR, REABASTECER, VENDER, DEPOSITAR,
RECUPERAR, DESCANSAR, EMERGENCIA, PAUSADO, ENCERRADO`.

A cada tick:
1. Lê e valida a percepção.
2. Aplica as salvaguardas globais, nesta ordem:
   - morte → `ENCERRADO`, com execução desativada;
   - desconexão → `PAUSADO` crítico, sem reconexão automática;
   - leitura inconsistente → `PAUSADO` por percepção;
   - entrada em emergência por vida ≤ emergência, inimigos acima do limite ou criatura marcada
     como "evitar", com histerese.
3. Roda o reflexo de cura/mana e a comida.
4. Executa o handler do estado.
5. Checa o tempo máximo do estado (`safety.max_state_seconds`). Ao estourar, vai para `PAUSADO`
   crítico e descarta as propostas já geradas no tick.
6. O árbitro executa.

Tarefas longas (rotas, loot, compra, venda, depósito, logout) são procedimentos baseados em
geradores. Quando uma ação de prioridade maior é executada, o comando da tarefa é **preterido**,
e a tarefa continua no tick seguinte sem perder o progresso. É assim que a cura interrompe o loot.

Transições principais:

| De | Condição | Para |
|---|---|---|
| PREPARAR | itens vendáveis / depositáveis / suprimento < desejado | VENDER / DEPOSITAR / REABASTECER |
| PREPARAR | vida/mana < mínimo em local seguro | RECUPERAR |
| PREPARAR | suprimentos ≥ mínimo para sair | IR_PARA_CACA (ou TREINAR, se o perfil de treino estiver ativo) |
| PREPARAR | suprimentos insuficientes e sem compra possível | PAUSADO (crítico) |
| CACAR | sem alvos e há corpos na fila | COLETAR |
| COLETAR | atacado | CACAR (a fila de loot é preservada) |
| CACAR | suprimento < `return_below`, capacidade < `return_below`, sessão encerrada, sem abates no período | tarefa de cidade / DESCANSAR |
| qualquer | emergência | EMERGENCIA → foge pela rota conhecida (inimigos demais ou criatura a evitar) ou luta defensivamente enquanto cura (vida baixa) |
| EMERGENCIA | vida ≥ emergência + margem e inimigos ≤ `max_enemies_exit` | estado anterior (ou RECUPERAR após a fuga) |
| DESCANSAR | local de descanso, sem trava de combate, logout confirmado | ENCERRADO |

## Árbitro de comandos

É o único caminho até o backend. Prioridades: `EMERGENCY(0) > HEAL(1) > COMBAT(2) > LOOT(3) >
NAVIGATION(4) > TRADE(5)`. Regras aplicadas:

- **Cooldowns**: há um grupo de cooldown por ação, configurado no servidor, com margem de
  latência (`cooldown_margin_s`). Há também o intervalo mínimo entre ações e o limite de ações
  por tick.
- **Confirmação**: um comando com `verify` fica pendente. Comandos com a mesma chave não são
  reenviados até haver confirmação ou expirar o prazo, o que evita, por exemplo, duas poções
  para a mesma queda de vida.
- **Limite de repetição**: após `max_failures` falhas consecutivas (incluindo exceções de
  envio), a chave fica bloqueada por `block_seconds` e um alerta é emitido.
- **Foco**: a janela ativa é consultada sem cache antes de cada entrada física. Digitação
  interrompida não continua em outro aplicativo; modificadores são liberados no encerramento.
- **Modo observação**: registra "Executaria: ..." e não envia nada.
- **Desativação**: emergência, morte ou watchdog desligam a execução até o usuário reiniciar.
  Um evento de cancelamento interrompe sequências de entrada; um lock sincroniza a conclusão
  do envio em andamento com `disable()`. Não há novo envio após seu retorno. Comandos já
  entregues ao SO não podem ser revertidos. Mudanças na FSM são serializadas com o tick.

## Watchdog e não-progresso

- `runtime.Watchdog`: se o laço de controle não der sinal de vida por `watchdog_timeout_s`, a
  execução é desativada. Uma exceção no laço também desativa a execução.
- Navegação: sem aproximação do waypoint por `stuck_s`, faz até 3 passos de recuperação. Depois,
  retoma pela rota a partir do waypoint conhecido mais próximo, no máximo 2 vezes, e então falha
  com motivo. Desvio excessivo do trecho também causa falha. O robô nunca improvisa rota
  desconhecida.
- Loot: há limite de tentativas por item e de tempo por corpo, e um corpo que não abre é
  abandonado.
- Comércio: compra, venda e depósito são conferidos pela diferença de inventário e dinheiro.
  Divergência gera `PAUSADO` crítico ("transação incompleta").
- Caça: se não houver abates no período configurado, o robô retorna e emite alerta.

## Recuperação após falhas críticas

| Falha | Retomada |
|---|---|
| Leitura inconsistente | Automática somente com N leituras válidas seguidas e a opção ligada |
| Desconexão, rota falha, transação incompleta, sem regeneração, timeout de estado | Manual (botão Retomar), após o usuário verificar |
| Morte, emergência manual, watchdog | Exige Reiniciar (a execução fica desativada) |
