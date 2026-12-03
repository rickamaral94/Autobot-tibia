# Validação

A entrada por cliques no cliente do Albion foi confirmada pelo usuário no teste anterior. A arquitetura 1.1.0 precisa de nova coleta em jogo real antes de se afirmar que coleta, luta, retorna ou opera inventário de maneira confiável por longos períodos.

A suíte automatizada verifica contratos do modelo, decisões inválidas, alvos não jogadores, tier/canalização/carga, vida e atalhos, geometria e pixels, janela permitida, cancelamento de inferência, sessão com mais de três ações, relatório/limpeza de imagem, persistência de operações, proveniência/receitas/rotas e API local. Os testes de domínio foram refeitos para os contratos do Albion; números de testes de versões anteriores não validam a migração.

O ensaio nativo Windows verifica MSS, alternativa WGC, recorte, escala disponível, clique esquerdo/direito, tecla de habilidade, cancelamento e rejeição de quadro antigo após resize em janela sintética. O executável é iniciado sem Python no PATH, em pasta com caracteres acentuados, com dois self-tests e preservação da configuração.

Chromium verifica persistência da estratégia, captura sem entrada, início de sessão, prévia, atlas, catálogo, planejamento de receitas, indicação de atividades sem executor, exportação, HTML em logs e largura móvel.

No cliente real, use o diagnóstico, confira a imagem e o servidor e execute uma sessão curta em área conhecida. Baixe o relatório ao parar. Compare ações enviadas, imagem e resultado observado; não use somente o texto do modelo como confirmação de sucesso. Aumentar o tempo exige evidência de estabilidade, não apenas ausência de mensagem de erro.

## Regressão de percepção 1.0.2

Os dois relatórios recebidos em 02/12/2026 mostraram captura MSS válida e nenhuma entrada. As respostas falhavam por falta de região do destino ou deixavam o estado vivo sem confirmação. O contrato grande e majoritariamente opcional foi substituído por observação, proposta e verificação de chão com todos os campos explicitamente obrigatórios. Valores desconhecidos continuam bloqueados quando a política exige evidência.

O mesmo Ollama 0.40.19 e qwen3-vl:2b-instruct foram executados em CPU sobre uma captura privada enviada pelo usuário. O replay de navegação leu 2227/2227, Yew Wood, zona amarela e personagem vivo; propôs chão à direita e passou pela verificação de chão e pela política em quadro estático. Nenhuma entrada física foi enviada. A região da barra cheia também foi localizada independentemente por pixels. As imagens e respostas privadas não fazem parte do repositório.

O ensaio estático não comprova movimento, coleta ou combate no cliente real. A política continua descartando decisões com mais de 45 segundos, mudança de janela/cena/destino ou alvo não confirmado. O tempo de CPU deste replay não é medição da máquina do usuário.

A leitura adicional de status foi separada da região/minimapa: no replay, isso corrigiu energia (241/241), montaria e ausência de painel grande. A lista de habilidades prontas continuou incorreta na imagem montada; por isso, combate e habilidades exigem agora confirmação explícita de personagem sem montaria, mesmo quando a IA declara teclas prontas. Essa barreira tem teste próprio e não comprova reconhecimento geral de cooldowns.

O replay completo do modo misto também produziu movimento e confirmação de chão, com as leituras de status separadas. Na CPU de teste, uma execução fria levou cerca de 92 s e seria recusada no fluxo real pelo limite de 45 s; o teste de política usou quadros estáticos com tempo renovado, sem simular uma sessão ao vivo. A suíte final desta correção tem 66 testes aprovados localmente.

## Regressão de alvos e progresso 1.0.3

O novo relatório de 02/12/2026 registra modo contínuo, oito entradas e parada por repetição sem progresso. A IA classificou o próprio personagem montado como madeira tier I nos pontos centrais (500,400) e (500,500). O caso foi reproduzido nos testes de decisão: verificação separada rejeita montaria/jogador e procura chão alternativo. Não se removeu o limite de tentativas.

