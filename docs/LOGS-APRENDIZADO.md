# Logs e aprendizado — 0.3.4

O limite antigo de 300 era do buffer, não da quantidade de mensagens que podiam ser
trocadas. Agora o histórico ativo mantém **10.000 mensagens** por padrão e aceita
configuração até 100.000. O cursor de NPC continua absoluto: aparar o histórico não
perde a referência de uma nova conversa. Uma resposta que saiu do buffer antes de ser
conferida continua causando parada segura, sem repetir uma transação incerta.

## Como usar

1. Atualize o repositório e execute `python -m pip install -e ".[dev]"`.
2. Abra `python -m autobot painel` e acesse o endereço local indicado pela CLI.
3. Na aba **Logs e aprendizado**, filtre categoria, nível, texto e sessão. Escolha
   200, 500 ou 1.000 eventos por página. **Mais antigos** suspende a atualização
   automática para permitir a leitura; **Buscar / mais recentes** volta ao início.
4. **Exportar página (JSON)** baixa a página filtrada, com um cursor para continuar a
   consulta. Não representa uma exportação ilimitada de todo o arquivo.
   **Exportar aprendizado** inclui estatísticas por ação e as últimas 30 janelas.

O modo real continua exigindo calibração e começa em observação. O perfil normal do
simulador mantém a duração e os orçamentos anteriores; alterar o tamanho dos logs não
habilita sessões ilimitadas ou reconexão.

## Persistência e retenção

- Histórico ativo de mensagens: 10.000 por padrão; limite configurável de 300 a 100.000.
- Logs de eventos: SQLite local por contexto, até 100.000 registros por padrão, incluindo
  sessões anteriores. Busca com paginação por ID evita duplicações quando chegam eventos
  novos. A limpeza pode ser feita em lotes de até 1.000; a consulta e o fechamento aplicam
  o limite exato. O banco reaproveita espaço liberado, sem prometer redução imediata do arquivo.
- Arquivo JSONL: rotação a cada aproximadamente 10 MB, com três backups. Um registro
  individual maior que o limite pode ultrapassá-lo. Reiniciar não apaga o histórico retido.
- Escritas no SQLite são agrupadas em até 100 eventos ou até a próxima emissão após
  1 segundo. Evento crítico, consulta e fechamento confirmam as escritas pendentes.
  Uma interrupção abrupta pode perder o último lote normal ainda não confirmado.
- Janelas de eficiência: até 2.000 por contexto, com 30 exibidas/exportadas pelo painel.

O banco dos eventos fica em `logs/events/`; as estatísticas em `logs/memory/`. O contexto
separa simulador/real e perfil, servidor, cliente e regras relevantes. Na 0.3.6 o conteúdo das rotas também integra a identidade: alterar uma rota inicia
um contexto novo. A mudança de formato gera um contexto novo ao atualizar da 0.3.5;
os bancos anteriores permanecem no disco, sem migração automática. Preferências de
retenção e os limites de reentrada não mudam essa identidade. Os JSONL
antigos não são importados automaticamente para o banco de eventos nem usados como treino.
`memory_enabled: false` mantém a aprendizagem somente nesta execução; os logs explícitos
da aplicação continuam sendo gravados, como o JSONL já era anteriormente.

A busca usa uma conexão de leitura própria em WAL, sem segurar o lock do emissor durante
a varredura. O aprendizado agrega por operação/atalho configurado, sem criar uma entrada
permanente por criatura/corpo. Valores sensíveis em campos nomeados, e-mails e padrões
textuais como `senha=...` são mascarados. Isso não é um detector universal de segredos:
não coloque credenciais em mensagens do jogo ou em nomes de itens/perfis.

## Retroalimentação automática

O robô não precisa receber de volta uma conversa com uma IA. O fluxo de resultados
alimenta estatísticas estruturadas locais, enquanto os logs tornam a decisão auditável.
Mensagens do jogo são dados de diálogo, não instruções para executar código ou alterar regras.

**Confirmação de ações:** registra resultados somente de comandos efetivamente enviados,
com verificador e percepção consistente. Mostra amostras, confirmações, falhas e tempo
médio até confirmação. Envios sem verificação ficam separados e não contam como sucesso.
Comandos apenas propostos, preteridos, bloqueados e do modo observação não são sucessos
de treino. A memória é salva periodicamente e no encerramento/reinício normal.

