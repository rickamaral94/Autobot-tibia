# Leitura e ações em um cliente calibrado

Os campos avançados ficam no YAML da calibração. Não existe bloqueio por nome do cliente ou
por `automation_allowed`. O modo real continua iniciando em observação e exige foco no jogo.
Os pontos e imagens precisam corresponder à resolução e ao layout atuais.

## Números e inventário

`scalar_fields` associa campos (`hp`, `hp_max`, `mana`, `mana_max`, `capacity`, `money`, `bank`,
`level`, `experience`, `stamina_min`) a regiões e templates dos algarismos do cliente.
`position_fields` pode conter três leitores para x, y e z, se o cliente exibir coordenadas.
Se não as exibir, uma fonte de estado é necessária.

Cada leitor numérico tem `region`, `colors`, `digits`, `threshold`, `decimal` e `max_value`.
Os PNGs em `digits` são recortes reais de cada algarismo e, se necessário, do separador decimal.
A leitura segmenta os caracteres pela cor calibrada e rejeita glifos não reconhecidos,
quantidades fracionárias e valores fora dos limites. Não lê texto livre nem separadores de milhar.
Use regiões estreitas para evitar misturar legendas e números.

`container_grids` descreve grades visíveis: região, linhas, colunas, região relativa do ícone,
template do slot vazio, templates dos itens, lista de itens empilháveis e leitor de contagem
relativo à célula. A âncora deve identificar o recipiente. Um slot não reconhecido invalida
a leitura daquela grade; ele não é tratado como vazio. Uma pilha sem contagem reconhecida
fica desconhecida. `blank_count_is_one` só deve ser ligado se o cliente usar comprovadamente
ausência de texto para representar uma unidade.

`inventory_complete` começa em `false`. Só marque `true` se as grades cobrirem todo o inventário
carregado: uma mochila parcialmente visível não permite afirmar que um item está ausente.
Os recipientes visíveis ainda podem ser lidos individualmente sem essa declaração.

Grupos de mochila podem usar nomes como `backpack`; as grades `corpse` e `depot` também podem
atender recipientes com esses tipos informados pelo JSON. A identificação concreta do corpo
continua necessária: uma grade genérica não fornece a identidade do corpo no mapa.

## NPCs e comércio

`npc_reads` reconhece janelas por âncora e lê preços por item a partir da imagem. Cada oferta
exige sua âncora de item e leitores independentes de compra e/ou venda. Preços vêm da tela,
não dos valores esperados no perfil. `message_templates` associa trechos conhecidos de resposta
do NPC a templates; o mesmo texto contínuo não é emitido novamente a cada frame. Para mensagens
arbitrárias, use o adaptador JSON.

`trade_buy` e `trade_sell` configuram:

- `anchor`: janela correta;
- `tab`: aba de compra/venda, se houver;
- `quantity` e `quantity_readback`: ponto de edição e leitor do valor efetivamente exibido;
- `confirm`: botão final;
- `items`: ponto de seleção, template de item selecionado e leitor do preço por item.

O executor confere a oferta observada, orçamento, seleção, preço e quantidade. Uma divergência
cancela a confirmação. A lógica do comércio verifica depois a mudança exata de saldo e estoque.
Listas devem estar na posição calibrada; o executor não improvisa rolagem nem busca itens fora
da lista visível. `trade_close` é o ponto do botão de fechar essa janela.

## Movimentação de itens

O estado precisa informar os slots, por exemplo:

```json
{
  "ref": "backpack", "kind": "backpack", "capacity_slots": 8,
  "items": [["nome_do_item", 12]],
  "slots": [{"index": 0, "item": "nome_do_item", "count": 12}]
}
```

Índices começam em zero e precisam ser únicos; a soma dos slots deve corresponder aos itens.
O destino precisa ter um slot vazio confirmado. A movimentação atual não faz fusão automática
de pilhas nem navegação por recipientes fechados. Transferências maiores que uma pilha são
divididas em movimentos confirmados separadamente.

Cada grade configura `quantity_dialog` como `never`, `partial` ou `always`. Se o cliente abrir
um diálogo para escolher quantidade, configure `quantity_dialog` na raiz da calibração, com
âncora, campo, confirmação e leitor do valor digitado. O mouse e os modificadores são liberados
ao cancelar. A confirmação posterior exige redução na origem e aumento no destino (ou aumento
do saldo para moedas explicitamente configuradas no perfil).

`input.logout_key` e `input.stop_attack_key` completam essas ações quando o cliente tiver
atalhos correspondentes. Não há login automático ou manipulação de senhas.

## Primeiro teste

1. Use capturas reais para criar os templates e conferir números, itens, preços e slots.
2. Abra o painel em observação e confira as ações propostas.
3. Teste cada hotkey e comando de interface acompanhado, verificando o efeito no cliente.
4. Só depois teste o ciclo integrado descrito em [AUTONOMIA.md](AUTONOMIA.md).

Os testes do repositório usam imagens sintéticas: não substituem essa calibração.
