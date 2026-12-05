# Autobot Albion — Android 0.2.3

Base nativa sem root para validar captura, OCR local e o caminho de gestos. O aplicativo pede autorização do Android para cada sessão de captura e usa um serviço de acessibilidade habilitado pelo usuário. O catálogo e as regras de prioridade vêm do projeto existente; o pacote não contém imagens nem código do cliente do jogo.

## Cobertura real desta versão

| Recurso | Estado |
|---|---|
| Captura por MediaProjection | Implementada; exige consentimento e serviço em primeiro plano |
| Rotação e redimensionamento | Atualizam a superfície e invalidam decisões anteriores |
| OCR | Modelo latino embarcado, processamento local |
| Vida no HUD do Albion | Fração no canto superior esquerdo, com bandas vermelha/azul e rejeição de candidatos ambíguos |
| Inventário e carga | Painel ancorado por título/rodapé, dois percentuais preservados e planejamento conservador |
| Itens, sets e montaria | Identificação móvel ainda pendente; não equipar nem desmontar automaticamente |
| Plano de prioridade | Regras disponíveis, alimentadas apenas por evidência reconhecida |
| Gestos | Diagnóstico local e abertura limitada do inventário, conforme modo solicitado |
| Coleta, caça, navegação e venda no Albion móvel | Ainda não habilitadas nem validadas |
| Relatório | ZIP local com eventos, observação e última imagem substituída |

Não confundir o teste sintético com jogo autônomo. `TouchGate.GAME_EXECUTOR_VALIDATED` permanece false; o modo de observação não envia toques ao Albion; a inspeção limitada é descrita abaixo. O próximo marco é obter capturas reais do cliente Android para implementar e validar controles, inventário e alvos específicos. Layout e ações do Windows não certificam a interface móvel.

## Inspeção limitada 0.2.3

**Observar Albion e planejar** continua sem entradas no jogo. **Inspecionar inventário automaticamente** é uma tarefa separada e explícita: tenta abrir o menu com no máximo um toque, confirma o painel e lê sua carga. Se já estiver aberto, lê sem clicar. A tarefa não move, desmonta, equipa, coleta, combate, descarta nem vende.

Na 0.2.1, um ícone circular de outro menu pôde passar pelo detector genérico. A calibração exige marcar o controle correto em uma captura local com a mochila fechada. O app só usa o ponto salvo se a aparência corresponder em dois quadros, na mesma resolução e com o Albion em tela cheia. A inspeção falha sem toque ao mudar o layout. O relatório inclui as coordenadas enviadas ao Android e o primeiro quadro reconhecido após o gesto.

O fluxo espera até 60 segundos por um controle elegível, até 8 segundos após o toque por evidência do painel e até 15 segundos após reconhecer o painel para ler a carga. O relatório registra cada marco independentemente. O reconhecimento tardio da tela permanece disponível para observação, mas não confirma retroativamente uma tentativa expirada.

O leitor de inventário exige título e botões de classificar/empilhar no painel direito. Lê separadamente percentual atual e percentual secundário entre parênteses; usa o maior como referência conservadora de planejamento. Não usa percentuais do chat nem presume a identidade da montaria a partir desses números. Leitura de itens e sets continua pendente: `inventory_scan_complete` é false.

Cada imagem exportada agora vem do mesmo quadro da observação JSON (`evidence_paired`, `frame_index`, `captured_ms`). Apenas `latest.jpg` é mantida e substituída. Isso corrige a divergência entre a imagem mais antiga e o último OCR dos relatórios anteriores. O primeiro motivo de parada é preservado.

`GAME_EXECUTOR_VALIDATED` continua false para ações gerais do mundo. A única autorização adicional é a abertura do inventário no modo solicitado, com limite de um gesto por sessão. Os testes sintéticos não certificam o botão do cliente real; o teste físico da 0.2.3 no Odin ainda é necessário. Capturas, nomes e conversas do usuário não pertencem ao repositório ou à CI pública.

## Aparelho de referência

AYN Odin 2 Portal Pro, sem root, com foco no Albion Américas e controles por toque. O perfil de compatibilidade inicial testa Android 13 (API 33), 1920×1080 em paisagem. A geometria efetiva vem da captura e do relatório; não há coordenadas fixas presumidas para o jogo. O Android 15 (API 35) permanece como cobertura adicional.

A CI emula versões e dimensões, não o Snapdragon/Adreno nem o hardware real do Odin. Instalação, permissões, captura do Albion e seus controles ainda precisam ser verificados no portátil. O procedimento está em [ODIN2-PORTAL.md](ODIN2-PORTAL.md).

## Uso

1. Instalar o APK assinado e abrir Autobot Albion.
2. Habilitar o serviço do Autobot em Acessibilidade. O serviço lê o aplicativo em primeiro plano e permite os gestos do teste; não coleta texto de formulários.
3. Usar **Testar captura e toque** e autorizar a captura da tela inteira. A tela do próprio app precisa mostrar **TOQUE CONFIRMADO** sem ser tocada manualmente.
4. Usar **Observar Albion e planejar** com o cliente instalado e o personagem conectado. O botão pode abrir o jogo; não faz login. Essa etapa coleta evidência e propõe objetivo, ainda sem executar o jogo.
5. Parar pela notificação, botão flutuante ou painel. **Exportar relatório** abre o compartilhamento de um ZIP local.

Nenhuma imagem ou texto é enviado automaticamente. A permissão de internet é removida do manifesto mesclado. Captura preta/protegida não é contornada. Mudança de aplicativo, geometria, cancelamento ou quadro antigo bloqueiam gestos. O teste localiza o alvo com OCR e exige que a região ainda corresponda em um quadro posterior; o limite de 1,5 segundo para o gesto continua ativo. O botão Parar impede novas entradas; um gesto em curso tem duração limitada.

## Construção e assinatura

Java 17, Gradle 8.13, AGP 8.13.2, compile/target SDK 36 e build-tools 35.0.0. O catálogo é gerado por `scripts/android/export_knowledge.py`, com os hashes do snapshot conferidos. Python 3 é necessário para essa etapa.

```
gradle -p android :app:testDebugUnitTest :app:lintDebug :app:assembleRelease
```

A CI gera `app-release-unsigned.apk` e executa um teste de captura/OCR/gesto em emulador. Esse APK intermediário não deve ser distribuído como pacote final. A assinatura final usa a chave privada mantida pelo proprietário, com backup separado; chaves e senhas não pertencem ao GitHub nem ao artefato público de CI. O identificador `com.amaral.autobotalbion` deve permanecer estável para atualizações.

## Trajeto de retorno

Com carga a partir de 85%, o app consulta as rotas estáticas azuis e amarelas para uma cidade real do atlas embutido. A região precisa ser lida no HUD superior direito. Se a mochila cobrir esse HUD, a origem anterior vale até 12 segundos. Se a carga deixar de aparecer, a última leitura pode orientar o plano por até 60 segundos. Ambos os valores expiram ao trocar a geometria da captura e suas idades aparecem separadas do OCR atual no ZIP. O trajeto fica visível no painel depois de parar. As rotas descrevem o atlas incluído no APK. O usuário faz as travessias manualmente.
