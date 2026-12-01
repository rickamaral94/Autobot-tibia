# Sessões prolongadas e nova avaliação — 0.3.3

Revisão de 30/11/2026, baseada no código do repositório após `1a007ad`.

**Ainda não está validado para jogar o dia inteiro sozinho no cliente real. Não há
garantia de zero mortes ou de zero perda de XP.** O sistema combina regras, estados,
estimativas de consumo/risco e confirmação de ações. Não reconhece qualquer ambiente,
não explora hunts desconhecidas e não aprende livremente novas tarefas.

## Correções nesta rodada

- **Diálogos após 300 mensagens:** o cursor agora usa sequência absoluta, independente do
  tamanho do buffer. Mensagens velhas não confirmam uma nova transação. Se a resposta sair
  do histórico antes de ser conferida, o procedimento para sem repetir a transação.
- **Fuga:** vida crítica também inicia a rota configurada; recuperar HP no caminho não
  abandona uma fuga já iniciada. O fim da rota exige zona de proteção confirmada. A hotkey
  utilitária pode ser usada uma vez em cada emergência, em vez de uma vez por sessão.
- **Retorno:** falta de recursos e prazo da sessão interrompem a caça/coleta mesmo com
  alvos defensivos. O combate não fica preterindo a retirada. Sem tarefa viável de cidade,
  volta ao descanso e encerra, evitando alternar indefinidamente entre preparação e compra.
- **Coleta:** aguarda a posição estabilizar e confere distância, idade, presença do corpo e
  leitura do recipiente antes de arrastar. Movimento sem confirmação continua sendo uma
  falha crítica; não há reenvio automático para esconder um resultado incerto.
- **Progresso:** `session.stop_on_progress_loss: true` por padrão. O primeiro indício fresco
  de queda de XP/nível suspende novas entradas. Dois frames distintos confirmam o alerta e
  exigem retomada manual. Leituras repetidas, antigas ou de baixa confiança não confirmam.
  O painel informa a disponibilidade dessas leituras. **A proteção detecta uma perda já
  observada; não a desfaz nem substitui cura/fuga.** Sem leitura de XP/nível, não há proteção
  verificável para esses campos. Pausar entradas também não encerra ações já ativas no jogo.
- **Alvos/área:** alvo que deixa de ser permitido é interrompido; atacante sem posição
  conhecida ainda conta como risco. Magia em área exige declaração explícita de que a
  percepção distingue jogadores; a ausência dessa capacidade bloqueia a área.
- **Encerramento:** desconexão durante o caminho ao descanso não é tratada como logout bem
  sucedido. Só o envio efetivo do comando de logout/treino offline arma essa expectativa.
- **Retenção:** histórico e lista recente de abates têm limite de 300; IDs de corpos expiram
  pela idade, mantendo deduplicação quando saem e voltam à tela. O árbitro remove chaves
  inativas após 5 minutos, preservando comandos pendentes e bloqueios ainda em vigor.

## Validação reproduzível

```bash
python -m pip install -e ".[dev]"
python -m pytest -q
python -m autobot validar
python -m autobot validar --perfil profiles/characters/tibia_oficial.yaml
python scripts/validate_long_session.py --hours 24 --seeds 1 7 42 --output resultado.json
```

O ensaio usa relógio acelerado, o cenário fictício padrão e nenhuma conta ou entrada física.
A duração muda de 25 minutos para 24 horas e o orçamento por sessão muda de 8.000 para
100.000 **somente na cópia de teste do perfil**. Limites por operação, combate, cura, mapa,
preços, loot, capacidade e consumíveis são mantidos. Não injeta dinheiro, cura, reposição
ou intervenções externas durante a execução. O perfil normal continua com os limites originais.

Pausa ou término prematuro reprovam o ensaio. Ele exige logout após o prazo, ausência de morte
e de incidente PvP, itens protegidos preservados, depósito de itens, combate com progresso e
gastos dentro do orçamento. O relatório inclui o tempo simulado, gasto, abates, loot e
retenção. Esses números são artificiais; **não estimam XP/h ou lucro/h no Tibia**.

