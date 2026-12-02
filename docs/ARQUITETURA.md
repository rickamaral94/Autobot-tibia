# Arquitetura Albion

O `Agent` é o único dono das entradas. `FrameSource` captura a área cliente em um produtor próprio, limitado a até cinco ciclos por segundo. O monitor de vida acompanha esses quadros durante a chamada bloqueante ao modelo. Capturas não usam teclado nem uma pasta do jogo.

O Ollama fica fixado em `127.0.0.1:11434`, com modelo de visão local, esquema JSON e recusa de modelos cloud/redirecionamentos. Cada proposta contém uma ação, fatos visíveis e a região do destino. O texto da tela é dado, não instrução. A política verifica cena, vida, zona, alvo, perfil, cooldown conhecido e mudanças de pixels/janela antes da entrada física. Campos ambíguos permanecem desconhecidos.

O quadro é revalidado após a inferência; respostas com mais de 45 segundos são descartadas. Isso pode bloquear modelos lentos. Não se estende automaticamente a validade de uma decisão para fazê-la agir. Uma resposta inválida tem uma única nova tentativa; cinco leituras sem ação válida e repetições sem progresso encerram a sessão com motivo.

A estratégia tem fases de trabalho, retorno, depósito e recuperação. Quando a região é reconhecida, uma cidade conectada e uma área de trabalho podem ser selecionadas pela malha permitida. Essa escolha é uma política do agente, não uma garantia de rendimento ou segurança. A referência de uma saída não equivale a um pixel clicável: o alvo ainda precisa ser visto na imagem atual.

`MutationJournal` grava uma operação antes de arrastar um item. Reiniciar o aplicativo não apaga uma pendência. Depósito exige item/contagens e leitura coerente nas duas regiões; equipamento exige confirmação visual do item. Uma pendência sem evidência impede outra operação até conferência explícita.

Parar cancela o token de execução, inclusive durante a inferência. Um worker anterior ainda vivo impede início concorrente. Mouse e teclas mantêm liberação em `finally`; foco, área cliente e janela que cobre o ponto são verificados antes de entradas. O monitor também recebe o cancelamento ao terminar a sessão.

A SQLite mantém até 100 mil eventos, com consulta paginada e parâmetros SQL. A API escuta somente loopback, exige token para dados/comandos e limita tamanho do corpo. O painel exibe textos com `textContent` e não executa conteúdo de logs ou da IA. Imagens/relatórios não são enviados automaticamente.

O catálogo é comprimido e tem proveniência. Itens, receitas, criaturas e regiões são fatos de snapshot. As consultas de mercado agrupam itens, usam gzip/cache e recuam após HTTP 429. Preços ausentes não viram zero. Não há confirmação automática de compras/vendas, execução do minijogo de pesca, automação PvP ou travessia de portais dinâmicos.
