# Autobot

**Windows sem Python/CMD:** a versão 0.3.16 inclui um executável portátil `Autobot.exe`,
com captura pelo Insert do Tibia, correção de escala do Windows, limpeza do print anterior,
inicializador gráfico, perfis editáveis e logs preservados em `%LOCALAPPDATA%\AutobotTibia`.
No painel, Albion Online tem seleção própria para captura e teste curto de navegação,
com botão de movimento configurável; as rotinas de caça do Tibia não foram portadas.
O workflow Windows compila e testa o pacote antes de publicar a pré-release.
Instruções: [WINDOWS.txt](docs/WINDOWS.txt).

Robô modular que controla um personagem no ciclo **preparar → ir à caça → caçar → coletar →
vender → depositar → reabastecer → recuperar/treinar → descansar/encerrar**, com percepção,
decisão e execução separadas, simulador para testes sem conta, e painel local em português.

**Versão 0.3.0:** otimizador do set completo entre os itens possuídos e fila automática de
treino de axe, sword, club, distance, shielding, fist, fishing e magic. O painel ganhou
as seções **Equipamentos** e **Treino de skills**. Inclui modo defensivo, ficar parado sem
perseguir o alvo, metas de tempo/nível, ferramentas, reservas e restauração da configuração.
Configuração e limites: [EQUIPAMENTOS-TREINO.md](docs/EQUIPAMENTOS-TREINO.md).

**Versão 0.3.1:** o modo real usa o **Tibia oficial como base padrão**, com perfil próprio
e controles de referência (Esc, Ctrl+L e Ctrl+clique para usar objetos). O painel aplica
esses controles preservando a calibração de tela. OTs podem adaptar essa base, sem garantia
de compatibilidade automática. Veja [CLIENTE-OFICIAL.md](docs/CLIENTE-OFICIAL.md).

**Versão 0.3.2:** rejeita leituras ambíguas de itens/números, distingue inventário carregado de
corpos/depósitos e revalida as condições de cada troca de equipamento. Inclui testes automáticos
em Linux/Windows. Veja [AUTONOMIA-RODADA-1.md](docs/AUTONOMIA-RODADA-1.md).

**Versão 0.3.3:** corrige diálogos após o histórico encher, retirada sob ataque, fuga com
vida crítica, coleta durante caminhada e limites de sessão. Detecta quedas observadas de
XP/nível e exige retomada manual após confirmação. Inclui ensaio reproduzível de sessões
prolongadas; não garante ausência de morte ou perda de XP no jogo real.
Veja [a nova avaliação de autonomia](docs/AUTONOMIA-RODADA-2.md).

**Versão 0.3.4:** até 10 mil mensagens no histórico ativo (configurável até 100 mil),
logs persistentes pesquisáveis e a aba **Logs e aprendizado**, com filtros, paginação,
exportação e janelas de eficiência. A retroalimentação usa resultados observados para
ordenar ataques elegíveis do mesmo tipo e antecipar o retorno se o consumo aumentar.
Não altera cura, orçamento ou limites de risco. Veja [LOGS-APRENDIZADO.md](docs/LOGS-APRENDIZADO.md).

**Versão 0.3.6:** limita ciclos de fuga e reentrada, impede repetir transações interrompidas,
preserva o relógio da sessão e bloqueia retomada após watchdog/falha do laço. O painel
mostra a saúde da sessão e continua respondendo quando a captura trava.
Avaliação e resultados: [SESSOES-LONGAS-RODADA-3.md](docs/SESSOES-LONGAS-RODADA-3.md).

**Versão 0.3.7:** catálogo offline com equipamentos, criaturas, caças, poções, imbuements,
proficiency e mapas dos 16 andares; busca no painel/CLI, comparação consultiva de set e
cotações locais por servidor/mundo. Cobertura medida, origem, licenças e limites:
[CONHECIMENTO.md](docs/CONHECIMENTO.md).

**Versão 0.3.8:** captura de calibração após cinco segundos, executada no servidor,
com cancelamento e identificação do título capturado. Leituras desconhecidas não são
apresentadas como personagem offline. O painel explica as pendências de configuração.
Veja [CALIBRACAO-038.md](docs/CALIBRACAO-038.md).

**Versão 0.3.9:** reconhecimento automático de barras retangulares de vida/mana,
cores, resolução e moldura no preset oficial ao abrir o cliente real com foco confirmado.
Capturas e imagens importadas também recebem um rascunho automático. OCR restrito a
atual/máximo permanece conservador; máximos inconclusivos continuam desconhecidos.
Veja [CALIBRACAO-039.md](docs/CALIBRACAO-039.md).

