# Calibração e captura — 0.3.8

A captura imediata pegava o navegador quando o usuário clicava no painel. Agora o botão
**Capturar em 5 segundos** agenda a captura no servidor e retorna imediatamente.
O usuário tem cinco segundos para usar **Alt+Tab** e colocar o cliente do jogo em
primeiro plano. A execução não depende de um timer da aba do navegador.

## Como usar no Windows

1. Encerre o aplicativo anterior e abra o `.exe` atualizado. Perfis/calibrações existentes
   em `%LOCALAPPDATA%\AutobotTibia` são preservados.
2. Abra Cliente real, mantendo o bot pausado e em observação. Antes de desenhar as regiões,
   preencha os máximos atuais em `vitals.hp_max` e `vitals.mana_max`, na aba Perfil e regras,
   e salve o perfil. A porcentagem da barra sozinha não fornece o valor absoluto.
3. Na aba Calibração, clique **Capturar em 5 segundos** e use **Alt+Tab** para abrir o jogo.
   Depois dos cinco segundos, volte ao painel e confira a imagem. Se aparecer o navegador,
   repita a captura. **Cancelar captura** interrompe uma solicitação pendente; se uma chamada
   nativa já começou, seu resultado será descartado quando cancelada.
4. Confira o título capturado. Se houver alerta de diferença, copie o título exato sugerido
   apenas quando a imagem for do jogo e ajuste `safety.client_window_title` em Perfil e regras.
   Salve o perfil e retorne a Calibração antes de desenhar as regiões.
5. Selecione **hp_bar** e desenhe a região da barra de vida. Mude para amostrar cor e clique
   na parte preenchida. Repita com **mana_bar**.
6. Para **ui_anchor**, escolha um elemento fixo da interface e recorte a região como template.
   Evite números de vida/mana e elementos que mudam durante o jogo.
7. Use **Testar leitura**, confira os percentuais e as pendências. Clique em **Salvar calibração**
   antes de sair da aba; depois clique em **Reiniciar** no painel para aplicar.

A aba Calibração recarrega o arquivo salvo quando é aberta. Um rascunho não salvo pode
ser perdido ao trocar de aba. Por isso, configure o perfil primeiro e salve a calibração
antes de navegar para outra seção.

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