**Ataques:** `adaptive_attacks: true` por padrão. Com pelo menos cinco resultados por ação,
o histórico de confirmação e latência pode reordenar ataques configurados **do mesmo tipo**.
A preferência entre área/alvo permanece, e cada regra ainda passa pelas checagens de vida,
mana, cooldown, criatura permitida e jogadores. O ajuste fica entre -20 e +20.
Com apenas um ataque de cada tipo não há alternativa para reordenar. A confirmação de
efeito pelo verificador não prova DPS, dano causal exclusivo ou lucro do ataque.

**Consumo:** o planejador acompanha uma janela recente de cinco minutos. Se o consumo
medido subir acima da média histórica, a estimativa mais conservadora prevalece, com a
margem configurada. Isso antecipa o retorno; não reduz reservas para prolongar uma hunt.
O cálculo usa totais incrementais, evitando varrer todos os frames em cada decisão.

**Eficiência:** aproximadamente a cada 60 segundos durante a execução ativa registra uma janela com XP/h,
variação estimada de patrimônio, emergências e consumo, quando os campos são confiáveis.
Valores desconhecidos permanecem desconhecidos. Alertas sobre custo ou emergências são
sugestões; não trocam a hunt, não compram itens e não aumentam limites automaticamente.
O desempate adaptativo de alvos da versão anterior continua opcional e desligado por padrão.

Os dados medem resultados observados e podem ser incompletos. O sistema não aprende novas
rotas, hotkeys, magias, preços ou ações por ler texto livre. Não altera o código, a ordem
de cura, os limites de perigo, o orçamento ou a proteção de itens.

## Configuração

```yaml
autonomy:
  message_history_limit: 10000
  log_retention_events: 100000
  log_rotate_bytes: 10000000
  log_backups: 3
  adaptive_attacks: true
  min_encounters: 5
  feedback_interval_s: 60
  feedback_history_limit: 2000
  recent_consumption_window_s: 300
```

Esses campos aparecem no editor do perfil. Salvar exige o robô parado/pausado, como nas
demais configurações. A rotina automática de aprendizado não reescreve o perfil.

## API local

- `GET /api/logs?limit=500&cat=mensagem&level=info&text=...&before=ID&session=current`
- `GET /api/logs/export?...`: mesma página e filtros, formato `autobot.logs.v1`.
- `GET /api/learning`: estatísticas e últimas janelas do contexto.
- `GET /api/learning/export`: formato `autobot.feedback.v1`.

O máximo de uma página é 1.000. `next_before: null` indica que a consulta terminou.
A API antiga `/api/log` permanece compatível para os eventos recentes desta execução.

## Validação e limites

Testes cobrem mais de 10.000 mensagens com conversa de NPC, paginação com novas inserções,
persistência/reinício, isolamento, filtros literais, retenção/rotação, mascaramento,
resultados sem verificação, frames inconsistentes, tamanho mínimo de amostra,
priorização de ataque sem ultrapassar elegibilidade e consumo recente.

O ensaio prolongado usa o cenário fictício padrão e orçamento ampliado somente na cópia
de teste. Resultados: [tests/long-session-0.3.4.json](tests/long-session-0.3.4.json).
Nesta rodada passaram 235 testes locais e três sessões de 24 horas simuladas (sementes
1, 7 e 42), preservando loot, comércio, depósito, itens protegidos e logout, sem mortes
nesses cenários. O histórico ativo manteve respectivamente 4.054, 3.977 e 4.107 mensagens.
XP, lucro e abates do cenário padrão foram iguais aos da 0.3.3; isso é evidência de
ausência de regressão nesse cenário, não de ganho universal de desempenho.

O CI também verifica a interface em Chromium: pesquisa em 1.500 mensagens fictícias,
500 linhas por página, paginação, download JSON, escape de HTML e largura mobile.
O teste pode ser reproduzido com `python scripts/check_logs_ui.py --output-dir ui-artifacts`
após instalar o extra `.[ui]` e o navegador Playwright. Capturas são evidências do painel
em simulação, não de jogo real.

Não valida eficiência, cura, combate, loot ou treino no cliente real. Permanecem as lacunas
de percepção, inventário, banco e execução listadas em [STATUS.md](STATUS.md).
