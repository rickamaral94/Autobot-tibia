# Base de conhecimento — 0.3.7

O bot agora inclui um catálogo offline de referência do Tibia oficial. Não é todo o
conhecimento do jogo: a cobertura é medida e os campos ausentes continuam desconhecidos.
O catálogo não confirma que um atributo continua válido no cliente ou num OT.

## Cobertura do snapshot importado em 01/12/2026

| Conjunto | Registros | Conteúdo |
|---|---:|---|
| Índice de itens da API | 6.526 | Nomes; muitos ainda sem atributos detalhados |
| Equipamentos | 1.658 | Slots, requisitos, vocações, ataque, defesa, resistências e outros atributos disponíveis |
| Criaturas | 1.784 | Vida/XP quando disponíveis, elementos, chefes e amostras de loot |
| Locais de caça | 444 | Cidade, criaturas, níveis sugeridos e avaliações da wiki |
| Poções e relacionados | 29 | Inclui frascos/itens de quest; IDs, peso, preço de NPC e restauração quando disponíveis |
| Imbuements | 69 | Efeitos, requisitos e materiais da fonte |
| Proficiency | 425 | Referências de armas e níveis de benefícios |
| Marcadores | 6.468 | Posições, ícones e nomes/descrições do mapa |
| Mapas | 16 andares | PNGs de referência, consulta por coordenada e recorte local |

O índice e os equipamentos têm diferenças de cobertura; sua união permite pesquisar
6.568 nomes. Um nome cadastrado não significa que todos os seus atributos sejam conhecidos.
Alguns atributos foram coletados pela fonte em datas anteriores à importação. Cada conjunto
preserva sua data original, URL e revisão quando disponíveis. A data da importação não é
uma garantia de que todos os valores foram atualizados naquele dia.

## Uso no painel

Abra **Conhecimento**. Escolha itens, equipamentos, poções, criaturas, locais de caça,
imbuements, proficiency ou marcadores. Busque pelo nome em inglês e abra o resultado.
A paginação retorna até 100 registros pela API, 20 por página na interface.

Em **Mapa de referência**, informe X, Y e andar. A consulta mostra a região e marcadores
próximos sem acessar a rede. O mapa não identifica a posição atual do personagem nem
converte áreas em rotas executáveis. Paredes, portas, quests, acessos, PZ e mudanças no
servidor ainda precisam de percepção/validação. A navegação mantém seus mapas/rotas
confirmados e não passa a caminhar por todo o mundo só porque os PNGs estão disponíveis.

Em **Equipamentos → Avaliar set atual**, o bot mantém a recomendação baseada no perfil
confirmado e mostra uma comparação adicional com o catálogo. Esta consulta usa somente
itens lidos no inventário/equipamento, aplica nível/vocação e respeita os atributos já
configurados no servidor. Não adiciona itens como `verified: true` ao servidor, não compra
itens e não habilita trocas. Itens com duração/cargas/status especiais, projéteis, quivers
e armas à distância ficam fora da projeção parcial atual. Tier, imbuements e proficiency
podem ser consultados, mas não são calculados integralmente nessa pontuação.

O catálogo é carregado uma vez por processo; não é serializado inteiro no perfil nem
consultado pela rede em cada tick. As 1.231 entradas projetáveis para o modelo atual
foram validadas. A presença de dados novos não libera combate contra criaturas que não
estavam habilitadas nas regras de alvo.

## Economia

A aba inclui uma base SQLite local (`economy.sqlite3`) com a última cotação de cada
item/local/tipo de operação. O contexto separa **modo + servidor + mundo**. No modo real,
preencha `client.server_name` com o mundo antes de registrar preços; mundo desconhecido
não acumula cotações reais. Trocar de contexto e reiniciar não transfere preços de outro
mundo para o atual.

- NPC: ofertas visíveis e confiáveis são registradas automaticamente. O mesmo frame não
  gera uma escrita a cada tick; a observação é limitada a uma checagem por segundo e uma
  atualização a cada 60 segundos se a oferta não mudar. Cotações inválidas ou falha
  no armazenamento são descartadas com aviso; não interrompem o laço de jogo.
