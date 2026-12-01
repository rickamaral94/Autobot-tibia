# Status: implementado, testado, simulado e pendente

**O robô NÃO está pronto para jogar de forma autônoma.** O ciclo de jogo foi exercitado apenas
no simulador e com adaptadores falsos. Em 30/11/2026 houve um teste real preliminar no cliente
oficial Linux: instalação, abertura, menus por interação assistida, captura e observação do
menu inicial, sem login. Não valida cura, combate, loot, comércio ou treino durante o jogo.
Veja [TESTE-OFICIAL-LINUX.md](TESTE-OFICIAL-LINUX.md).

A revisão **0.3.3** acrescenta correções para sessões prolongadas e proteção por queda
observada de XP/nível. Resultados e lacunas: [AUTONOMIA-RODADA-2.md](AUTONOMIA-RODADA-2.md).

A **0.3.4** amplia o histórico e adiciona logs persistentes, busca/exportação e
retroalimentação numérica limitada. Veja [LOGS-APRENDIZADO.md](LOGS-APRENDIZADO.md).
Essas funções não substituem a validação da percepção e das ações no cliente real.

A **0.3.6** corrige reenvio de compra após interrupção, ciclos de fuga/reentrada,
reativação indevida após watchdog e espera indefinida do painel durante captura bloqueada.
Inclui métricas do laço e cache das estatísticas de rota. Resultados e limites:
[SESSOES-LONGAS-RODADA-3.md](SESSOES-LONGAS-RODADA-3.md).

A **0.3.7** inclui conhecimento offline, mapa de referência, comparação consultiva de
equipamentos e cotações locais por contexto. Dados importados não confirmam atributos
no servidor nem fornecem posição/percepção de jogo. Veja [CONHECIMENTO.md](CONHECIMENTO.md).

A **0.3.8** adiciona captura atrasada/cancelável e diagnóstico de calibração.
A captura é agendada no servidor e não depende do navegador em primeiro plano.
Leitura desconhecida não confirma desconexão. Veja [CALIBRACAO-038.md](CALIBRACAO-038.md).

## Etapas

| Etapa | Situação |
|---|---|
| A. Simulador, controlador central, modo observação | Implementado e testado no simulador |
| B. Percepção e calibração | Captura e referência visual do menu inicial oficial verificadas em tela real. Barras, números, grades/slots, preços e respostas durante o jogo continuam sem validação real |
| C. Cura e combate | Implementados e testados no simulador |
| D. Navegação e loot | Waypoints, A* em tiles conhecidos, recuperação limitada e confirmação de origem/destino. Testados no simulador; arraste real testado com entrada falsa |
| E. Reabastecimento, comércio, depósito | Ciclo simulado e bindings de interface com leitura de seleção, preço e quantidade; sem teste em cliente real |
| F. Treino, descanso, métricas | Inclui planejador de recursos/risco, memória SQLite, diagnóstico e replay. Treino offline e stamina **não testados** |
| G. Equipamentos e fila de skills (0.3.0) | Busca conjunta do set, equipar/retirar com confirmação, modos defensivo/parado, treino de combate, magic, fishing e exercício. Testados em simulador e com imagens/entrada falsas; **sem teste no cliente real** |
| H. Referência do cliente oficial (0.3.1) | Perfil padrão no modo real, calibração inicial e controles oficiais adaptáveis. Ctrl+clique e liberação de modificador testados com entrada falsa; cobertura de OTs **não medida** |

## Integridade da autonomia (0.3.2)

Leituras ambíguas, inventário parcial, identificação de recipientes e revalidação de
cada troca de set foram revisados. Há testes de regressão e CI para Linux/Windows;
consulte os resultados na aba Actions. Nenhuma dessas verificações substitui o teste
no cliente real. Detalhes em [AUTONOMIA-RODADA-1.md](AUTONOMIA-RODADA-1.md).

## Testado (`python -m pytest`)

A suíte cobre concorrência, foco, limites de erros, JSON, atividade da captura e os recursos
da 0.2.0 e da 0.3.0. Recursos e limites estão em [AUTONOMIA.md](AUTONOMIA.md) e
[EQUIPAMENTOS-TREINO.md](EQUIPAMENTOS-TREINO.md).

