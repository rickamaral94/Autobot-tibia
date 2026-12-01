# Início com troca de janela — 0.3.10

O botão **Iniciar jogo (8s)** passa a solicitar uma preparação no laço do servidor.
O clique não entra diretamente em PREPARAR enquanto o navegador está em foco.

1. **Contagem:** oito segundos para Alt+Tab, sem comandos ao jogo.
2. **Foco:** aguarda o cliente configurado estar em primeiro plano.
3. **Leitura:** aguarda captura real, calibração automática e os grupos necessários
   para o modo escolhido. Não exige posição/inventário no modo manutenção.
4. **Estabilidade:** exige leituras consecutivas válidas e recentes.
5. **Execução:** desativa observação e inicia a rotina configurada automaticamente,
   sem um segundo clique. Abrir o aplicativo, por si só, continua sem enviar ações.

A contagem não depende do JavaScript visível. Cliques repetidos não renovam o prazo
nem criam trabalhos concorrentes. Pausar, Parar, Emergência, Reiniciar/fechar o painel
ou selecionar observação cancelam a preparação. Não existe callback de início que
possa executar depois do cancelamento. Falhas de watchdog e transações críticas
continuam bloqueando a retomada até a conferência necessária.

`safety.startup_delay_s` (padrão 8) e `startup_timeout_s` (padrão 120 após a contagem)
limitam a preparação. Uma tentativa inconclusiva mostra a causa concreta e não passa
a dizer que a sessão está jogando. O tempo de sessão começa somente após a preparação.

## Percentuais sem máximos

A tela passa a produzir observações tipadas `hp_percent` e `mana_percent`, com
confiança e horário. Elas podem validar os vitais quando os absolutos forem
ilegíveis. Não é atribuído um máximo fictício de 100: HP/mana absolutos permanecem
desconhecidos. Regras puramente percentuais podem usar essas leituras; regras com
custo/reserva de mana absoluta ou quantidade de itens aguardam os dados próprios.
Uma leitura absoluta inválida não pode ser escondida por um percentual válido.

A recuperação de uma pausa por percepção também passa a contar estabilidade apenas
nos grupos exigidos pelo modo. A opção de retomada automática continua respeitando
o perfil e nunca retoma pausas manuais ou falhas críticas.

## O que não existe no perfil de fábrica

O perfil padrão contém `session.mode: manutencao`, nenhuma regra de cura/ataque e
rotas vazias. Reconhecer barras não revela os atalhos pessoais nem produz uma rota
real. Sem ações, a preparação mostra **Perfil em manutenção sem ações configuradas**;
no ciclo completo, rotas vazias também são informadas. Nenhum trajeto, atalho,
inventário ou alvo é inventado para simular autonomia.

A correção resolve o início prematuro e permite iniciar automaticamente a rotina
que já esteja configurada. Não comprova caça autônoma em um personagem conectado.
