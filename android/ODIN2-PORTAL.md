# Primeiro teste no Odin 2 Portal

Odin 2 Portal Pro é o aparelho de referência do projeto Android. O foco é Albion Américas, sem root. Esta versão observa o jogo e oferece uma inspeção limitada do inventário, com no máximo um toque no menu. Não coleta, caça, navega nem vende automaticamente no Albion.

## Perfil de compatibilidade

| Item | Configuração inicial |
|---|---|
| Sistema emulado para compatibilidade | Android 13 / API 33 |
| Tela inicial do teste | 1920×1080, paisagem |
| Entrada do aplicativo | Toque por serviço de acessibilidade autorizado |
| Botões e analógicos físicos | Sem mapeamento automático pelo Autobot |
| Conta/servidor | Albion Américas; login feito pelo usuário |
| Assinatura | A mesma chave fixa do APK Android 0.2.3 |

O relatório registra fabricante, modelo, API e dimensões capturadas. Use esses valores reais para validar o aparelho; a CI não simula CPU/GPU nem o firmware da AYN. Não é necessário gerar outro APK apenas para mudar o aparelho de referência.

## Instalação e diagnóstico

1. Copie o APK Android 0.2.3 assinado já entregue para o Odin e tente instalar. Se aparecer um bloqueio do Play Protect, registre a mensagem; não assumir que trocar de aparelho resolve esse bloqueio.
2. Abra o Autobot e toque em **Habilitar acessibilidade**. Habilite apenas o serviço do Autobot para este teste. Caso o Android mostre explicitamente **Configuração restrita**, consulte as informações do app: **Configurações → Apps → Autobot Albion → menu de três pontos → Permitir configurações restritas**, e retorne à Acessibilidade. Esse ajuste é uma autorização por aplicativo depois da instalação; não remove um bloqueio de instalação do Play Protect. [Orientação oficial do Android](https://support.google.com/android/answer/12623953?hl=pt-BR).
3. Em paisagem, toque em **Testar captura e toque** e autorize o compartilhamento da tela. Aguarde **TOQUE CONFIRMADO**, sem tocar no alvo manualmente. O OCR pode levar alguns segundos na primeira execução.
4. Use **PARAR** pela notificação ou pelo botão flutuante. Volte ao painel e confira os contadores. Um teste completo deve ter um gesto e um resultado confirmado.

## Inspeção automática limitada

1. Em paisagem, com a mochila fechada, escolha **Observar Albion e planejar** e compartilhe a **tela inteira**. Aguarde alguns quadros e toque em **PARAR**.
2. Volte ao Autobot e escolha **Calibrar botão do inventário**. Na captura, marque o centro do botão que você usa para abrir a mochila e toque em **Salvar botão marcado**.
3. Escolha **Inspecionar inventário automaticamente** e autorize a captura. Aguarde a tentativa, pare e exporte o ZIP. O relatório inclui o primeiro quadro após o toque, além da imagem mais recente.
4. Repita a calibração se alterar o HUD ou a resolução. Ela fica salva no aparelho entre sessões.

A leitura dos percentuais continua separada. O maior orienta a prioridade conservadora de planejamento. Com carga alta e origem reconhecida, o painel mostra a próxima saída pelo atlas. No caso Yew Wood, a rota indicada é Yew Wood → Lymhurst. Em áreas sem retorno coberto pelo atlas, o app apenas registra o motivo. O teste físico da 0.2.3 ainda está pendente.


## Observação manual

1. Abra o Albion e conecte o personagem. Deixe a interface na disposição que pretende usar no Odin.
2. Volte ao Autobot, toque em **Observar Albion e planejar** e autorize a captura. O jogo pode ser aberto automaticamente. O Autobot não faz login nem envia gestos ao jogo.
3. Mostre o personagem e abra o inventário manualmente. Mantenha essa tela por pelo menos 15 segundos, para que a imagem mais recente seja registrada. O relatório mantém apenas a última captura; para documentar outra tela, exporte primeiro e faça uma sessão separada.
4. Pare a sessão, retorne ao painel e toque em **Exportar relatório**. Envie o ZIP para conferir HUD, carga, inventário, equipamentos e geometria reais.

## Critérios antes de habilitar o executor móvel

- Captura real do cliente disponível e legível.
- Vida, carga, inventário, equipamento e estado de montaria reconhecidos com evidência.
- Uma tarefa de jogo implementada e seu resultado confirmado em um novo quadro.
- Falhas, mudanças de janela e parada bloqueando novas ações.

Esses critérios ainda não foram demonstrados no Odin. `GAME_EXECUTOR_VALIDATED` continua false. Não habilitar essa constante para simular prontidão.