- Equipamentos: combinação de arma/escudo, duas mãos, munição, restrições de nível/vocação,
  cargas, resistência, quantidade possuída, item desconhecido e limite da busca.
- Treino: arma do skill, arma fraca, defesa, ficar parado/restaurar perseguição, pesca com
  isca, magia com gasto de mana, exercício iniciado uma vez, fila, metas e falta de progresso.
- Encerramento: restaura set e modos, inclusive no limite global da sessão; pausa quando a
  confirmação da restauração falha. Itens e ferramentas reservados não são vendidos/depositados.

- Planejador: retorno antecipado por consumo medido, ausência de aprendizado em observação/cidade,
  perda recente de vida e reserva de mana para cura.
- Memória: persistência, isolamento por perfil/modo, retenção limitada de incidentes e ajuste
  limitado de desempate de alvos.
- Navegação: A* com obstáculo, destino desconhecido, limite de busca e desvio integrado à rota.
- Visão/entrada: glifos numéricos, slots desconhecidos, preço/quantidade incorretos, orçamento,
  arraste de pilha inteira/parcial e cancelamento com liberação do mouse.
- Recuperação: NPC temporariamente silencioso, limite com silêncio permanente, transação incerta
  sem reenvio e pausa quando o inventário deixa de ser confiável.
- Gravação/replay: conversão de snapshots, limite de frames e reprodução sem entrada física.

- Parada entre a checagem de foco e o envio: não envia o comando.
- Parada durante combinação de teclas ou digitação: cancela o restante e libera modificadores.
- Timeout de estado: descarta propostas do mesmo tick.
- Troca de aplicativo: não reutiliza foco em cache na entrada física.
- Erros de backend: respeitam intervalo e bloqueio por repetição.
- JSON: valida tipos, horário, versão e quantidades; lê banco, corpos, recipientes, ofertas,
  cooldowns e associação explícita de ID à linha da battle list; não repete mensagens do frame.
- Composição: ignora campos antigos e preserva alertas de morte/desconexão.
- Captura: monitora região animada opcional, sem classificar uma cena estática como falha.
- Modo real: a inicialização não depende de `automation_allowed`.

- **Núcleo**: zero ≠ desconhecido; prioridade (cura preterindo loot); grupos de cooldown; sem
  reenvio enquanto aguarda confirmação; limite de repetição com bloqueio; foco perdido; modo
  observação; comando não suportado; desativação; mascaramento de credenciais no log.
- **Percepção**: valores impossíveis, saltos de posição, baixa confiança, leitura velha, imagem
  congelada; barras (incluindo 0% conhecido × barra coberta = desconhecido); template;
  battle list; barras na tela de jogo; mudança de interface; resolução diferente; fonte JSON
  velha; composição de fontes.
- **Configuração**: perfis de exemplo; item protegido na venda; rota em zona proibida; ordem de
  vida/mana; limites do market.
- **Fluxos no simulador**:
  - ciclo completo até `ENCERRADO`, sem morte, sem atingir jogador, sem exaustão excessiva,
    preservando itens de missão e equipamento;
  - cura concorrente com loot (o loot continua depois);
  - regras de emergência priorizadas; sem cura redundante; falta de poção detectada;
  - inventário cheio → retorno sem descartar nada;
  - rota bloqueada → recuperação limitada e pausa sem envios;
  - leitura incorreta → pausa e retomada após leituras estáveis; vida desconhecida nunca dispara
    cura; imagem congelada;
  - desconexão sem retomada automática; morte;
  - transação parcial; transação sem entrega; mudança de preço; NPC com resposta inesperada; NPC
    silencioso;
  - orçamento, dinheiro e capacidade na compra; depósito de itens e de ouro pelo banco;
  - janela sem foco; modo observação; parada de emergência;
  - área nunca atinge jogadores; área usada quando seguro; criatura "evitar" → emergência e fuga;
    alvos em zona de perigo ignorados; postura à distância;
  - falta de regeneração não é presumida; treino por mana com interrupção por criatura;
  - watchdog; gravador de rotas; sugestões não alteram o perfil; modo manutenção sem posição.
