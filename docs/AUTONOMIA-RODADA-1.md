# Autonomia: primeira rodada de integridade — 0.3.2

Esta rodada corrige falhas de percepção e confirmação que podem comprometer uma sessão.
Não implementa reconhecimento universal, navegação por áreas desconhecidas ou login.
As mudanças são verificadas por regressões com imagens e adaptadores falsos, sem cliente real.

## Leitura sem adivinhação

O leitor de números, as grades de inventário e os slots de equipamento agora comparam
o melhor candidato com o segundo melhor. Correspondências empatadas ou próximas demais
ficam desconhecidas; não há escolha por ordem alfabética ou ordem dos templates.
O campo `match_margin` configura a diferença mínima (padrão 0.02) em `NumericCfg`,
`ContainerGridCfg` e `EquipmentReadCfg`. Empates continuam rejeitados com margem zero.

O template de vazio também participa da comparação. Um ícone que parece tanto vazio
quanto item não é tratado como um slot livre. Templates duplicados precisam ser corrigidos
ou substituídos por uma região mais discriminante; baixar a margem não resolve um empate.

## Inventário carregado versus outros recipientes

As grades aceitam `kind: backpack | corpse | depot`. Sem `kind`, os nomes `corpse`,
`corpse:...`, `depot` e `depot:...` identificam esses recipientes; demais nomes são mochilas.
Janelas com nomes personalizados devem declarar `kind` explicitamente.

Somente mochilas contam para `inventory_complete`. Corpos e depósitos não provam que
o inventário carregado está vazio e não invalidam a contagem de mochilas por estarem
fechados ou ilegíveis. Uma mochila carregada desconhecida continua impedindo a contagem total.
A declaração de completude ainda depende de cobrir todo o inventário: esta rodada não
abre mochilas fechadas nem percorre automaticamente páginas ou recipientes aninhados.

No estado JSON externo v1, estes campos opcionais indicam leituras parciais:

```json
{
  "inventory_complete": false,
  "equipment_complete": false
}
```

Completude falsa deixa `supplies` ou `equipment` desconhecidos, mesmo que o produtor
tenha enviado alguns itens. Recipientes observados individualmente continuam disponíveis.
Omitir os campos mantém o contrato anterior: ao publicar esses mapas, o produtor declara
que eles representam totais completos. Não confunda a ausência de um item em uma visão
parcial com quantidade zero.

Referências duplicadas de recipientes/corpos/criaturas e duas criaturas associadas à
mesma linha da battle list invalidam o frame. IDs numéricos e textuais equivalentes
(por exemplo, 1 e "1") não representam duas criaturas diferentes.
Totais de itens precisam concordar com slots explicitamente enviados; `slots: []`
não pode acompanhar uma lista de itens não vazia. Totais sem detalhes de slots continuam
aceitos para leitura, mas não fornecem uma origem válida para arrastar.

## Troca de equipamento

Cada troca revalida equipamento observado, inventário, zona segura quando exigida e
trava de combate conhecida e inativa. O executor também confere as condições recebidas
no comando, a confiança e a idade do equipamento/recipientes antes do arraste.
Se o contexto mudar entre duas trocas, as seguintes são interrompidas. Entradas já
entregues ao cliente não podem ser desfeitas.

O cache do otimizador considera alterações de atributos/requisitos no catálogo e a
validade das leituras de skills, nível e cargas. Uma recomendação anterior deixa de
valer quando seus dados mudam ou perdem a confiança necessária.

## Verificação automatizada

O workflow `.github/workflows/tests.yml` executa a suíte e valida os perfis do simulador
e da referência oficial em Linux/Windows com Python 3.10 e 3.12. Não conecta a uma conta.
Instala somente o projeto com dependências de desenvolvimento, sem os backends gráficos
opcionais. Resultados disponíveis na aba Actions do repositório.

Continuam pendentes: capturas reais de referência, localização pelo minimapa,
associação visual de jogadores/criaturas/corpos, inventário aninhado, validação dos
cliques no cliente e o primeiro ciclo completo acompanhado.
