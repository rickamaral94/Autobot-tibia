# Validação da migração

A entrada por cliques no cliente do Albion foi confirmada pelo usuário no teste anterior. A arquitetura 1.0.0 precisa de nova coleta em jogo real antes de se afirmar que coleta, luta, retorna ou opera inventário de maneira confiável por longos períodos.

A suíte automatizada verifica contratos do modelo, decisões inválidas, alvos não jogadores, tier/canalização/carga, vida e atalhos, geometria e pixels, janela permitida, cancelamento de inferência, sessão com mais de três ações, relatório/limpeza de imagem, persistência de operações, proveniência/receitas/rotas e API local. Os testes de domínio foram refeitos para os contratos do Albion; números de testes de versões anteriores não validam a migração.

O ensaio nativo Windows verifica MSS, alternativa WGC, recorte, escala disponível, clique esquerdo/direito, tecla de habilidade, cancelamento e rejeição de quadro antigo após resize em janela sintética. O executável é iniciado sem Python no PATH, em pasta com caracteres acentuados, com dois self-tests e preservação da configuração.

Chromium verifica persistência da estratégia, captura sem entrada, início de sessão, prévia, atlas, catálogo, planejamento de receitas, indicação de atividades sem executor, exportação, HTML em logs e largura móvel.

No cliente real, use o diagnóstico, confira a imagem e o servidor e execute uma sessão curta em área conhecida. Baixe o relatório ao parar. Compare ações enviadas, imagem e resultado observado; não use somente o texto do modelo como confirmação de sucesso. Aumentar o tempo exige evidência de estabilidade, não apenas ausência de mensagem de erro.
