# Agente visual local — teste de navegação 0.3.11

O primeiro fluxo completo é **observar → decidir pela imagem → clicar → comparar
antes/depois**. O objetivo inicial é comprovar um deslocamento curto no computador
do usuário. A IA escolhe o destino; não é uma reprodução de coordenadas marcadas
manualmente. Há até três cliques por teste, somente com botão esquerdo, no terreno
ou minimapa. Combate, loot, comércio, chat, teclado e trajetos longos não estão
habilitados neste roteiro.

## Preparação e teste no Windows

Instale/abra o [Ollama](https://ollama.com/download/windows). Abra o Autobot em
**Cliente real**, use **Verificar IA local** e **Baixar modelo local**. O modelo
inicial é [`qwen3-vl:2b-instruct`](https://ollama.com/library/qwen3-vl:2b-instruct),
publicado com aproximadamente 1,9 GB. Hardware, memória livre e carga do modelo
influenciam a latência; escolher o modelo 2B não garante operação rápida.

Conecte seu personagem no Tibia. Clique em **Testar IA visual (8s)** e use Alt+Tab.
A sequência roda no servidor mesmo com o navegador em segundo plano. O painel
mostra espera por foco, análise da IA, clique e verificação. Na conclusão, use
**Baixar relatório visual** e envie o ZIP ao assistente para investigar o teste.

O teste pausa o controlador por perfil e usa um executor separado, associado à
mesma parada de emergência. As rotas/ações vazias do perfil padrão não são uma
condição de início desse teste. A cena continua precisando estar legível e o
modelo local precisa estar instalado.

## Execução delimitada

- Captura apenas a área cliente da janela configurada em foco, com coordenadas
  físicas do Windows, inclusive monitores à esquerda com coordenadas negativas.
- No preset oficial, aguarda título com nome de personagem; não coleta o menu de
  login. Janelas/tamanhos que mudem durante a captura invalidam a imagem.
- Envia imagens reduzidas e JSON Schema ao Ollama em `127.0.0.1:11434`. Não aceita
  endpoint remoto, proxy HTTP, redirecionamento nem aliases de modelo cloud.
- A resposta é dado validado por Pydantic: uma decisão de navegação ou espera.
  Não existe interpretação/execução de código, ferramentas, shell ou texto livre
  do modelo. Texto dentro da cena também é tratado como dado não confiável.
- Exige confiança declarada mínima de 0,85, cena de jogo, coordenadas válidas e
  foco/identidade/geometria da mesma janela antes do envio.
- Uma resposta com mais de 30 segundos é descartada. Mudança relevante da imagem
  antes do clique também descarta a decisão. Isso limita cliques obsoletos;
  não é garantia de que a interpretação visual esteja correta.
- Após o clique, espera uma nova captura e pede comparação ao modelo. Animação
  isolada não deve ser classificada como deslocamento. Duas verificações sem
  confirmação, outra alteração de interface, seis decisões ou três cliques
  encerram o roteiro; uma primeira identificação de movimento também o encerra.

Pausar, Parar, Reiniciar, modo observação, F12, Emergência e fechar o painel
cancelam o teste. Uma inferência HTTP em curso pode demorar a retornar, mas sua
resposta não poderá produzir cliques depois do cancelamento. Cliques já enviados
ao sistema não são desfeitos. Não há dois testes/model pulls concorrentes.

## Relatório e limites da validação

O ZIP inclui `report.json`, instruções e até três imagens que o modelo recebeu
sobre a cena do jogo. Registra modelo, objetivo, janela, latência, decisões,
cliques enviados, verificações e motivo de término. Campos textuais sensíveis
são mascarados. Não envia automaticamente arquivos, imagens ou credenciais ao
assistente. As imagens podem conter o chat e o nome do personagem visíveis no
jogo; o usuário decide compartilhar o ZIP.

`movement_reported` significa que o modelo relatou movimento, não uma medição
independente. Para testar de verdade, é preciso rodar no Windows com o personagem
conectado e revisar as imagens. Testes com desktop/modelo simulados verificam o
protocolo e os limites de entrada; não medem a competência da IA no Tibia.

Referências de integração: [API Generate](https://docs.ollama.com/api/generate),
[saída estruturada](https://ollama.com/blog/structured-outputs),
[modelo](https://ollama.com/library/qwen3-vl:2b-instruct).