- Market: é possível registrar um valor conferido manualmente. Não há busca global de
  ofertas nem execução de ordens.
- Compra significa o personagem pagando; venda significa o personagem recebendo.
- A API marca a cotação como antiga após uma hora por padrão; não a apresenta como atual.
  O banco mantém até 10.000 cotações no total, substituindo valores apenas por observações
  mais recentes. Não é um histórico ilimitado de ticks/preços.
- Os preços de referência de NPC das poções permanecem separados das cotações locais.
  Não foram preenchidos preços de market universais.

A consulta de criatura calcula uma estimativa parcial de loot por abate a partir da
quantidade média de cada drop e do valor de NPC da fonte, mostrando também o número de
abates da amostra. Não é lucro garantido: não inclui despesas, todo loot ou preços de
market. Quantidade média de drop não é sinônimo de probabilidade, especialmente para moedas.

Estas informações são consultivas. Os limites de orçamento, confirmação de transações,
foco, confiança e proteção de itens continuam sendo exigidos antes de agir.

## CLI e API

```bash
python -m autobot conhecimento --resumo
python -m autobot conhecimento --categoria creatures --busca Dragon --limite 1
python -m autobot conhecimento --categoria equipment --busca Sword
```

- `GET /api/knowledge/summary`: cobertura, proveniência e limites.
- `GET /api/knowledge?kind=creatures&text=Dragon&limit=20&offset=0`.
- `GET /api/knowledge/nearby?x=32369&y=32241&z=7&radius=100`.
- `GET /api/knowledge/map.png?x=32369&y=32241&z=7&size=256`.
- `GET /api/economy?item=Health%20Potion&max_age=3600`.
- `POST /api/economy/quotes`, com token: `{"quotes":[{"item":"Health Potion","venue":"market","side":"buy","price":50,"place":"Market"}]}`.

## Fontes, licença e atualização

Equipamentos/criaturas/caças/imbuements/proficiency: dados do TibiaWiki e seus contribuidores,
via [adamgalon/tibia-equipment-optimizer](https://github.com/adamgalon/tibia-equipment-optimizer),
commit `a29fd487263159ad300c6ea6c0ee892860935e94`.
Índice/poções: [TibiaData de ByteWizards](https://tibiadata.bytewizards.de/), derivado do TibiaWiki;
não é a API `api.tibiadata.com`. Dados derivados da wiki permanecem CC BY-SA 3.0.
Mapas: [TibiaMaps](https://github.com/tibiamaps/tibia-map-data), commit
`3cf5dff5791dee70fda70525b05cf928fe20bafd`, licença MIT.
Atribuições completas distribuídas em `autobot/knowledge/data/ATTRIBUTION.txt` e licença
MIT dos mapas. Não foi reutilizado código de importadores externos nem sprites de itens.

O `manifest.json` registra commits, URLs e SHA256. `scripts/update_knowledge.py` faz a
importação fora do laço do jogo, com limite de tamanho, timeout, tentativas limitadas e
cache local. Para uma nova captura da API, use uma pasta de cache nova. Para atualizar
os datasets do GitHub, revise primeiro os commits fixados no script. Valide a nova base
em uma pasta de saída separada, pare o aplicativo e só então substitua o snapshot.
Não há atualização de rede silenciosa durante uma sessão.

O `.exe` inclui catálogo, mapas e atribuições. Seu autoteste verifica a presença do catálogo,
a consulta de criaturas e o recorte de mapa com o runtime congelado. O teste Chromium
cobre consulta, mapa, registro de cotação e a interface de logs. Nenhuma dessas verificações
substitui um teste de percepção/ações com personagem conectado.

## Validação desta rodada

Passaram 274 testes, incluindo integridade dos arquivos, consulta limitada, preços antigos,
isolamento entre mundos e preservação do catálogo de execução. Uma sessão de 24 horas
simuladas (steady, semente 1) concluiu com os mesmos abates, gastos e depósito da 0.3.6.
Relatório: [long-session-0.3.7.json](tests/long-session-0.3.7.json). É uma regressão lógica
com dados fictícios, não validação de jogo conectado nem ganho demonstrado de XP/h.
