# Primeiro teste no cliente oficial Linux — 30/11/2026

**Resultado: cliente instalado e aberto; captura e observação do menu inicial verificadas,
sem login e sem personagem conectado. Isso não comprova que o ciclo de jogo funciona.**

## Ambiente e revisão

- Cliente Linux baixado pela página oficial: https://www.tibia.com/account/?subtopic=downloadclient
- Versão indicada pelo launcher: `15.40.bc14e9`.
- Desktop Linux x86_64 / X11; janela do cliente com 1020 × 650 pixels.
- Código testado: `c191024e576833e26f106a5064e0d855ac8bb889` (0.3.2).
- Árvore dos arquivos-fonte conferida: `ff71d83a7fb06fb097f8c1a77bbf01b7a42dc5af`.
- Python do runtime, dependências do projeto e MSS 10.2.0. Não foi um teste em Windows.

A obtenção do código por Git retornou HTTP 429. Foi utilizada uma cópia dos arquivos
rastreados, atualizada com os arquivos da revisão publicada; a árvore Git calculada
coincidiu com a revisão acima.

## O que foi efetivamente feito

1. Download do pacote Linux pelo navegador, extração e execução do launcher.
2. Instalação dos arquivos do jogo pelo próprio launcher, aproximadamente 356 MB.
3. Abertura do cliente na tela inicial com os botões Login e Create New Account.
4. Abertura das opções e da lista de hotkeys por interação assistida, sem alterar bindings.
   Escape fechou a janela de opções. Essas interações não usaram o backend pynput do robô.
5. Captura da janela pelo `mss_capture` do projeto e leitura por `ScreenPerception`.
6. Calibração temporária, exclusiva para o menu inicial: referência visual e template
   da tela fora do jogo. Não é um perfil pronto para reconhecer um personagem.
7. Teste negativo com a referência visual coberta em uma cópia da imagem: leitura recusada.
8. Inicialização de `BotApp` em modo real/observação e solicitação de início. O controlador
   reconheceu o estado offline e permaneceu pausado, sem erro no laço e sem chamar
   o envio de entrada física.

Houve um teste preliminar de captura do launcher e duas execuções no menu do cliente.
Os números abaixo correspondem à última execução do menu.

| Verificação | Resultado |
|---|---|
| Capturas medidas | 10 |
| Dimensão da imagem | 1020 × 650, RGB |
| Captura: mediana | 1.06 ms |
| Captura: maior amostra | 51.95 ms |
| Leitura visual registrada | 2.61 ms |
| Interface de referência | Reconhecida |
| Conexão observada | Offline |
| Vida, inventário e equipamento | Desconhecidos |
| Referência visual coberta | Rejeitada |
| Modo observação | Ativo |
| Estado após início | PAUSADO |
| Chamadas ao backend para enviar comandos | 0 |
| Erro no runtime | Nenhum |

A observação do runtime durou aproximadamente dois segundos por execução. A amostra
não é um benchmark de gameplay, não permite estimar FPS e não substitui testes prolongados.
Resultados estruturados: [official-linux-20261130.json](tests/official-linux-20261130.json).

## Obstáculos encontrados

O download direto por linha de comando retornou HTTP 403; o download pelo navegador
na página oficial funcionou. Nas primeiras tentativas, o launcher informou
`Application is already running, stopping startup.`, sem uma instância identificada
pela consulta de processos. Em uma execução de diagnóstico, a inicialização prosseguiu;
a causa dessa diferença não foi isolada. O diagnóstico temporário foi encerrado depois,
e o cliente permaneceu aberto para repetir o teste de observação.

A instalação das dependências do pynput falhou na resolução do pacote six neste ambiente.
MSS foi instalado separadamente. A captura e o modo observação funcionaram, mas o envio
de teclas/mouse pelo robô e a tecla global de emergência não foram validados.

## O que continua pendente

Não houve login, criação de conta ou uso de credenciais. Não foram verificados:

- Vida/mana de um personagem, cooldowns, condições e cura.
- Posição, identificação de criaturas/jogadores/corpos, navegação, combate e loot.
- Contagem de inventário, organização de mochilas e trocas reais de equipamento.
- NPCs, compra, venda, depósito, market e reposição.
- Treino de skills, exercícios e treino offline.
- Recuperação de falhas em gameplay, reconexão e sessões prolongadas.

A próxima validação exige um personagem conectado em uma sessão de teste, começando
por leitura de vida/mana em observação. O preset oficial continua sendo uma referência
de controles; este teste não estabelece compatibilidade universal com OTs.
