# Autobot Albion

Agente visual local para **Albion Online**, com servidor padrão **Américas**. O projeto inclui sessão contínua, atlas, catálogo, receitas, estratégias por atividade, consultas de preços e executável portátil Windows.

A entrada por clique foi confirmada pelo usuário no teste inicial. A nova arquitetura de coleta, combate, inventário e retorno **ainda precisa de validação em sessões reais**. Uma função implementada com validações não é garantia de autonomia, lucro ou ausência de perda.

## Usar no Windows

Baixe `AutobotAlbion.exe` nos Releases, abra **Albion Online — cliente real** e clique **Abrir painel**. O modelo Ollama local já instalado pode ser reaproveitado. Conecte o personagem, confira a atividade e use **Iniciar sessão**. Há oito segundos para Alt+Tab; a janela precisa ficar em primeiro plano. **Parar**, **F12** e o botão **EMERGÊNCIA** cancelam novas entradas, inclusive respostas da IA que chegarem depois.

Configuração e logs ficam em `%LOCALAPPDATA%\AutobotAlbion`. O programa não faz login. A captura é da área cliente da janela, via MSS e Windows.Graphics.Capture. A última imagem é substituída; cada relatório contém até três imagens e os dez relatórios mais recentes são mantidos.

## Execução por tarefas — 1.2.0 (em validação)

A avaliação escolhe o objetivo antes de procurar a montaria. Com carga alta, inicia retorno/venda usando inventário parcial e deixa a inspeção completa para o destino. O controle da montaria é localizado por geometria de uma barra de botões; cada candidato só pode receber clique depois de um tooltip novo Montar/Desmontar. Essa tarefa não depende de o modelo escolher uma ação de montagem. A busca é ampla e se adapta à imagem; layouts sem âncoras reconhecidas ainda podem exigir recuperação.

O painel mostra tarefa, etapa, motivo e último resultado confirmado. Cada falha recuperável tem um orçamento de tentativas. Uma mudança já enviada continua pendente até confirmação, sem outro toggle. OCR de tooltip usa texto novo após hover, sem uma posição fixa para a caixa de texto.

A inspeção de mochila agora percorre páginas com rolagem, confirma topo/fim e exige sobreposição de linhas antes de somar itens. Linhas repetidas ambíguas mantêm o inventário incompleto. Equipamentos guardam a página de origem e são reconfirmados antes do arraste. O registro distingue cobertura completa de inventário que ficou desatualizado após coletar/lootear.

A região pode ser corroborada por OCR; uma mudança apenas relatada pelo modelo exige outra observação consistente. Navegação usa deslocamento coerente do cenário em múltiplas áreas para avaliar progresso, excluindo o avatar/HUD. Uma venda preparada e ainda não enviada pode ser recuperada; uma venda enviada ou de resultado incerto mantém a proteção contra duplicação.

**Evidência disponível:** a versão anterior passou testes de regras, mas abortou nas capturas reais antes de clicar. O novo ensaio Windows executa captura, ancoragem, hover, OCR nativo, entrada física e retorno observado em uma interface sintética, incluindo duas transições e supressão de repetição. Os relatórios privados são usados apenas em replay local. Isso ainda não comprova viagem, coleta/combate ou venda completos no Albion.

[Plano aprovado e critérios de aceitação](docs/PLANO-AUTONOMIA.md). Uma etapa implementada só passa a validada em jogo após resultado observado no cliente real.

## Avaliação e objetivo persistente — 1.1.0

Ao iniciar uma sessão mista/coleta/PvE, o agente lê a carga por OCR local do Windows e inspeciona equipamentos e mochila por nomes dos tooltips. O modelo localiza regiões da interface; carga, identidade de itens e valores de venda exigem texto observado. Leitura ausente permanece desconhecida. A inspeção pode levar alguns minutos, dependendo da mochila e do modelo; o painel mostra o item em análise. Inventário com páginas não inspecionadas permanece incompleto. Na 1.2.0, a inspeção tenta percorrer essas páginas com rolagem e validação de sobreposição.

Carga alta tem prioridade sobre coleta/caça: o agente mantém o objetivo de retorno e venda até reavaliar os materiais. Considera também a carga a pé, mesmo quando a capacidade da montaria reduz o percentual atual. Montar/desmontar tem um estado desejado e uma única transição pendente; animações do personagem não autorizam outro toggle.

A venda autorizada é imediata, de **matérias-primas**, para ordens de compra disponíveis no mercado da cidade. Equipamentos, ferramentas e montaria são preservados. Quantidade, preço, retorno líquido e prata são lidos duas vezes antes do envio. O registro persistido exige redução dos itens e aumento líquido da prata antes de outra venda; resultado incerto não é reenviado. Não há compras automáticas nem criação de ordens.

