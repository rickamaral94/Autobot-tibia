# Status: implementado, testado, simulado e pendente

**O robô NÃO está pronto para jogar de forma autônoma.** Todos os fluxos foram exercitados apenas
no simulador fictício e com adaptadores falsos. Nenhuma leitura, hotkey ou clique foi conferido
em um cliente real.

## Etapas

| Etapa | Situação |
|---|---|
| A. Simulador, controlador central, modo observação | Implementado e testado no simulador |
| B. Percepção e calibração | Implementada. Testada com imagens sintéticas; **sem validação em captura real** |
| C. Cura e combate | Implementados e testados no simulador |
| D. Navegação e loot | Implementados e testados no simulador |
| E. Reabastecimento, comércio, depósito | Implementados e testados no simulador (método `trade_window`) |
| F. Treino, descanso, métricas | Implementados. Treino por mana, recuperação, logout e métricas testados no simulador; treino offline e stamina **não testados** |

## Testado (`python -m pytest`)

A revisão de runtime acrescenta regressões de concorrência, foco, limites de erros, JSON
completo e atividade da captura. A execução local após a revisão passa **81 testes**.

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
4. **Comandos sem suporte no backend real**: `MOVE_ITEM` (loot/depósito), `TRADE_BUY`/`TRADE_SELL`,
   `CLOSE_WINDOW` e `LOGOUT` sem hotkey. O árbitro marca esses comandos como "não suportado" e os
   procedimentos falham com segurança.
5. **Mensagens/NPC na tela**: não são lidas, então o diálogo com NPC não pode ser confirmado no
   modo real.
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
