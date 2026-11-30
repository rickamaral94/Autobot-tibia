# Autonomia 0.2.0

Esta versão amplia o ciclo automático com planejamento, memória, navegação por mapa conhecido,
diagnóstico, leitura de números/inventário e comandos reais de comércio e movimentação.
Os comandos foram testados com imagens sintéticas e controladores falsos. Não houve validação
em um cliente de jogo. A compatibilidade depende da calibração e das informações disponíveis.

Validação desta implementação: **116 testes aprovados**, verificação de sintaxe do JavaScript
do painel e três ciclos simulados completos (seeds 1, 2 e 3: 230, 231 e 229 abates), todos
encerrados com o personagem vivo, sem incidentes de PvP e sem exaustão no simulador.

## Planejamento

O painel mostra a estimativa de duração de cada suprimento e o tempo necessário para retornar,
incluindo margem. Depois da amostra mínima, o planejador usa o consumo observado e solicita
retorno antes de atingir o limite fixo. Sem amostras suficientes, os limites existentes continuam
valendo; não é inventado um consumo. O tempo de rota confirmado pode aumentar a estimativa
configurada de retorno, mas não reduzi-la automaticamente.

A perda recente de vida produz uma estimativa conservadora, que pode solicitar fuga pela
rota conhecida. Não é uma previsão garantida de sobrevivência: curas entre leituras podem
ocultar parte do dano. As regras imediatas de emergência continuam tendo precedência.

Exemplo de configuração do personagem (valores ajustáveis; não são mecânicas do Tibia):

```yaml
autonomy:
  enabled: true
  learning_min_seconds: 120
  return_seconds: 120
  return_margin_seconds: 60
  consumption_margin: 1.25
  risk_window_seconds: 10
  retreat_below_survival_seconds: 5
  emergency_mana_reserve: 0
  adaptive_targeting: false
  min_encounters: 5
  npc_recovery_attempts: 2
  memory_enabled: true
  incidents_limit: 100
  recording: false
  max_recorded_frames: 10000
```

Ataques respeitam o custo de mana configurado e a reserva de emergência; a reserva global não
impede curas. Regras de cura sem efeito aguardam três segundos antes de nova tentativa, permitindo
uma alternativa configurada. A seleção adaptativa, quando ligada, usa a duração dos encontros
observados como desempate limitado a 20 pontos; uma diferença de prioridade configurada vale
100 pontos. Nenhum aprendizado aumenta os limites de inimigos ou reduz margens de vida.

## Mapa conhecido e recuperação

```yaml
navigation:
  known_tiles: [[1, 1, 7], [2, 1, 7], [2, 2, 7]]
  max_search_nodes: 10000
  tile_seconds: 0.4
```

O A* percorre apenas tiles declarados transitáveis. Criaturas, jogadores, zonas proibidas e
obstáculos observados são excluídos. O caminho é recalculado a cada passo; diagonais e passagem
por tiles desconhecidos não são usados. Mudanças de andar permanecem explícitas nos waypoints.
Sem um mapa fornecido pelo perfil ou pelo JSON, permanece a navegação por waypoints original.

O diagnóstico distingue foco, capacidade não configurada, navegação, NPC, mana, cooldown,
hotkey e transação incerta. Um NPC que não responde à saudação pode ser reabordado até o limite
configurado. Essa recuperação não se aplica a mensagens de compra ou confirmação bancária.
Transações com resultado incerto não são reenviadas: primeiro é preciso conferir inventário
e saldo. Um recipiente que desaparece não serve como prova de que um item chegou ao destino.

## Memória e gravação

O SQLite fica em `logs/memory/`. O escopo inclui modo, servidor, cliente, versão e perfil.
Dados do simulador não alimentam um personagem real; alterações de configuração criam outro
escopo. São armazenados consumo, tempo das rotas, duração de encontros, resumos e incidentes.
Não são persistidas ações para execução futura nem credenciais. Incidentes têm retenção limitada.

Com `autonomy.recording: true`, observações são gravadas em `logs/recordings/<sessão>/frames.jsonl`,
até duas por segundo e até o limite configurado. Falhas também podem salvar capturas de tela;
elas podem conter mensagens e nomes exibidos no jogo. A gravação começa desligada.

```bash
python -m autobot replay --arquivo logs/recordings/SESSAO/frames.jsonl --perfil profiles/characters/exemplo_real.yaml
```

O replay processa os snapshots usando um backend que apenas registra comandos, sem entrada
física nem conexão com o jogo. Não reproduz credenciais. Ele permite investigar decisões e
verificações, mas não prova que a interpretação original dos pixels estava correta.

## Integração com o cliente

Veja [CLIENTE-CALIBRADO.md](CLIENTE-CALIBRADO.md). Compra/venda exigem preço e quantidade lidos
na tela antes da confirmação; movimentação exige origem, destino e slots conhecidos.
Capacidades configuradas aparecem no painel. Isso indica configuração, não validação no hardware.

Ainda dependem de trabalho por cliente: localização absoluta quando não exibida na interface,
associação estável entre criaturas, posições e linhas da battle list, identificação de corpos
e calibração com capturas reais. O JSON pode fornecer essas informações, mas o projeto não
inclui um produtor universal de estado para clientes de terceiros. Market e escolha automática
entre várias hunts permanecem fora deste ciclo; a integração com o market ainda só verifica limites.

## Critério de aceitação no jogo

Em um cliente calibrado e acompanhado, confirmar a sequência: depósito → compra → rota até a
hunt → combate → loot → retorno → venda → depósito → nova compra. Depois, repetir com obstáculo,
NPC temporariamente silencioso, inventário cheio e suprimentos próximos da margem de retorno.
Conferir inventário e saldo em cada transação e comparar leituras com o cliente.
