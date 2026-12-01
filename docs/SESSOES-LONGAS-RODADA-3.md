# Sessões longas: avaliação 0.3.6 — 01/12/2026

Revisão sobre a 0.3.5 (`98b43a2`), com reprodução de falhas e correções. O maior
impedimento para autonomia real continua sendo a percepção incompleta do cliente:
nenhum ensaio desta rodada ocorreu com personagem conectado.

## Falhas encontradas e corrigidas

| Prioridade | Falha reproduzida | Consequência | Correção |
|---|---|---|---|
| Alta | Compra com entrega atrasada + perda de leitura | Retomada automática podia enviar a mesma compra duas vezes | Operação permanece pendente, custo reservado no orçamento e retomada manual com leituras confiáveis |
| Alta | Fuga seguida de retorno à mesma ameaça | Consumo e tempo desperdiçados sem evolução | Espera antes da reentrada e encerramento após emergências repetidas na janela |
| Alta | Iniciar/Retomar após watchdog | Reativava o árbitro sem recuperar o laço com falha | Falha fica bloqueada até reconstruir o runtime com Reiniciar |
| Alta | Captura travada segurava o controlador | Botão de emergência e status podiam esperar indefinidamente | Cancelamento sinalizado antes de esperar; finalização do estado adiada até a captura retornar; status SEM_RESPOSTA e controles ocupados com HTTP 503 |
| Média | Iniciar novamente durante sessão | Reiniciava relógio e proteção de progresso | Iniciar idempotente; sessão encerrada exige Reiniciar |
| Média | Coleta confirmada depois de combate interromper o procedimento | Métrica de loot podia perder a coleta confirmada | Contabilização no callback de confirmação, uma única vez |
| Média | Consulta das estatísticas de rota em cada tick | Leitura SQLite repetida sem mudança nos dados | Cache por revisão, com atualização periódica de cinco segundos |
| Média | Caminhadas temporárias registradas como rotas e YAML alterado com mesma identidade | Histórico de duração podia ficar contaminado | Só registra rotas cadastradas; conteúdo da rota integra a identidade do contexto |
| Média | Polling sobreposto durante demora no servidor | Acúmulo de requisições/threads | Uma consulta periódica em voo por grupo e timeout no navegador |

A proteção de transações cobre compra, venda, diálogo bancário e interrupções de
movimentos de itens/equipamento. Um comando apenas proposto ou preterido não reserva
custo. Leituras antigas de saldo não liberam a operação. A conferência manual não é
uma reconciliação automática: quem retoma deve conferir saldo, inventário e banco.

## Evidências

- Compra atrasada em cinco segundos, com erro temporário de percepção: antes eram
  enviados dois pedidos iguais; agora um pedido, pausa crítica e 1.000 de custo reservado.
  Retomar após a entrega usa o estoque observado, sem recomprar a mesma quantidade.
- Criatura marcada para evitar: antes, 23 fugas/reentradas em 600 segundos simulados,
  sem abates. Agora, seis emergências e logout em 398,2 segundos, sem morte nesse caso.
  É interrupção de uma caça inviável, não uma sessão de farm bem-sucedida.
- Captura bloqueada por um evento de teste: emergência retorna sem liberar a captura;
  nenhum comando é enviado após a liberação. Status responde sem apresentar vida e
  inventário antigos como atuais. Aprendizado e controles comuns retornam 503 quando ocupados.
- Cache: 1.000 estimativas consecutivas sem avanço de tempo/mudança fazem uma consulta
  de rota. Nova medição ou cinco segundos provocam atualização. O perfilamento anterior
  encontrou 27.062 consultas em 27.062 ticks; isso comprova trabalho redundante, não
  um ganho de FPS no Tibia. O custo do BFS do simulador não mede o cliente real.
- 255 testes locais passaram; perfis de simulação e referência oficial válidos;
  JavaScript verificado com `node --check`. O teste Chromium depende do ambiente do CI:
  o launcher Chromium local não possui o binário instalado.

## Ensaios prolongados e mudança de carga

```bash
python -m pytest -q
python scripts/validate_long_session.py --hours 24 --seeds 1 7 42 --workload steady
python scripts/validate_long_session.py --hours 24 --seeds 1 --workload standard
```

O cenário `standard` continua sendo o padrão do script e do simulador. Na semente 1,
concluiu uma hora, mas o ensaio solicitado de 24 horas terminou aos **27.462,4 segundos
(7,63 horas)** por emergências repetidas, com logout e sem morte. O resultado é
**`passed: false`**: não cumpriu as 24 horas. A proteção não foi relaxada para aprová-lo.
Relatórios: [uma hora](tests/standard-hour-0.3.6.json) e
[solicitação de 24 horas](tests/standard-session-0.3.6.json).

