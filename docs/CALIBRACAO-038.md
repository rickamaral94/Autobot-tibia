# Calibração e captura — 0.3.8

A captura imediata pegava o navegador quando o usuário clicava no painel. Agora o botão
**Capturar em 5 segundos** agenda a captura no servidor e retorna imediatamente.
O usuário tem cinco segundos para usar **Alt+Tab** e colocar o cliente do jogo em
primeiro plano. A execução não depende de um timer da aba do navegador.

## Como usar no Windows

1. Encerre o aplicativo anterior e abra o `.exe` atualizado. Perfis/calibrações existentes
   em `%LOCALAPPDATA%\AutobotTibia` são preservados.
2. Abra Cliente real, mantendo o bot pausado e em observação. Na aba Calibração, clique
   **Capturar em 5 segundos** e alterne para o jogo. Depois dos cinco segundos, volte.
3. Confira a imagem. Se aparecer o navegador, repita a captura. O botão **Cancelar captura**
   interrompe uma captura pendente; uma chamada nativa já iniciada não é encerrada à força,
   mas seu resultado é descartado se foi cancelada.
4. Selecione **hp_bar** e desenhe a região da barra de vida. Mude para amostrar cor e clique
   na parte preenchida. Repita com **mana_bar**.
5. Para **ui_anchor**, escolha um elemento fixo da interface e recorte a região como template.
   Evite números de vida/mana e elementos que mudam durante o jogo.
6. Em Perfil e regras, preencha os máximos atuais em `vitals.hp_max` e `vitals.mana_max`.
   A porcentagem da barra sozinha não fornece o valor absoluto sem esses máximos.
7. Use **Testar leitura**, confira os percentuais e as pendências. Salve a calibração e
   clique em **Reiniciar** para carregar o arquivo salvo no controlador.

Salvar não faz o controlador adotar o rascunho automaticamente. O modo real reconstruído
continua começando em observação. A captura/teste não envia teclado ou mouse ao jogo.

## Por que o jogo aberto ainda pode ficar pausado

- Resolução e layout ainda não calibrados. O diagnóstico agora preserva o motivo exato,
  por exemplo, resolução da captura diferente da resolução configurada.
- Âncora ausente, template não recortado ou interface não reconhecida.
- Regiões/cores das barras ou máximos de vida/mana ainda não informados.
- Conexão **desconhecida pela leitura**. Isso não significa que a pessoa esteja deslogada:
  o leitor só confirma online quando reconhece a interface. Offline confirmado e carregamento
  são apresentados separadamente. Conexão/interface antigas ou de baixa confiança não
  autorizam ações.
- Título do jogo diferente do configurado: o perfil inicial usa `(?i)^Tibia$`, enquanto
  uma janela conectada pode mostrar também o personagem. A captura mostra o título e se
  corresponde ao perfil. Quando a imagem é do jogo, confira o título exato indicado e
  ajuste `safety.client_window_title`. O programa não amplia o padrão automaticamente.
  Captura identificada como painel não sugere usar o navegador como janela do jogo.
- Perfil inicial em manutenção e sem regras de cura/ataque. Mesmo com a leitura correta,
  não há ação configurada para disparar. Cada regra também depende de suas condições,
  hotkey e recursos. Vida/mana cheias não devem provocar consumo só para provar atividade.

O estado da janela em foco durante a captura é um diagnóstico daquele instante, não
uma autorização permanente. O backend continua conferindo o foco antes de cada entrada.
A captura de tela não implementa leitura de posição, inventário completo nem o ciclo
inteiro de caça no cliente oficial.

## Implementação e verificação

- Um trabalho de captura por painel; duplicações retornam 503.
- API retorna 202 sem bloquear status/emergência. Estado e contagem são consultados por ID.
- Cancelamento, upload de outra imagem e fechamento do painel invalidam resultados atrasados.
  Uma captura nativa travada não pode gerar novas threads ilimitadas.
- Falhas da captura são exibidas no painel e não disparam comandos no jogo.
- `POST /api/calibration/capture`: agenda cinco segundos (exige token).
- `GET /api/calibration/capture/status?id=...`: estado e metadados, sem bytes de imagem.
- `POST /api/calibration/capture/cancel`: recebe `{ "id": "..." }` e exige token.
- `GET /api/calibration/image`: imagem publicada ou carregada explicitamente.

Os testes unitários cobrem prazo, cancelamento antes/durante a captura, descarte de
resultado tardio, erro, limitação de concorrência, token e mensagens de percepção.
O smoke Chromium usa uma captura sintética: cancela uma solicitação, inicia outra,
coloca uma segunda aba à frente e verifica que a captura ocorre após pelo menos cinco
segundos. Isso verifica o agendamento/interface, não uma captura real do Tibia com
personagem conectado.