**Versão 0.3.10:** Iniciar no modo real dá oito segundos para Alt+Tab, aguarda foco,
calibração e leituras estáveis, e só então habilita a execução. Não há pausa imediata
por falta de percepção durante a preparação. Regras percentuais usam as barras mesmo
quando os máximos não puderam ser lidos. Ações, rotas e outros dados ausentes aparecem
como pendências específicas. Veja [INICIO-0310.md](docs/INICIO-0310.md).

**Versão 0.3.12 — controlador Autobot ligado à visão local:** o botão Iniciar do
cliente real pode iniciar a sessão visual, com a contagem configurada para trocar
de janela. Cura, combate, loot, rotas, suprimentos, comércio, depósito, equipamentos,
treino, planejamento e memória usam os módulos originais. O teste curto de
navegação continua disponível separadamente.

A integração não torna o perfil de fábrica uma caça configurada. A tela comum não
expõe coordenadas mundiais e mochilas fechadas; dados ausentes ficam desconhecidos.
O painel mostra as funções pendentes e o motivo. Comércio, arrastes e equipamentos
mantêm o executor original com âncoras e conferência de preço/quantidade; exigem sua
calibração. Inferências atrasadas não ganham timestamps novos. Veja
[integração e limites](docs/VISUAL-SESSION.md).

**Versão 0.3.11 — teste de IA visual local:** modo separado para observar a janela
do Tibia, solicitar uma decisão por imagem ao Ollama, clicar e comparar antes/depois.
O primeiro roteiro é um teste de navegação com até três cliques, sem depender das
rotas vazias do perfil de fábrica. Inclui download do modelo local pelo painel e
relatório ZIP com decisões e imagens. Requer Ollama no Windows; não comprova caça
completa nem desempenho adequado do modelo no computador do usuário.
Veja [IA-VISUAL-0311.md](docs/IA-VISUAL-0311.md).

Mantém o planejador de suprimentos/risco, memória SQLite por cliente/personagem,
A* em mapa conhecido, diagnósticos, leitura calibrada e gravação/replay offline.
Detalhes e limites: [AUTONOMIA.md](docs/AUTONOMIA.md) e [CLIENTE-CALIBRADO.md](docs/CLIENTE-CALIBRADO.md).

> **Estado atual:** ciclo automático funcional e testado **no simulador**. Em 30/11/2026,
> o cliente oficial Linux foi instalado e aberto; captura de tela, reconhecimento do menu inicial
> e modo observação foram verificados **fora do jogo, sem login**. Cura, combate, loot, comércio,
> equipamentos e treino **ainda não foram validados com personagem conectado**.
> [Resultado do teste real preliminar](docs/TESTE-OFICIAL-LINUX.md). Não use de forma autônoma antes
> de cumprir o roteiro de validação em [docs/STATUS.md](docs/STATUS.md). O projeto não promete funcionamento indetectável nem ausência de
> banimento. Use apenas em servidores cujas regras permitam automação.

## Limites de projeto

- Sem evasão de anticheat, ocultação de processo, injeção, leitura de memória ou bypass de
  captura. A entrada real usa eventos comuns de teclado e mouse do sistema.
- O robô não faz login e não manipula credenciais: não pede senha, e os campos sensíveis são
  mascarados nos registros.
- O modo real aceita perfis de qualquer cliente, sem lista de clientes/servidores autorizados.
  `automation_allowed` é apenas um campo legado informativo e não bloqueia a execução.
  Ele começa em **modo observação** e exige calibração e foco na janela configurada.
  Isso não garante compatibilidade universal: layout, hotkeys e fontes de estado precisam ser
  configurados para cada cliente. Veja [o guia de teste](docs/TESTE-CLIENTE.md).
- Preços, cooldowns, magias, pesos e diálogos vêm dos perfis. Um campo sem valor confirmado fica
  `null`, e o módulo que depende dele se recusa a agir.

## Instalação

Requer Python 3.10 ou mais recente.

