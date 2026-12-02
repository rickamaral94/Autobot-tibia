# Autobot Albion

Agente visual local para **Albion Online**, com servidor padrão **Américas**. O projeto inclui sessão contínua, atlas, catálogo, receitas, estratégias por atividade, consultas de preços e executável portátil Windows.

A entrada por clique foi confirmada pelo usuário no teste inicial. A nova arquitetura de coleta, combate, inventário e retorno **ainda precisa de validação em sessões reais**. Uma função implementada com validações não é garantia de autonomia, lucro ou ausência de perda.

## Usar no Windows

Baixe `AutobotAlbion.exe` nos Releases, abra **Albion Online — cliente real** e clique **Abrir painel**. O modelo Ollama local já instalado pode ser reaproveitado. Conecte o personagem, confira a atividade e use **Iniciar sessão**. Há oito segundos para Alt+Tab; a janela precisa ficar em primeiro plano. **Parar**, **F12** e o botão **EMERGÊNCIA** cancelam novas entradas, inclusive respostas da IA que chegarem depois.

Configuração e logs ficam em `%LOCALAPPDATA%\AutobotAlbion`. O programa não faz login. A captura é da área cliente da janela, via MSS e Windows.Graphics.Capture. A última imagem é substituída; cada relatório contém até três imagens e os dez relatórios mais recentes são mantidos.

## Correção 1.0.2

Os relatórios da 1.0.1 mostraram captura válida e zero entradas: o modelo omitia a região do destino e a confirmação de personagem vivo. A leitura agora usa contratos menores com campos obrigatórios, separa observação e ação e verifica chão livre antes de retornar um movimento. A vida numérica é conferida com a localização da barra por pixels quando cheia. O painel mostra cada etapa e o relatório registra suas respostas e duração.

## Execução e cobertura

| Área | Implementação desta versão |
|---|---|
| Sessão | Contagem inicial, captura exclusiva, agente contínuo, limites de tempo/ações, observação, cancelamento e relatório |
| Coleta e PvE | Propostas visuais de recursos/criaturas, tier, zona, canalização, vida, alvo não jogador, habilidades visíveis/prontas e revalidação do destino |
| Estratégia | Região de trabalho e cidade base pela malha estática permitida; viagem, retorno, recuperação e depósito conforme leituras de vida/carga |
| Vida | Calibração automática da barra vermelha, duas leituras de pixels, monitor paralelo e atalho de cura configurado e identificado; sem evidência, combate é bloqueado |
| Inventário | Arraste condicionado a item/painel/slots identificados; registro antes da entrada e conferência do retorno; operação incerta impede repetição |
| Atlas | 1.333 regiões e 2.605 saídas do snapshot, busca, visualização interativa e rotas por zonas permitidas; conexões dinâmicas excluídas |
| Catálogo | 12.255 itens localizados, 9.980 registros com receitas, 5.479 criaturas e 9.080 habilidades de referência, tiers, materiais e atributos selecionados |
| Economia | Preços por servidor/cidade, data de cada cotação e planejamento de materiais com taxa/retorno informados |
| Pesca, fabricação, refino, Brumas, Estradas, facções, arena e guildas | Referência e planejamento. Minijogo de pesca, confirmações econômicas, travessias dinâmicas e PvP não têm executor habilitado |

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