Os testes cobrem confirmação explícita do objeto, controle de desmontar, leitura de tier após inspeção sem clique, estado de montaria, memória de pontos alternados sem efeito, HUD sem movimento, recuperação com mais de três entradas, canalização e limite de tentativas. A inspeção preserva a idade da leitura inicial para o limite de 45 segundos; um tooltip próprio não reinicia esse prazo.

O mesmo Ollama 0.40.19 e qwen3-vl:2b-instruct classificou o ponto de coleta errado da captura privada como montaria. Ensaios de imagens não enviam mouse/teclado nem comprovam coleta ou combate no cliente real.

No ensaio focado do controle, a localização e a identificação visual foram feitas pelo modelo sobre a barra da captura privada, com o estado montado previamente conhecido: o modelo localizou o ícone de montaria e leu A. A transformação do recorte para a janela foi conferida sem enviar entrada. O estado conhecido nesse ensaio não substitui uma sessão ao vivo.


## Regressão de carga e montaria 1.1.0

O terceiro relatório de 02/12/2026 mostra sete entradas de montaria. A leitura visual informou 0%/desconhecido, mas a captura contém 7% em verde e 243% em vermelho; o tooltip diz Montar, indicando personagem desmontado. Um replay local de OCR sobre essa captura privada leu 243% e Montar sem enviar entrada. O replay usou Tesseract apenas no desenvolvimento Linux; o aplicativo usa Windows.Media.Ocr, verificado separadamente em janela sintética e dentro do executável congelado.

Os testes acrescentados cobrem prioridade da carga a pé, retorno com inventário parcial, objetivo persistente na cidade, transição única de montaria, substituição de carga incorreta do modelo, ferramentas próprias, tier limitado à ferramenta, preparação de set, transporte para uma área após a venda e travessia permitida com carga alta. Casos de transação verificam mudança da cotação, item incorreto, quantidade e prata, persistência após reinício e ausência de reenvio de resultado incerto. A grade de inventário precisa de bordas periódicas; ruído não comprova slots. A interface do mercado tem limite para interações sem avanço.

Os ensaios de domínio e interfaces sintéticas não demonstram reconhecimento de uma mochila real completa nem execução de uma rota e venda de ponta a ponta no jogo. Páginas de inventário fora da área visível não são roladas automaticamente nesta versão. Sem inspeção completa, coleta/caça permanecem bloqueadas; retorno com carga alta ainda é permitido e matérias-primas podem ser identificadas na lista do mercado. As imagens e os relatórios privados não fazem parte do repositório.


## Execução por tarefas 1.2.0

Os relatórios 4 e 5 mostram sessões distintas que abortam após ler 243% de carga e antes da primeira entrada; o relatório 6 repete a sessão do 5. A causa registrada é a proposta wait ao procurar o controle de montaria. A versão separa localização, estado desejado e retorno observado, e escolhe o objetivo antes dessa dependência.

A regressão local examina os candidatos geométricos nas imagens privadas dos relatórios 3 a 6, sem enviar entrada e sem publicar as imagens. A suíte usa ainda uma imagem sintética de barra de controles e sensores de texto para verificar o executor real de montaria, bloqueando qualquer chamada de decisão ao modelo nesse caminho.

`scripts/smoke_autonomy_windows.py` acrescenta um ensaio nativo que não substitui a função de montar: o controle recebe hover/mouse reais, abre tooltip, passa pelo Windows.Media.Ocr, muda o estado após clique e precisa ser confirmado. O ensaio exige montar uma vez, não repetir quando já montado, desmontar e bloquear inputs após cancelar. A janela tem o título permitido, mas é sintética; não é um cliente do Albion.

Outros casos incluem início com carga alta sem auditoria bloqueante, rolagem até o topo, páginas com sobreposição, contagem sem duplicação, página de origem de equipamento, venda ainda não enviada versus enviada, mudança de região, animação de avatar sem deslocamento e translação coerente de cenário. Esses ensaios não substituem os marcos de jogo do plano aprovado.
