# Arquitetura Albion

O `Agent` é o único dono das entradas. `FrameSource` captura a área cliente em um produtor próprio, limitado a até cinco ciclos por segundo. O monitor de vida acompanha esses quadros durante a chamada bloqueante ao modelo. Capturas não usam teclado nem uma pasta do jogo.

O Ollama fica fixado em `127.0.0.1:11434`, com modelo de visão local, esquema JSON e recusa de modelos cloud/redirecionamentos. Cada proposta contém uma ação, fatos visíveis e a região do destino. O texto da tela é dado, não instrução. A política verifica cena, vida, zona, alvo, perfil, cooldown conhecido e mudanças de pixels/janela antes da entrada física. Campos ambíguos permanecem desconhecidos.

O quadro é revalidado após a inferência; respostas com mais de 45 segundos são descartadas. Isso pode bloquear modelos lentos. Não se estende automaticamente a validade de uma decisão para fazê-la agir. Uma resposta inválida tem uma única nova tentativa; cinco leituras sem ação válida e repetições sem progresso encerram a sessão com motivo.

O `Director` mantém fases de avaliação, inspeção, preparação de equipamento, transporte para trabalho, trabalho, retorno, mercado e recuperação. `CriticalReader` usa Windows.Media.Ocr para carga e tooltip de montaria; a leitura textual substitui esses campos do modelo visual. `SessionOps` inspeciona a grade visível por tooltips, catálogo e geometria; slots não reconhecidos ou páginas abaixo deixam a inspeção incompleta. A carga alta pode autorizar retorno mesmo com inventário parcial, mas nunca autoriza vender itens sem nome próprio confirmado. Quando a região é reconhecida, uma cidade conectada e uma área de trabalho podem ser selecionadas pela malha permitida. Essa escolha é uma política do agente, não uma garantia de rendimento ou segurança. A referência de uma saída não equivale a um pixel clicável: o alvo ainda precisa ser visto na imagem atual.

`MutationJournal` grava uma operação antes de arrastar um item. Reiniciar o aplicativo não apaga uma pendência. Depósito exige item/contagens e leitura coerente nas duas regiões; equipamento exige confirmação visual do item. Uma pendência sem evidência impede outra operação até conferência explícita.

Parar cancela o token de execução, inclusive durante a inferência. Um worker anterior ainda vivo impede início concorrente. Mouse e teclas mantêm liberação em `finally`; foco, área cliente e janela que cobre o ponto são verificados antes de entradas. O monitor também recebe o cancelamento ao terminar a sessão.

A SQLite mantém até 100 mil eventos, com consulta paginada e parâmetros SQL. A API escuta somente loopback, exige token para dados/comandos e limita tamanho do corpo. O painel exibe textos com `textContent` e não executa conteúdo de logs ou da IA. Imagens/relatórios não são enviados automaticamente.

O catálogo é comprimido e tem proveniência. Itens, receitas, criaturas e regiões são fatos de snapshot. As consultas de mercado agrupam itens, usam gzip/cache e recuam após HTTP 429. Preços ausentes não viram zero. `MarketRunner` é separado do planejador de preços: vende somente famílias de matérias-primas próprias, pela cotação imediata na tela. `SaleJournal` grava quantidade e prata antes do único envio e só conclui com ambas as variações exatas. A pendência sobrevive ao reinício; pode ser reconciliada por auditoria completa ou encerrada pelo usuário após conferência no jogo. Não há compras, criação de ordens, execução do minijogo de pesca, automação PvP ou travessia de portais dinâmicos. A navegação e os adaptadores de inventário/mercado ainda precisam de validação em sessão real.


## Núcleo de tarefas 1.2.0

`TaskRuntime` registra etapa, envio, confirmação e tentativas de recuperação. O objetivo de carga alta é selecionado antes das operações de interface. `SessionOps.ensure_mount` usa candidatos geométricos de uma barra de controles e um tooltip novo após hover; um candidato visual sozinho não autoriza input. A tarefa mantém o estado desejado e uma única mudança pendente. O modelo continua empregado em navegação, reconhecimento de alvos e painéis; não foi substituído por um detector geral treinado.

`BagPages` mescla linhas com sobreposição conhecida. Identidades de slots são distintas de famílias de itens, preservando duas pilhas iguais quando a posição é comprovada. Ambiguidade, falta de sobreposição ou ausência de fim confirmado deixam a inspeção incompleta. `OwnedItem.page` permite voltar à página antes de reconfirmar a peça a equipar. `Inventory.fresh` evita usar contagens antigas como cotação atual após coleta/loot.

`ZoneTracker` aceita nome nativo ou exige duas observações consistentes do modelo para uma mudança. `Recovery.feed` acompanha quadros durante a inferência e conserva evidência de translação do cenário em várias áreas. Isso serve como indício de deslocamento, não prova de chegada; chegada exige identificação da região. Ganho de recursos só é contado como confirmado entre duas inspeções completas com contagens conhecidas.

`SaleJournal` escreve prepared antes da conferência final e sent_pending imediatamente antes da chamada de entrada. Falha anterior à chamada libera somente prepared. Reinício preserva sent_pending e registros legados sem fase; não reenvia transação incerta. A implementação ainda depende da validação das telas reais do inventário e mercado.