- **Painel**: token obrigatório, controle, validação de perfil, bloqueio de gravação com o robô
  ativo, escuta apenas local. Também foi verificado manualmente em navegador headless (todas as
  abas, calibração com imagem sintética, botão de emergência).

## Apenas simulado (o comportamento depende do cliente real)

Os números do simulador (dano, cooldowns, preços, pesos, regeneração) são fictícios. Os
resultados de métricas (exp/h, lucro/h, consumo) servem apenas para validar a lógica.

## Pendente de validação ou implementação no cliente real

1. **Identificação do ambiente**: sistema operacional, cliente, versão e servidor.
   Não há bloqueio de autorização por perfil, mas faltam os dados para calibrar o cliente.
2. **Leituras de tela**: precisão das barras, da âncora, da tela de login/morte, dos ícones e da
   battle list em capturas reais e em diferentes níveis de vida/mana. O tempo de leitura por
   quadro também precisa ser medido.
3. **Posição absoluta**: não é lida da tela. Navegação, combate posicional, loot e comércio no
   cliente real exigem a fonte JSON ou um leitor novo (ex.: minimapa), a ser validado. Para
   atacar via JSON, a criatura precisa informar `battle_row` (linha visível, começando em zero).
4. **Comandos de interface**: `MOVE_ITEM`, `TRADE_BUY`, `TRADE_SELL`, `CLOSE_WINDOW`, `STOP_ATTACK`
   e `LOGOUT` têm suporte condicionado à calibração/hotkey. Precisam ser conferidos no cliente.
   Não há navegação automática por recipientes fechados ou listas de itens fora da tela.
5. **Mensagens/NPC na tela**: templates reconhecem somente respostas previamente calibradas.
   Texto livre exige outra fonte de estado; ofertas e seleção dependem dos recortes reais.
6. **Teclado/mouse/foco**: testados só com controladores falsos. É preciso conferir o mapeamento
   de teclas (F-keys, combinações), o chat (`say_open_key`), o clique na battle list e no minimapa,
   e o foco em Windows, Linux (xdotool) e macOS.
7. **Tecla global de emergência**: depende de `pynput` e de uma sessão gráfica. O cancelamento
   é testado com entrada falsa; o registro da tecla e a resposta do SO não foram validados.
8. **Cooldowns, preços, magias e diálogos**: precisam ser confirmados e preenchidos no perfil do
   servidor.
9. **Treino offline, stamina, comércio por diálogo (`dialogue`), organização de recipientes além
   da mochila**: implementados, mas sem teste.
10. **Market**: apenas a guarda de limites. Não executa ordens.
11. **Barras na tela de jogo**: as posições relativas são calculadas, mas ainda não alimentam a
    lista de criaturas.

## Roteiro sugerido de validação (servidor de teste que permita automação)

1. `python -m autobot ambiente` e preenchimento de `client.*` no perfil do servidor.
2. Calibração no painel; **Testar leitura** em vários níveis de vida e mana; conferência dos
   percentuais com o cliente.
3. Painel em `--modo real` com `session.mode: manutencao` e **modo observação**: confira por pelo
   menos 30 min que as decisões de cura mostradas fazem sentido e que nenhuma leitura indevida
   aparece.
4. Desligue a observação ainda em manutenção, em local seguro e com o personagem acompanhado,
   e confira o efeito de cada hotkey.
5. Só depois disso, considere habilitar posição (fonte JSON), combate, navegação e as demais
   etapas, sempre começando em modo observação.

## Perguntas em aberto (necessárias para a integração real)

- Qual sistema operacional e resolução de tela serão usados?
- Qual cliente (oficial, OTClient ou outro) e qual versão exata?
- Qual servidor, e as regras dele permitem automação? (Se não houver um, a validação continua
  apenas no simulador.)
- Existe uma fonte de estado permitida pelo servidor (ex.: módulo do cliente que grava o JSON
  descrito em PERCEPCAO.md)?
