# Calibração automática — 0.3.9

O preset Tibia oficial tenta reconhecer a interface assim que recebe uma imagem
real com o jogo em primeiro plano. O robô pode continuar pausado e em observação:
não é necessário iniciar uma caça nem marcar regiões para calibrar.

## O que é reconhecido

- Par de barras horizontais retangulares, lado a lado ou empilhadas.
- Regiões em pixels da captura atual, cores amostradas e percentual de preenchimento.
- Pequena moldura da interface, usada como âncora para as leituras seguintes.
- Texto `atual/máximo`, quando o OCR numérico consegue distingui-lo sem ambiguidade.

A busca não depende de 1920×1080 nem reaproveita coordenadas de 1536×793. Ao mudar
resolução ou refazer automaticamente o layout, são eliminados templates de morte,
login, pontos de clique e outros campos posicionais antigos. Isso inclui um
`death_dialog` que tenha sido marcado incorretamente sobre o chat. Não se tenta
adivinhar onde esses elementos mudaram de posição. Os atalhos são preservados.

A detecção usa cores, continuidade e alinhamento do par. Os números sobrepostos
não definem o fim da barra. O comprimento inclui a parte vazia escura, com testes
para preenchimento parcial. Mais de um par plausível causa recusa explícita.

## Ao abrir o EXE

1. Abra o modo Cliente real e o painel.
2. Deixe o Tibia em primeiro plano. O título precisa corresponder ao campo
   `safety.client_window_title` do perfil.
3. A leitura tenta calibrar a cada dois segundos enquanto houver pendências.
   Barras e moldura reconhecidas passam a ser utilizadas em memória.
4. Os máximos de HP/mana inferidos exigem duas leituras iguais. Valores já
   configurados no perfil são preservados. OCR inconclusivo mantém o valor
   desconhecido e informa a pendência; não supõe os atributos do personagem.

O preset antigo, sem a opção `auto_detect`, recebe essa opção na abertura do modo
real. Um `auto_detect: false` explícito mantém a calibração manual.

## No painel

**Capturar em 5 segundos** continua permitindo Alt+Tab. Quando a captura chega,
o painel reconhece automaticamente o layout e mostra o rascunho. **Carregar imagem**
faz o mesmo, identificando o resultado como **referência**. O botão **Reconhecer
interface automaticamente** permite repetir a análise. **Salvar calibração** grava
o rascunho e a moldura para reutilização; reinicie a leitura para aplicar o arquivo.

Uma nova imagem com outra resolução invalida os campos posicionais do rascunho.
O reconhecimento não modifica o perfil, o modo de observação ou as regras de ações.
Templates gerados têm nome derivado do conteúdo e não sobrescrevem a âncora ativa.

## Limites e validação

Captura preta continua sendo um bloqueio. Uma imagem importada nunca vira fonte
de estado em tempo real. O reconhecimento não contorna bloqueios de captura.

Esta rodada calibra a leitura básica: não configura automaticamente cura, combate,
rotas, inventário ou comércio. Arcos ao redor do personagem, barras totalmente
vazias na primeira calibração, interfaces diferentes ou textos não reconhecidos
podem continuar pendentes. Uma barra já calibrada consegue ler 0% normalmente.

Os testes exercitam resoluções diferentes, barras parciais, pares ambíguos, imagem
preta, foco, origem importada, API com token e OCR restrito. Não houve validação
com personagem conectado nem prova de sessão longa no cliente real nesta rodada.
