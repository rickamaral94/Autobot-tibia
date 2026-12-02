# Autobot com visão local — 0.3.12

A sessão visual executa uma instância do `Controller` original. O controlador
anterior do painel fica pausado; dois executores não podem atuar simultaneamente.
O usuário escolhe o perfil no launcher, abre o painel e clica em Iniciar. A opção
visual vem marcada no cliente real. O prazo de Alt+Tab segue
`safety.startup_delay_s` (padrão 8 segundos). Em seguida vêm foco, leitura,
validação e estabilização. O teste curto de deslocamento continua separado.

## Paridade de decisão

| Função | Módulo original | Execução nesta integração |
| --- | --- | --- |
| Cura, poções, reserva de mana | Healing | Hotkeys do perfil, prioridade e cooldown originais |
| Alvos, ataques, perseguição, emergência | Combat e Controller | Alvos permitidos e distância observada; aterramento na battle list se necessário |
| Loot e recipientes | Looting | Política original, identificação de corpos, confirmação de transferência |
| Rotas, mudança de andar, retorno | RouteRunner e navegação | Rotas existentes; posição mundial deve ser realmente conhecida |
| Suprimentos e orçamento | Planner e trade | Estoque observado, reserva de custo, limites originais |
| Compra, venda e depósito | Procedimentos de trade | Executor original com âncoras e leitura de preço/quantidade |
| Equipamentos e sets | EquipmentManager | Elegibilidade, zona segura, confirmação e proteção de itens originais |
| Skills e treino | Training e SkillTraining | Fila, ferramentas, cargas, modos e restauração originais |
| Comida, recuperação e descanso | Rest | Regras e atalhos do perfil |
| Catálogo, aprendizado e diagnóstico | Ctx, Planner, Feedback | Mesmo catálogo; memória persistida no mesmo banco/escopo do perfil real |

Integração não significa configuração nem validação em hardware. A lista no painel
mostra quais funções estão habilitadas e quais ainda dependem de configuração ou
entrada calibrada. A aba Conhecimento continua com catálogo, mapas e economia.

## O que a visão pode afirmar

O Ollama roda localmente. O modelo produz `VisualObservation`, com confiança por
campo, nunca comandos arbitrários. Campos ausentes/ilegíveis permanecem
`Obs.unknown`. Percentuais não criam máximos absolutos. Inventário/equipamento
parcial não permite inferir ausência de itens. Monstros exigem classificação
explícita; o executor visual recusa atacar jogadores.

O timestamp de cada campo é o da captura, não o fim da inferência. Leituras acima
do limite do perfil são inválidas. Fontes já configuradas (barras/OCR/arquivo de
estado) continuam contribuindo com campos frescos, sem renovar os da IA. Durante
uma inferência lenta não há um reflexo de cura independente; esta versão não é
adequada a combate que exija resposta mais rápida que a inferência local. A
integração para e informa os dados/tempos inválidos, em vez de ampliar o limite
silenciosamente.

A tela comum não expõe posição mundial, conteúdo de mochila fechada nem saldo
bancário oculto. O modelo não pode completar isso com o perfil ou inventar um
mapa. O perfil de fábrica tem manutenção, regras vazias e uma rota modelo de
espera: ele **não é uma caça pronta**. Calibração automática de barras não cria
hotkeys ou trajetos.

## Execução física

O Arbiter continua escolhendo emergência > cura > combate > loot > navegação >
comércio, com cooldowns, deduplicação, confirmação e barreiras de transação. Se o
executor original suporta o comando, conserva suas proteções e o payload original.
Operações mutáveis não ganham um caminho alternativo por sugestão do modelo.

Para WALK_TO/ATTACK/USE_AT ainda sem entrada calibrada, o modelo pode localizar
apenas o comando já decidido. Tipo e identidade devem coincidir; alvo ambíguo,
resposta atrasada ou mudança de janela/cena descarta a ação. O clique fica na área
cliente e é revalidado por HWND, geometria, foco e janela sob o ponto.

F12, EMERGÊNCIA, Pausar, Parar e observação sinalizam cancelamento imediato,
inclusive durante uma chamada ao Ollama. A resposta posterior não pode enviar
entrada. Nova sessão/reinicialização aguarda o término do worker anterior. Fechar
o programa sinaliza cancelamento sem aguardar a inferência. Custos reservados e
transações interrompidas são preservados no controlador do painel.

## Evidência e limites dos testes

`tests/test_visual_bridge.py` compara o ciclo completo original e o contrato visual
com o mesmo mundo simulado: comandos, estados, loot e gastos coincidem. Também
cobre treino, equipamentos, prioridade de cura, campos desconhecidos, cancelamento,
classificação de jogadores e sessão efetiva com modelo/desktop falsos.

O teste de Chromium verifica Iniciar, contagem, pendências por função e ZIP. O
smoke Windows usa uma janela sintética para captura e entrada reais. Nenhum desses
testes comprova precisão do modelo Qwen, latência no PC do usuário, captura no
Tibia real ou uma sessão de caça autônoma. Não há cliente/jogador conectado neste
ambiente.

O ZIP local contém até três imagens, observações, decisões, latências, bloqueios,
funções e resumo do controlador. Eventos em memória são limitados a 2.000 e os
logs em disco usam a rotação existente. Não há envio automático das imagens.


## Captura alternativa e diagnóstico — 0.3.13

Após uma captura MSS preta/inválida, `WindowDesktop` tenta a API nativa
Windows.Graphics.Capture por HWND exato. O recorte cliente usa os limites DWM
físicos; não há escala estimada. Geometria, foco e qualidade continuam obrigatórios.
A borda de captura do Windows segue o padrão do sistema. O adaptador não modifica
o jogo nem garante acesso a conteúdo protegido. Ambas as APIs podem falhar.

