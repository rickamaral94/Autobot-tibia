# Tibia oficial como referência — 0.3.1

O cliente oficial é a base de interface do projeto e o perfil padrão do painel em modo real.
Isso padroniza controles, nomes de slots e modos, sem presumir que todos os OTs usem a
mesma versão, gráficos, atalhos, janela ou regras. A cobertura de OTs ainda não foi medida.

## Arquivos e início

- `profiles/characters/tibia_oficial.yaml`: personagem inicial em modo manutenção,
  com equipamento/treino desativados até configurar o personagem.
- `profiles/servers/tibia_oficial_base.yaml`: identifica a referência oficial com
  `client.interface_preset: tibia_official`; oferece comércio por janela, sem inventar
  ofertas, preços, cooldowns ou atributos dos itens.
- `profiles/clients/tibia_oficial.yaml`: modelo de calibração com os controles abaixo.
  Resolução `[0, 0]` significa que **ainda falta calibrar**; não são coordenadas funcionais.

Abra `python -m autobot painel`. A aba Calibração começa pela base oficial quando não
há arquivo existente. Capture ou carregue uma imagem e ajuste as regiões, cores e
templates da sua janela. O botão **Aplicar controles oficiais** atualiza apenas os
controles de usar, parar e sair do rascunho, preservando as regiões/templates e outros
atalhos. Confira e salve. Nenhum controle existente é sobrescrito só por abrir o painel.

Depois, inicie o modo real usando a calibração salva:

```bash
python -m autobot painel --modo real --calibracao calibration/calibracao.yaml
```

Sem `--perfil`, esse comando seleciona `tibia_oficial.yaml`. O modo simulador continua
com `sim_cavaleiro.yaml`. Um `--perfil caminho.yaml` explícito sempre prevalece.
O arquivo de calibração continua obrigatório, e o modo real inicia em observação.

## Controles da base

| Ação | Referência aplicada | Ajuste necessário |
|---|---|---|
| Andar | Setas do teclado / clique esquerdo no minimapa | Calibrar minimapa e posição para navegação |
| Usar objeto no chão ou abrir recipiente (`USE_AT`) | Ctrl + clique esquerdo | Calibrar tela de jogo e posição do tile |
| Parar ataque | Esc | Conferir se o jogador alterou o atalho |
| Logout | Ctrl+L | Espera confirmação e ausência de trava de combate |
| Selecionar alvo | Clique na linha da battle list | Calibrar linhas e distinguir jogadores |
| Equipar/mover itens | Arraste com botão esquerdo | Calibrar slots, mochila, âncoras e confirmação |
| Usar ferramenta com alvo | Hotkey configurada + clique esquerdo no alvo | Atribuir a hotkey no cliente; não há F-key universal |
| Defesa / movimento | `defensive`, `balanced`, `offensive`; `stand`, `chase` | Calibrar botões ou definir hotkeys e leitura do estado ativo |

Os novos campos `input.use_at_button` e `input.use_at_modifier` permitem adaptar OTs
com controles clássicos ou personalizados. A base oficial usa `left` + `ctrl`;
calibrações antigas sem esses campos mantêm o comportamento anterior, botão direito
sem modificador. Ctrl é liberado mesmo se houver cancelamento ou perda de foco.
Esses campos se aplicam a `USE_AT`; ferramentas continuam usando `USE_TOOL` com hotkey.

Os dez slots lógicos atuais são `helmet`, `amulet`, `backpack`, `armor`, `weapon`,
`shield`, `legs`, `ring`, `boots` e `ammo`. Eles representam os papéis usados pelo
otimizador, não uma promessa de suporte integral a cada regra da interface moderna.
Quiver, recipientes de munição, slots especiais, presets de ação e janelas extras
precisam de mapeamento específico. Não trate o conteúdo de um quiver como um item
equipado simples, nem presuma que todo item cabe na mão secundária.

## Reutilizar em um OT

Copie os perfis de personagem/servidor da base e ajuste a referência `server` no
personagem e os caminhos de rotas se mudar as pastas. Mantenha `interface_preset:
tibia_official` quando estiver reaproveitando essa referência. Identifique `client.client`
com o cliente real (por exemplo, OTClient), versão, servidor e sistema operacional.
A marcação do preset é descritiva: não transforma um cliente em outro nem substitui a
calibração. Ajuste também o título exato da janela: a regex inicial aceita apenas
`Tibia`, sem combinar genericamente com o navegador ou outras janelas.

Use uma calibração por layout, escala e versão. Reaproveite-a somente depois de testar
as leituras nas capturas do destino. Defina atributos/requisitos dos itens, custos de
magia, preços e locais com dados daquele servidor. O treino e o otimizador são os de
[EQUIPAMENTOS-TREINO.md](EQUIPAMENTOS-TREINO.md).

Não foram adicionados captura de sprites do jogo, leitor universal de itens,
exportador JSON para o cliente oficial ou bypass de captura. Posição absoluta,
inventário e outras observações continuam precisando de leitura calibrada ou de uma
fonte de estado já disponível e validada. O [teste preliminar no cliente oficial Linux](TESTE-OFICIAL-LINUX.md)
verificou apenas abertura, menus, captura e observação fora do jogo, sem login; as funções
com personagem conectado continuam pendentes.

## Referências oficiais

Controles e atalhos foram conferidos no manual oficial em 30/11/2026:
[Controls](https://www.tibia.com/gameguides/?subtopic=manual&section=controls) e
[Interface](https://www.tibia.com/gameguides/?subtopic=manual&section=interface).
O manual descreve Ctrl+clique para usar, Esc para cancelar ações e Ctrl+L para logout;
também permite personalizar atalhos. O projeto mantém essa possibilidade de ajuste.
