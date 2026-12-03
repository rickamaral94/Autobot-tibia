# Autobot Albion — Android 0.1.0

Base nativa sem root para validar captura, OCR local e o caminho de gestos. O aplicativo pede autorização do Android para cada sessão de captura e usa um serviço de acessibilidade habilitado pelo usuário. O catálogo e as regras de prioridade vêm do projeto existente; o pacote não contém imagens nem código do cliente do jogo.

## Cobertura real desta versão

| Recurso | Estado |
|---|---|
| Captura por MediaProjection | Implementada; exige consentimento e serviço em primeiro plano |
| Rotação e redimensionamento | Atualizam a superfície e invalidam decisões anteriores |
| OCR | Modelo latino embarcado, processamento local |
| Plano por vida/carga/equipamento | Regras portadas; desconhecido não vira zero |
| Gestos | Teste nativo na tela do próprio aplicativo, com confirmação visual posterior |
| Coleta, caça, navegação e venda no Albion móvel | Ainda não habilitadas nem validadas |
| Relatório | ZIP local com eventos, observação e última imagem substituída |

Não confundir o teste sintético com jogo autônomo. `TouchGate.GAME_EXECUTOR_VALIDATED` permanece false; o aplicativo não envia toques ao Albion nesta primeira base. O próximo marco é obter capturas reais do cliente Android para implementar e validar controles, inventário e alvos específicos. Layout e ações do Windows não certificam a interface móvel.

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