`Diagnosticar captura (sem cliques)` captura uma imagem sem consultar modelo e sem
usar o perfil de caça. O ZIP registra tentativas, método escolhido, brilho, fração
preta e dimensões. Somente uma imagem válida do cliente é incluída; erros ficam no
JSON. O número de versão dos relatórios de navegação agora acompanha o aplicativo.

Dependência Windows fixada em `windows-capture==2.0.0` (MIT), com wheel ABI3 x64.
A biblioteca e suas dependências são incluídas no EXE e verificadas no autoteste
congelado. O smoke nativo força MSS preto numa janela sintética e exige WGC válido,
recorte correto e confirmação da cor do alvo. Isso não valida o Tibia real.

Referências: [biblioteca](https://github.com/NiiightmareXD/windows-capture/tree/main/windows-capture-python),
[API Microsoft](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture),
[limites DWM](https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/nf-dwmapi-dwmgetwindowattribute).


## Fonte nativa — 0.3.15

A fonte `tibia_screenshots` é explicitamente selecionada e salva em
`logs/visual/capture-options.json` pelo painel. O padrão continua sendo Windows;
nenhuma tecla Insert é enviada só por instalar/abrir o programa. A pasta sugerida
é `%LOCALAPPDATA%/Tibia/packages/Tibia/screenshots`, sem caminho pessoal embutido.
A API de opções exige token e impede alterações enquanto há worker visual ativo.

Cada captura verifica janela/foco, fotografa os metadados PNG da pasta, envia o
Insert configurado pelo usuário para Take Screenshot e espera um arquivo novo ou
alterado, com duas leituras estáveis de tamanho/data. O PNG precisa decodificar por
completo e ser não preto. As dimensões precisam corresponder à área cliente física
ou à escala do monitor confirmada por `GetScaleFactorForMonitor` (tolerância de
1 pixel para arredondamento). O PNG é mantido na resolução original; coordenadas
normalizadas são mapeadas para cliques físicos. Sem confirmação independente do
Windows, dimensões divergentes continuam bloqueadas. Não há escala adivinhada
nem reutilização da última imagem. O timestamp é anterior à solicitação,
conservando a idade da evidência. Insert é uma tecla especial, liberada mesmo após
cancelamento/falha de foco. F12 e os controles do painel continuam cancelando o fluxo.

No modo nativo, o diagnóstico pode enviar Insert; `clicks_sent: 0` significa zero
cliques de jogo, e `native_capture_requests` mostra as solicitações separadamente.
A origem vale também para os demais modos visuais. A IA, as regras do controlador
e os requisitos de perfil/observação continuam os mesmos; nenhuma rotina de caça
é criada pelo carregamento de um PNG.

A opção `cleanup_previous`, ativada por padrão, mantém o último PNG solicitado
pelo robô e apaga o anterior apenas depois de receber e verificar o novo. Arquivos
preexistentes e arquivos editados são preservados. Um registro persistente de
nome, tamanho, data e SHA-256 permite limpar o último print de uma sessão anterior.
Falha de exclusão interrompe novas solicitações até que a limpeza funcione.

As capturas são sob demanda, limitadas a até 5 solicitações/s; o intervalo aumenta
conforme a latência de gravação. Isso não implica inferência de IA a 5 FPS. Com
limpeza não há teto cumulativo de 512 MB; a reserva mínima de 512 MB livres
permanece. Desativar a limpeza conserva os novos PNGs e o limite cumulativo de
512 MB por sessão. Keep Backlog e capturas automáticas devem ser desativados para não misturar quadros. Uma rajada com vários PNGs novos é rejeitada, sem escolher arbitrariamente o mais recente. Quadros
parciais, diretórios remotos/ausentes, ausência de PNG novo e dimensões erradas
produzem mensagens no relatório e não autorizam movimentos.

A validação nativa Windows mantém uma janela sintética ativa enquanto um worker
envia dois Inserts físicos; a janela grava PNGs atuais e o leitor confirma cor,
frescor, exclusão do PNG anterior do robô e preservação do arquivo preexistente. Isso não confirma o fluxo no Tibia real.

## Albion e respostas de navegação — 0.3.16

`CaptureOptions.game=albion` isola a navegação: fonte Windows obrigatória,
janela `Albion Online` ou `Albion Online Client`, prompt próprio e botão de
movimento configurável (`right` por padrão). Nunca envia Insert nessa seleção.
O painel salva a seleção entre sessões; iniciar também salva as opções atuais.
`/api/visual/session` executa o teste curto em vez de instanciar FullSession no
Albion. O controlador de caça, hotkeys, rotas e conhecimento do Tibia não foram
portados. Somente destinos `terrain` são aceitos no teste Albion; minimapa é
recusado antes de qualquer clique. A API de controle antigo não inicia caça
quando Albion está selecionado.

O relatório enviado da 0.3.15 comprovou PNG válido, escala confirmada em 125% e
limpeza do anterior. A falha restante era `Decision(action=click,target=none)`.
O contrato permanece estrito: não se converte esse destino em chão por palpite.
O serviço registra `model_response_rejected`, pede uma nova decisão em uma nova
captura e encerra depois de duas respostas inválidas. Cancelar durante essa
inferência ainda impede nova tentativa ou clique. Isso trata o erro de formato;
não confirma capacidade do modelo de reconhecer destinos em clientes reais.

Ensaios automatizados verificam isolamento dos jogos, persistência de opções,
fluxo de Iniciar, botão direito físico em janela sintética Windows, recusa de
minimapa e recuperação após resposta inválida. Tibia e Albion reais continuam
pendentes de teste pelo usuário; trocar o jogo não comprova captura compatível
nem resolve por si só lentidão ou decisões incorretas do modelo.