Os resultados desta rodada estão em [tests/long-session-0.3.3.json](tests/long-session-0.3.3.json).
Foram **222 testes aprovados** e **três sessões completas de 24 horas simuladas**, sem
retomadas manuais ou mortes nesses ensaios. Os três cenários venderam, repuseram suprimentos,
depositaram itens, preservaram os itens protegidos e encerraram por logout após o prazo.

| Semente | Tempo simulado até logout | Abates fictícios | Gasto fictício | Mensagens processadas |
|---|---:|---:|---:|---:|
| 1 | 86.434,6 s | 12.356 | 29.200 | 4.054 |
| 7 | 86.434,6 s | 12.329 | 30.240 | 3.977 |
| 42 | 86.435,4 s | 12.341 | 29.900 | 4.107 |

O CI mantém a matriz de testes Linux/Windows, Python 3.10/3.12, e executa também uma sessão
de 24 horas simuladas com a semente 1 em Linux/Python 3.12.

Além dos fluxos anteriores, as regressões cobrem histórico de NPC cheio/perdido, queda de
progresso, frame duplicado, pausa manual preservada, fuga após cura, retorno sob ataque,
prazo em coleta/trajeto/recuperação, detecção de jogadores ausente, alvo inválido, retenção,
coleta em movimento, expiração de corpos, orçamento insuficiente e desconexão no descanso.
O teste do ciclo completo agora garante o drop necessário ao depósito em seu próprio cenário,
para que a cobertura dessa fase não dependa da sorte de um drop raro.

## O que existe e o que falta

| Objetivo | Capacidade atual | Limite para autonomia real |
|---|---|---|
| Curar e sobreviver | Cura prioritária, risco, reserva e fuga por rota conhecida | Latência, dano, hotkeys e condições precisam de ensaios com personagem conectado |
| Farmar e ganhar XP | Alvos permitidos e loop configurado | Não descobre hunts, valida dificuldade nova ou garante eficiência máxima |
| Loot/inventário | Coleta e movimentos confirmados, reservas e proteção de itens | Não abre/percorre automaticamente todo recipiente fechado, aninhado ou fora da tela |
| Melhor set | Otimiza os itens possuídos com dados e requisitos conhecidos | Não compra upgrades; pontuação configurada não é uma medição completa de DPS/defesa real |
| Dinheiro e depósito | Venda, orçamento e depósito configurado de itens/ouro | O ensaio longo cobre depósito de itens; não comprova banco real. Depósito parcial com reserva, saque e pagamento pelo banco não estão implementados |
| Skills | Fila de treino, defensivo/parado, metas, ferramentas e restauração no fim normal | Precisa validar cada modalidade e a interrupção de autoataque/exercício no cliente real |
| Descansar/encerrar | Retorno, espera da trava e logout confirmado | Não reconecta nem inicia uma nova sessão após desconexão |
| Jogar 24 horas | Ensaio prolongado reproduzível do controlador | Percepção e execução em jogo continuam sem validação real |

## Próximas prioridades

1. **Posição e percepção em jogo:** implementar/validar posição absoluta ou minimapa,
   inventário completo, equipamentos, mensagens, morte, conexão e estados de combate em
   capturas reais. Hoje a posição absoluta depende de uma fonte externa; só calibrar
   vida/mana não habilita navegação autônoma.
2. **Ações reais confirmadas:** medir captura → decisão → efeito, validar cura sob dano,
   parada de caminhada/autoataque, coleta, seleção/quantidade/preço de NPC e depósito.
3. **Recipientes e economia:** navegação por mochilas/listas, reserva de dinheiro e operações
   bancárias explícitas; aquisição de upgrades apenas com limites e confirmação de resultado.
4. **Sessões supervisionadas crescentes:** 15/30/60 minutos e depois períodos maiores,
   registrando perdas, emergências, bloqueios, consumo e transações. Uma pausa crítica
   permanece motivo para revisar; não deve ser desativada para aparentar autonomia.

O único teste real documentado continua sendo o menu inicial oficial Linux, sem login:
[TESTE-OFICIAL-LINUX.md](TESTE-OFICIAL-LINUX.md).
