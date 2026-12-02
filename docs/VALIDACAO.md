# Validação

A entrada por cliques no cliente do Albion foi confirmada pelo usuário no teste anterior. A arquitetura 1.0.2 precisa de nova coleta em jogo real antes de se afirmar que coleta, luta, retorna ou opera inventário de maneira confiável por longos períodos.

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
