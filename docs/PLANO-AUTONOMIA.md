# Plano de autonomia — escopo e aceitação

Plano aprovado pelo usuário: iniciar, avaliar personagem, escolher objetivo, preparar equipamento próprio, executar, conferir resultado e reavaliar. Servidor Américas. Venda imediata de matérias-primas aos melhores compradores disponíveis na cidade; preservar equipamento, ferramentas, montaria e sets. Não comprar itens nem criar ordens.

## Situação do núcleo 1.2.0

| Ponto | Implementação disponível | Evidência ainda necessária no jogo |
|---|---|---|
| Inicialização | Carga/vida/região; seleção de objetivo antes de montaria; inventário parcial permite retorno com carga alta | Inícios repetidos com o personagem atual |
| Percepção | Captura exclusiva, OCR, candidatos geométricos de controles, tooltip dinâmico; modelo para leitura/interpretação restante | Variações reais de layout, escala, menus e estados |
| Montaria | Estado desejado, uma transição pendente, hover/OCR e recuperação limitada | Confirmar as duas transições no Albion |
| Inventário/set | Páginas, topo/fim, sobreposição e página de origem; itens próprios e reconfirmação de arraste | Mochila real completa, requisitos e troca de set |
| Navegação | Rotas estáticas azuis/amarelas, indícios do minimapa, região corroborada e monitor de movimento do cenário | Ida e volta sem correção manual; obstáculos e saídas reais |
| Mercado | Identidade, cotação dupla, registro prepared/sent_pending, contagem/prata e bloqueio de duplicação | Venda real, ofertas parciais, falta de compradores e retorno |
| Coleta | Alvo separado de jogador/montaria, nome/tier, ferramenta, canalização e ganho entre auditorias | Dez nós elegíveis com recursos obtidos |
| Caça | Criatura comum não jogadora, vida, set próprio, habilidades, recuo e loot | Sequência real de combates e retorno |
| Diagnóstico | Objetivo, tarefa, etapa, motivo, último resultado; eventos e capturas limitadas | Relatório de cada marco com antes/depois |
| Ciclo completo | Orquestração dos executores e reavaliação | Três ciclos completos, depois sessões de 30 e 60 minutos |

Implementado não significa validado em jogo. O modelo visual continua sendo uma dependência para navegação, alvos e painéis; não existe nesta versão um detector geral treinado para todos os objetos do jogo. A instrumentação e a coleta de exemplos reais permitem identificar o próximo bloqueio sem chamar cliques enviados de tarefa concluída.

## Ordem de aceitação

1. Início na situação conhecida: carga alta em Yew Wood. Selecionar retorno/venda antes de montar.
2. Montar e desmontar com confirmação, sem alternância repetida.
3. Deslocar e reconhecer quando ficou preso. Parar/F12 impedem novas entradas.
4. Inspecionar toda a mochila e confirmar equipamento correto sem comprar peças.
5. Completar três percursos de ida e volta por conexões permitidas, confirmando regiões.
6. Vender matérias-primas com variação de estoque e prata comprovadas, preservando itens protegidos.
7. Coletar dez nós e confirmar ganho; repetir atividade sem insistir em nó vazio.
8. Caçar criaturas comuns, usar habilidades observadas, recolher loot e retornar pelos limites configurados.
9. Completar três ciclos de trabalho/retorno/venda/retomada sem intervenção.
10. Medir sessões de 30 e 60 minutos: resultados, esperas legítimas, falhas recuperadas e intervenções.

As fases não recebem o estado validado em jogo por causa de testes sintéticos ou por ausência de exceções. É necessária uma execução no Windows com Albion e evidência do resultado. O ambiente de desenvolvimento não possui o cliente conectado do usuário, portanto esses marcos permanecem abertos.

## Recuperação e limites

- Desconhecido não vira zero, item vazio, personagem montado ou tarefa concluída.
- Uma falha de leitura pode renovar captura e repetir observação com limite; não autoriza clique econômico nem toggle às cegas.
- Uma operação enviada e incerta não é repetida, mesmo após reinício.
- Inventário com sobreposição ou contagem incerta permanece incompleto.
- Equipamento ausente ou incompatível exige uma decisão explícita; o núcleo não compra um set.
- A rota escolhe conexões permitidas; não garante ausência de ameaças dinâmicas.
- Vida crítica, foco/posição alterados, cancelamento e limites continuam protegidos.
- Relatórios e capturas reais são privados e não pertencem ao repositório público.

Pesca, refino, fabricação e demais modos exigem executores e aceitação próprios após o núcleo. Catálogo, conhecimento ou uma opção no painel não bastam para classificá-los como autônomos.