Coleta/caça exigem um set próprio identificado. A coleta precisa da ferramenta correta e limita o tier à ferramenta disponível. Peças próprias de coleta podem ser equipadas e conferidas antes do trabalho; sem set/ferramenta, o painel informa o que falta. Após vender, o agente reavalia e propõe uma região de trabalho por conexões estáticas azuis/amarelas. A rota de retorno evita mais travessias amarelas antes de minimizar o número de travessias. Isso não mede ameaças dinâmicas nem garante uma viagem segura.

**Estado de validação:** testes de regras, transações e interface; replay do relatório privado para a carga de 243% e o tooltip Montar; OCR e executável ensaiados em Windows sintético. O reconhecimento de toda a mochila, a navegação até a cidade e a venda completa **ainda não foram demonstrados em uma sessão real do Albion**. Uma tela não reconhecida interrompe com motivo, sem inventar estoque ou repetir a venda.

## Execução e cobertura

| Área | Implementação desta versão |
|---|---|
| Sessão | Contagem inicial, captura exclusiva, agente contínuo, limites de tempo/ações, observação, cancelamento e relatório |
| Coleta e PvE | Propostas visuais de recursos/criaturas, tier, zona, canalização, vida, alvo não jogador, habilidades visíveis/prontas e revalidação do destino |
| Estratégia | Avaliação inicial, objetivo persistente, preparação de set próprio e retorno para venda conforme vida/carga; saídas exigem nome observado |
| Vida | Calibração automática da barra vermelha, duas leituras de pixels, monitor paralelo e atalho de cura configurado e identificado; sem evidência, combate é bloqueado |
| Inventário | Arraste condicionado a item/painel/slots identificados; registro antes da entrada e conferência do retorno; operação incerta impede repetição |
| Atlas | 1.333 regiões e 2.605 saídas do snapshot, busca, visualização interativa e rotas por zonas permitidas; conexões dinâmicas excluídas |
| Catálogo | 12.255 itens localizados, 9.980 registros com receitas, 5.479 criaturas e 9.080 habilidades de referência, tiers, materiais e atributos selecionados |
| Economia | Consultas e planejamento; executor experimental de venda imediata de matérias-primas próprias, com cotação visível e confirmação por quantidade/prata |
| Pesca, fabricação, refino, Brumas, Estradas, facções, arena e guildas | Referência e planejamento. Minijogo de pesca, compras, ordens, travessias dinâmicas e PvP não têm executor habilitado |

O executor não inventa coordenadas mundiais a partir da tela, não considera inventário fechado como vazio e não transforma dados ausentes em valores zero. “Resultados relatados pela IA” e “ações enviadas” são métricas diferentes. O modelo local pode interpretar errado; o fluxo interrompe após respostas inválidas ou repetições sem progresso.

### Fonte dos dados

Snapshot de [ao-data/ao-bin-dumps](https://github.com/ao-data/ao-bin-dumps), revisão `d277a5cf8a76535f1dccadbf35b36350ae2665aa` de **26/11/2026**. A importação extrai metadados factuais; não inclui imagens, descrições de itens nem código do cliente. Fonte, hash e aviso de autoria constam no [manifesto](autobot/knowledge/data/manifest.json). A base é referência offline e não comprova recursos ativos, localização de jogadores, preço, posse ou desbloqueio.

As estratégias incluem resumos próprios de guias oficiais e políticas explícitas do agente. As cidades e os bônus variam; o planejador não presume um retorno fixo. Preços usam a [API do Albion Online Data Project](https://www.albion-online-data.com/api/) e não enviam ordens ao jogo.

## Desenvolvimento

```sh
python -m pip install -e ".[dev,real,ui]"
python -m autobot validar
python -m pytest -q
python -m autobot painel --modo sim
python -m autobot painel --modo real
```

O simulador é uma fixture de interface e entradas: não reproduz todas as mecânicas do jogo nem valida rendimento ou sobrevivência. Testes nativos Windows usam uma janela sintética para verificar cliques, teclas, captura e cancelamento. A interface é testada em Chromium, incluindo exportações e tela móvel.

Para reconstruir a base factual:

```sh
python scripts/update_knowledge.py --source-dir /tmp/albion-source
```

Os arquivos fonte devem pertencer à revisão fixada no script. As referências de recursos descrevem templates, não respawn ao vivo. O planejador não converte a posição do atlas diretamente em um clique: o destino ainda precisa ser identificado no quadro atual.

[Arquitetura e limites](docs/ARQUITETURA.md) · [Windows](docs/WINDOWS.txt) · [Validação](docs/VALIDACAO.md)

## Android

A base nativa Android está em [android/](android/README.md), com foco no [Odin 2 Portal](android/ODIN2-PORTAL.md). A versão 0.2.3 implementa captura autorizada, OCR local, leitura de vida/carga, plano de prioridades e uma tarefa limitada para abrir e inspecionar o inventário com confirmação visual. Coleta/caça/navegação/venda no Albion móvel ainda não estão habilitadas; o teste sintético não certifica autonomia em jogo.