O cenário adicional `steady` contém três dos seis spawns originais, mantendo atributos
das criaturas, personagem, preços e limites de risco. O orçamento de 100.000 e a duração
são alterados apenas na cópia do perfil do ensaio. O CI de duração usa esse cenário.
Não foi alterada a configuração padrão de jogo para prometer sessões ilimitadas.

| Semente steady | Segundos simulados | Abates fictícios | Emergências | Depósito de gemas | Logout | Mortes |
|---|---:|---:|---:|---:|---|---:|
| 1 | 86.436,4 | 8.926 | 0 | 123 | Sim | 0 |
| 7 | 86.418,6 | 8.937 | 0 | 114 | Sim | 0 |
| 42 | 86.426,6 | 8.924 | 0 | 130 | Sim | 0 |

Os três ensaios passaram os critérios de duração, atividade, orçamento, preservação de
itens protegidos e retenção limitada dos históricos verificados. Relatório completo:
[long-session-0.3.6.json](tests/long-session-0.3.6.json).
São 24 horas de tempo simulado acelerado, não 24 horas de execução contínua no Windows.
XP/h e lucro/h usam dados fictícios e não são comparáveis diretamente à carga mais densa
anterior. Estes ensaios também não constituem medição de vazamento de RAM do cliente.

## Configuração e operação

```yaml
autonomy:
  emergency_cooldown_s: 60
  emergency_window_s: 600
  max_emergencies_per_window: 6
```

A espera vale quando a recuperação terminou numa zona segura confirmada. Ao atingir o
limite, o robô tenta finalizar pela rotina existente de retorno/descanso/logout;
continua sujeito às leituras, ao caminho e à confirmação das ações. Se não conseguir,
pode pausar pedindo intervenção. Não existe garantia de alcançar uma zona segura.

O painel mostra emergências recentes, espera para reentrada, operação pendente e o
percentil 95 dos últimos 300 ciclos. O contador de ciclos acima do intervalo é acumulado.
No simulador acelerado o intervalo-alvo é menor: seus overruns não medem o cliente real.

Após watchdog ou exceção do laço, Iniciar/Retomar não desbloqueiam a execução. Reiniciar
reconstrói o controlador; se a thread antiga ainda estiver travada, o reinício é recusado.
Pode ser necessário fechar e abrir o aplicativo. O Python não encerra com segurança uma
chamada nativa travada: o cancelamento impede novas entradas e sinaliza sequências em
curso, mas não desfaz entradas já entregues ao sistema nem impede dano dentro do jogo.
A emergência também não equivale a um logout confirmado.

A identidade dos bancos agora inclui as rotas. A atualização da 0.3.5 inicia um novo
contexto de aprendizado/eventos; os arquivos anteriores permanecem preservados no disco,
sem migração automática. Os novos controles de reentrada/retencão não mudam a identidade.

## O que ainda pode impedir uma sessão longa real

1. **Posição e leitura completa do mundo.** Posição absoluta ainda depende de fonte JSON
   ou leitor novo. Barras, alvos, slots, saldos e diálogos precisam ser validados em jogo.
   Uma leitura antiga ou errada compromete navegação, cura, compra e confirmação.
2. **Ambiente variável.** Latência, desconexão, mudança de layout, minimização, perda de foco,
   recipientes fechados e itens fora da tela continuam exigindo validação e podem pausar.
   Não há reconexão/login automáticos.
3. **Caça incompatível com o personagem.** Limitar a repetição evita insistência indefinida;
   ainda não escolhe automaticamente outra hunt segura. A seleção de rotas/hunts precisa
   de observações confiáveis e validação antes de virar uma decisão automática.
4. **Tempo de reação e entrada no Windows.** Falta medir captura, percepção, decisão e envio
   no hardware e cliente reais, sob carga; o tempo total do laço é apenas o primeiro diagnóstico.
5. **Estabilidade de processo e disco.** Travamentos nativos não são recuperados por isolamento
   em processo separado. Falta ensaio real prolongado de RAM, disco, resolução e sessão Windows.
   Os logs são limitados, mas uma falha de armazenamento ainda pode parar a execução.
6. **Otimização de equipamento/treino e transações.** A lógica foi testada em simulação;
   não há prova de execução correta com o personagem real nem aprendizagem automática
   de novas hotkeys, itens, preços, rotas ou regras do servidor.

A próxima validação útil é uma sessão acompanhada, começando em observação, com capturas
reais e contagem de falsos reconhecimentos/latência. Só depois: operações individuais,
ciclo curto e aumento gradual da duração. Não há garantia de ausência de morte, perda
observada ou não observada de XP, nem de eficiência real durante o dia inteiro.
