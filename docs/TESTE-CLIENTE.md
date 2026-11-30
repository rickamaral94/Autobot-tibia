# Teste supervisionado em um cliente

O modo real não exige `automation_allowed: true` nem reconhece uma lista fixa de clientes.
A integração usa captura de tela e eventos comuns de teclado/mouse. Cada layout, sistema
operacional e conjunto de hotkeys precisa ser configurado; isso não é compatibilidade universal.
As regras do servidor continuam existindo independentemente dessa configuração local.

## Preparação

1. Instale as dependências com `python -m pip install -r requirements.txt`.
2. Ajuste `profiles/characters/tibia_oficial.yaml` (base padrão; `exemplo_real.yaml` continua como modelo genérico): vocação, nível, `hp_max`, `mana_max`, regras
   de cura e as hotkeys usadas no cliente. Mantenha `session.mode: manutencao` para o primeiro
   teste. O nome do arquivo é um modelo; não seleciona nem limita um cliente específico.
3. Em `safety.client_window_title`, informe uma expressão regular que corresponda somente
   à janela do jogo (ou ao aplicativo no macOS). Um valor vazio impede entradas por falta de
   identificação do alvo. Não use uma expressão que combine com qualquer janela.
4. Capture a tela com `python -m autobot capturar --saida tela.png`. Abra
   `python -m autobot painel`, carregue essa imagem na aba Calibração e configure barras,
   âncora e resolução. Salve em `calibration/calibracao.yaml`.
5. Confira que o teste da imagem reconhece vida, mana e interface. No Linux, o caminho de
   captura/foco atual exige sessão gráfica X11 e `xdotool`. No Windows/macOS, verifique as
   permissões do sistema para captura e entrada.

## Abrir o cliente real

```bash
python -m autobot painel --modo real --calibracao calibration/calibracao.yaml
```

O painel inicia em observação. Clique em Iniciar, confira as leituras e as decisões e então
desative a observação para testar as hotkeys com o personagem acompanhado. A janela do jogo
precisa estar em foco para receber comandos. A tecla global F12 cancela a entrada e encerra a
sessão; o botão de emergência também funciona, mesmo quando o jogo está sem foco.

Sem `--perfil`, o modo real usa a referência oficial. Para um OT personalizado, informe
`--perfil caminho/do/personagem.yaml`. Veja os controles e o processo de adaptação em
[CLIENTE-OFICIAL.md](CLIENTE-OFICIAL.md).

O modo manutenção permite testar cura por magia sem posição absoluta nem inventário. Regras
que consomem itens, como poções, exigem quantidade conhecida; a leitura só das barras não fornece
essa informação. Não invente estoque para liberar uma regra.

## Adicionar estado do cliente

Se houver um produtor JSON de estado, acrescente `--estado caminho/estado.json`. Consulte o
[contrato e exemplos](PERCEPCAO.md). O repositório contém o leitor, mas não um produtor universal
para clientes de terceiros. O arquivo precisa ser atualizado pelo adaptador com dados reais.

Navegação requer posição e minimapa calibrado (ou mapa conhecido para caminhar por passos);
combate requer posição das criaturas e `battle_row` para cada alvo; cura por poção requer
estoque conhecido. Desde a 0.2.0, movimentação, compra/venda e fechamento têm implementação
no backend real, condicionada à calibração e à confirmação dos dados na tela.
Veja [CLIENTE-CALIBRADO.md](CLIENTE-CALIBRADO.md) e [AUTONOMIA.md](AUTONOMIA.md).