```bash
git clone https://github.com/rickamaral94/Autobot-tibia.git
cd Autobot-tibia
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

`mss` (captura) e `pynput` (teclado, mouse e tecla global) só são usados no modo real. No Linux,
a verificação de foco usa `xdotool` (`sudo apt install xdotool`).

## Uso rápido

```bash
python -m autobot ambiente                 # SO, Python, dependências disponíveis
python -m autobot validar                  # valida perfil, servidor e rotas (perfil do simulador)
python -m autobot simular --minutos 30     # sessão simulada sem interface + resumo e métricas
python -m autobot painel                   # painel em http://127.0.0.1:8765 (simulador)
python -m pytest                           # testes de lógica, painel e regressões
python -m autobot replay --arquivo caminho/frames.jsonl  # investigação sem entrada física
```

Opções do painel: `--velocidade 4` (acelera o simulador), `--perfil caminho.yaml`,
`--modo real --calibracao arquivo.yaml [--estado estado.json]`.

### Painel

| Aba | Conteúdo |
|---|---|
| Painel | Iniciar, pausar, retomar, parar e reiniciar; botão **EMERGÊNCIA**; modo observação; estado atual e motivo; última decisão com os comandos enviados; barras de vida e mana com confiança; confiança por grupo de leitura e motivos; suprimentos, capacidade e dinheiro; métricas e sugestões; alertas; histórico de estados; mapa do simulador |
| Perfil e regras | Editor por formulário (cura, ataques, alvos, suprimentos, loot e demais seções) e editor YAML, com validação e backup automático. Edita também o perfil do servidor |
| Equipamentos | Compara o set atual com a melhor combinação do catálogo conhecido; objetivos de dano, sobrevivência, equilíbrio e eficiência de mana; slots fixos, pesos e trocas automáticas |
| Treino de skills | Fila por skill e método, modo defensivo, ficar parado, arma/escudo de treino, magia/ferramenta, alvos, local e limites; acompanha progresso observado |
| Rotas | Editor de waypoints (andar, mudar de andar, usar, esperar, falar, NPC, rótulo), reordenação e gravador de rota |
| Calibração | Captura ou carrega uma imagem, permite arrastar regiões, amostrar cores e recortar templates, testa a leitura e salva |
| Registro | Histórico de observações, decisões, comandos e resultados, com filtro |

O painel também mostra horizonte dos suprimentos, retorno com margem, diagnóstico de falhas,
aprendizado de encontros e as ações que têm configuração de interface disponível.

A tecla global de emergência (padrão `F12`, configurável em `safety.emergency_hotkey`) é
registrada no modo real via `pynput`. Ela cancela a sequência de entrada, libera teclas
pressionadas e encerra a sessão. Entradas já entregues ao sistema operacional não são desfeitas.

## Estrutura

```
autobot/
  core/        tipos (Obs com confiança/horário), comandos, árbitro, controlador (FSM), procedimentos, log
  config/      modelos pydantic dos perfis + carregamento/validação cruzada
  perception/  validador de consistência, calibração, leitura de tela, fonte JSON, composição
  modules/     cura, combate, navegação/gravador, loot, comércio/depósito/market, treino/descanso/métricas
  io/          teclado/mouse, foco da janela, tecla global de emergência
  sim/         mundo simulado, cenário fictício, adaptadores falsos, harness de teste
  ui/          servidor HTTP local + página única do painel
  runtime.py   laço em thread + watchdog
profiles/      perfis de servidor, personagem e rotas (simulador + modelos para servidor real)
tests/         testes unitários e de fluxos críticos
docs/          arquitetura, percepção/calibração, status de validação
```

Detalhes: [docs/ARQUITETURA.md](docs/ARQUITETURA.md) · [docs/PERCEPCAO.md](docs/PERCEPCAO.md) ·
[docs/PERFIS.md](docs/PERFIS.md) · [docs/STATUS.md](docs/STATUS.md)

## Escolha da stack

- **Python**: ecossistema maduro para visão computacional (numpy/Pillow), captura (`mss`) e
  entrada (`pynput`) em Windows, Linux e macOS. Também permite testes rápidos e determinísticos.
- **pydantic + YAML**: perfis legíveis e editáveis, com validação forte, mensagens de erro claras
  e regras cruzadas (zonas proibidas, itens protegidos, histerese).
- **Painel web local (biblioteca padrão + JS puro)**: dispensa dependências de GUI (o Tk nem
  sempre vem instalado), roda igual em qualquer SO e é testável com navegador headless. Escuta
  só em `127.0.0.1`, e toda alteração exige um token de sessão.
- **numpy puro para leitura de imagem**: correlação normalizada e máscaras de cor bastam para
  barras, ícones e templates, sem exigir OpenCV.
