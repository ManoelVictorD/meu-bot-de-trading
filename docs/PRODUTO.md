# Produto — Advanced Crypto Predictor: LSTM-Based Trading Bot



## Persona
Quem sente a dor que este projeto resolve, no contexto de uso real
descrito no README. Sem persona inventada além do uso documentado.

## Métrica de sucesso
A tarefa principal conclui sem erro e sem vazamento: suíte verde,
console limpo, demonstração abrindo e fluxo principal executável de
ponta a ponta por um usuário novo seguindo o "Como usar".

## Critérios de aceite
- Fluxo principal funciona como documentado, com estados de erro claros.
- Nenhum dado sai do dispositivo/serviço sem necessidade declarada
  (ver PRIVACY.md quando aplicável).
- Acessível por teclado, com foco visível e movimento reduzido.
- Regressão coberta por teste automatizado no CI.

## ESP-01 Produto: práticas vigentes (passada de 26/12/2026)

Registro de produto sem número inventado: hipótese aparece como hipótese, sem amostra, usuário ou métrica afirmada. Medição é local quando existir, sem telemetria de terceiros.

### Feature toggles com ciclo de vida

Fonte: Hodgson e Fowler, Feature Toggles. Todo toggle admitido tem tipo, dono, prazo ou condição de remoção e teste nos dois estados; experimento só liga com hipótese e métrica de guarda registradas antes.

| Toggle | Tipo | Dono | Remoção | Teste nos dois estados |
|---|---|---|---|---|
| DRY_RUN simula sem enviar ordem | permissão | mantenedor | sem remoção, é trava de segurança revisada a cada mudança de execução | ligado simula e desligado só com decisão registrada, teste nos dois estados |
| BINANCE_TESTNET aponta para ambiente de teste | permissão | mantenedor | sem remoção, separa ensaio de dinheiro real | testnet e produção nunca misturados, teste nos dois estados |
| METRICS_ENABLED liga métricas locais | ops | mantenedor | remover se a métrica local deixar de ser lida por decisão registrada | ligado expõe local e desligado não expõe, teste nos dois estados |

### Árvore de oportunidade e solução (OST)

North Star (definição registrada, sem telemetria afirmada): ciclos do bot concluídos com decisão registrada e risco respeitado, stop loss e take profit acompanhados até o encerramento, sem ordem fora do dimensionamento. Definição registrada sem telemetria coletada hoje; medição local, sem inventar dado.

Oportunidades a partir da dor real:
- previsão sem gestão de risco transforma erro de modelo em perda aberta
- ordem abaixo do mínimo da exchange é rejeitada sem explicação clara
- capital pequeno fica perto do mínimo do par e a compra nunca sai
- modelo velho continua operando sem ninguém notar a degradação

Soluções comparadas:

| Solução | Decisão | Motivo |
|---|---|---|
| LSTM com filtro de tendência EMA 20 e risco por operação | adotada | previsão só vira ordem dentro do risco configurado |
| comprar a cada previsão de alta, sem filtro | descartada | tendência contrária e risco aberto ao mesmo tempo |
| aumentar a ordem até o mínimo da exchange | descartada | ordem abaixo do mínimo é recusada com log, nunca ajustada para cima |
| prometer retorno a partir da previsão | descartada | previsão não é garantia e o aviso é parte do produto |

Hipótese e teste de suposição com limiar antes de construir: decisão registrada por ciclo com motivo faz o dono confiar ou desligar com base em evidência local. Teste: ciclo em DRY_RUN com candles de exemplo; limiar hipotético de explicar compra, venda ou espera e o risco da posição. Sem amostra coletada e sem retorno afirmado.

### Kano (hipótese, sem amostra)

Classificação hipotética nas classes obrigatória, desempenho, atrativa, indiferente e reversa, sem questionário aplicado e sem coeficiente inventado. Regra de decisão: obrigatória incompleta reprova lançamento; indiferente e reversa só permanecem ou são recusadas com a justificativa registrada.

| Funcionalidade | Classe Kano | Justificativa |
|---|---|---|
| stop loss e take profit acompanhando toda posição | obrigatória | risco aberto sem saída é o dano central |
| dimensionamento pela distância até o stop, com risco configurado | obrigatória | perda máxima por operação é o risco declarado |
| filtro de tendência EMA 20 antes de comprar | desempenho | quanto melhor o filtro, menos compra contra a tendência |
| registro do modelo com campeão nomeado no MLflow local | desempenho | saber qual modelo operou muda a confiança |
| DRY_RUN e testnet para ensaiar sem dinheiro real | atrativa | permite errar barato antes de operar |
| notificação do ciclo para o dono acompanhar | atrativa | tira a necessidade de vigiar o terminal |
| tema visual de painel de acompanhamento | indiferente | não muda decisão; justificativa registrada |
| exportar histórico em planilha | indiferente | log local resolve; mantida só se custo baixo |
| operar alavancado ou em margem por padrão | reversa | multiplica o dano do erro de previsão; recusada |
| afirmar lucro esperado a partir do backtest | reversa | passado não garante futuro; recusada |

### CD3: custo de atraso dividido pela duração

Custo de atraso por semana em ordem de grandeza declarada como estimativa de produto, unidade relativa de 1 a 10, sem dado financeiro medido. Duração até resultado utilizável em semanas. Fila ordenada da maior para a menor razão; dependência obrigatória e item de data fixa não são substituídos pela razão.

| Item candidato | Custo de atraso por semana (estimativa) | Duração até utilizável (semanas) | CD3 |
|---|---:|---:|---:|
| relatório de ciclo em DRY_RUN com motivo de cada decisão | 9 | 1 | 9,00 |
| alerta local quando o capital fica abaixo do mínimo viável do par | 8 | 2 | 4,00 |
| comparação do campeão com o desafiante antes de trocar o modelo | 6 | 2 | 3,00 |
| guia de ensaio em testnet até o primeiro ciclo limpo | 6 | 3 | 2,00 |
| resumo de risco da posição aberta em linguagem simples | 4 | 2 | 2,00 |

### Pré-mortem

Premissa: daqui a um ano o produto fracassou de forma espetacular e pública. Causas plausíveis específicas, cada uma convertida em mitigação, sinal de alerta precoce ou decisão registrada, com dono:

- Causa: modelo degrada e o bot segue operando igual. Resposta: mitigação: registro com campeão nomeado e avaliação antes de publicar versão; dono: mantenedor.
- Causa: chave da exchange vaza e opera por terceiro. Resposta: mitigação: segredo fora do código e ensaio em testnet como caminho padrão de aprendizado; dono: mantenedor.
- Causa: ordem mínima da exchange muda e toda compra passa a ser recusada. Resposta: sinal precoce: recusa registrada com motivo; decisão: mínimo conferido antes do envio; dono: mantenedor.
- Causa: dono lê previsão como promessa e aumenta o risco. Resposta: mitigação: aviso de que previsão não garante retorno junto da decisão; dono: mantenedor.
- Causa: ciclo falha em silêncio e a posição fica sem acompanhamento. Resposta: sinal precoce: log por ciclo e notificação; decisão: falha visível nunca é sucesso; dono: mantenedor.

### Mapeamento de suposições

Cada crença classificada em desejabilidade, viabilidade ou factibilidade e posicionada por importância e evidência observável. O quadrante importante e sem evidência é testado primeiro; opinião sem observação conta como ausência de evidência.

| Suposição | Tipo | Importância | Evidência | Teste do quadrante importante sem evidência | Decisão registrada |
|---|---|---|---|---|---|
| dono quer entender a decisão de cada ciclo antes de confiar | desejabilidade | alta | baixa | ciclo em DRY_RUN e observação das perguntas feitas | perseverar se o motivo fechar a dúvida; pivotar o relatório se não fechar |
| LSTM com janela declarada prevê melhor que a regra simples sozinha | viabilidade | alta | baixa | comparação registrada entre modelo e regra no mesmo período de teste | encerrar a complexidade se não houver ganho provado |
| treinar e registrar o campeão cabe no fluxo local gratuito | factibilidade | média | média | treinar do zero seguindo o guia e registrar a versão | simplificar o guia onde travar |
| ensaio em testnet reduz o medo de ligar em produção | desejabilidade | alta | baixa | primeiro ciclo guiado em testnet | reforçar o ensaio se ele não gerar confiança no teste |
| dimensionamento por risco respeita o mínimo do par no capital padrão | viabilidade | alta | média | conta aberta com capital e cotação declarados como premissa | alertar antes quando o capital ficar inviável |
| notificação basta para acompanhar sem vigiar o terminal | factibilidade | média | baixa | ciclo fictício com notificação lida depois | ajustar o conteúdo se a notificação não explicar |

### Mapa de impacto

Objetivo mensurável no centro, atores que podem ajudar ou bloquear, impacto como mudança de comportamento observável, entregável ligado a impacto nomeado e suposição testável, sem entrega órfã. Fonte: Gojko Adzic, Impact Mapping. Replanejamento registrado quando o impacto for atingido ou a entrega não mover o comportamento.

Objetivo: ciclos do bot concluídos com decisão registrada e risco respeitado, stop loss e take profit acompanhados até o encerramento, sem ordem fora do dimensionamento.

| Ator | Impacto (comportamento observável) | Entregável | Suposição testável |
|---|---|---|---|
| dono do bot | ensaia em DRY_RUN e testnet antes de operar com dinheiro real | guia de ensaio com decisão registrada | o ciclo de ensaio explica compra, venda ou espera |
| modelo campeão registrado | só opera depois de avaliação registrada | registro local com alias campeão | versão sem avaliação não vira campeã |
| mantenedor | recusa ordem abaixo do mínimo com motivo no log | validação antes do envio | ordem inviável nunca é ajustada para cima |
| dono do capital | vê o risco máximo da posição antes da ordem | resumo de risco em linguagem simples | a perda máxima declarada iguala o risco configurado |

## ESP-01 Produto: teste de porta falsa e sensibilidade de preço de Van Westendorp (passada de 29/12/2026)

Registro de produto sem número inventado: hipótese aparece como hipótese, sem exposição feita, sem amostra coletada e sem demanda, clique ou preço afirmado como fato. As duas práticas desta passada completam as nove do catálogo ESP-01 neste repo.

### Teste de porta falsa

Candidata ainda sem demanda provada: relatório de avaliação fora da amostra, em janelas sucessivas, comparando a LSTM com a regra simples da EMA 20 e com não operar, sem promessa de lucro e com o custo de cada operação na conta. Ponto de entrada real no README e no cartão do modelo, onde quem instala avalia a arquitetura da LSTM e o registro do campeão antes de treinar e rodar, sugerindo disponibilidade sem cobrar por algo inexistente. Fonte: Testing Business Ideas, seção 2.5 Fake Door.

- Hipótese declarada antes da exposição: quem avalia o bot quer ver se a rede neural ganha da regra simples fora dos dados de treino, antes de desativar o modo simulado e a testnet.
- Limiar de decisão definido antes da exposição: construir só se, na janela registrada, os pedidos de aviso superarem os cliques sem pedido e nenhum pedido vier pedindo garantia de retorno; expostos, cliques e pedidos anotados antes de decidir.
- Clique leva a aviso honesto de que ainda não existe, com pedido de aviso opcional, sem cobrança e sem coleta além do pedido.
- Registro do resultado: hipótese, limiar, expostos, cliques e pedidos anotados nesta seção ao fim da janela; sem exposição feita até 29/12/2026, nenhum número é afirmado e a decisão fica pendente da janela.
- Retirada do artefato: a porta sai do ar ao fim da janela do teste, construída ou não a candidata, sem manter promessa no lugar onde a necessidade aparece.

### Sensibilidade de preço de Van Westendorp

Decisão de preço ainda sem faixa provada. Conceito precificado declarado antes da coleta: suporte e atualização do bot BTC/USDT com treino assistido, registro de versões do modelo, relatório de risco com stop loss e take profit e sem garantia de retorno. Unidade de cobrança declarada: reais por mês, por instância do bot. Perfil e tamanho da amostra: operador pessoa física que roda o bot em modo simulado ou testnet e avalia passar a dinheiro real com a própria chave; amostra alvo declarada como estimativa de coleta: 20 respondentes desse perfil, sem amostra coletada até 29/12/2026. Fonte: CRAN, pacote pricesensitivitymeter, Van Westendorp Price Sensitivity Meter Analysis.

Quatro perguntas abertas, nesta ordem, sem valor sugerido na pergunta:
1. Barato demais a ponto de duvidar da qualidade: abaixo de que valor mensal por instância você duvidaria que treino, registro do campeão e gestão de risco são mantidos de verdade?
2. Barato: a partir de que valor o suporte pareceria barato diante de rodar uma LSTM sem saber se ela ganha da regra simples fora da amostra?
3. Caro: a partir de que valor ele começaria a parecer caro, mas ainda cogitável enquanto o bot operar com dimensionamento por risco?
4. Caro demais para considerar: acima de que valor você nem cogitaria pagar e manteria o bot por conta própria, treinando e conferindo sozinho?

- Respostas fora da ordem crescente entre as quatro perguntas são contadas como inválidas, registradas com a contagem e excluídas das curvas por critério declarado antes da coleta, sem correção silenciosa do valor respondido.
- Leitura: curvas acumuladas das quatro respostas sobre a mesma escala de preço; faixa aceitável entre o ponto de barateza marginal e o ponto de encarecimento marginal; ponto de indiferença e ponto ótimo lidos só como referência de percepção, nunca como demanda provada.
- Decisão final cruzada com custo de manter o conceito, margem necessária e teste real de compra antes de qualquer preço virar oferta; percepção de preço sozinha não autoriza cobrar.
- Registro do resultado: conceito, unidade, perfil, tamanho da amostra, respostas inválidas, curvas, os quatro pontos e a decisão tomada anotados nesta seção quando a coleta rodar; sem coleta feita até 29/12/2026, nenhuma faixa é afirmada.

## ESP-01 Produto: análise conjunta, MoSCoW, RICE, OKR e mapeamento de histórias (passada de 02/01/2027)

### Análise conjunta de escolha

Desenho de análise conjunta (conjoint analysis) deste produto, com atributos e níveis para a escolha do operador pessoa física do bot BTC/USDT: modo de operação acompanhado (só simulado, simulado e testnet, simulado, testnet e dinheiro real com a própria chave), relatório entregue (registro de ordens simuladas, relatório de risco com stop loss e take profit, risco e registro de versões do modelo com treino assistido), trava de segurança (DRY_RUN ligado por padrão, DRY_RUN e testnet separados por decisão registrada), preço por instância e por mês (três faixas em reais, sem garantia de retorno em nenhuma). Cada tarefa apresenta três pacotes de suporte e a opção de rodar o bot sem acompanhamento, que é o padrão de quem só quer o sinal. A escolha separa o valor do relatório de risco do valor do treino assistido, e em que faixa o operador prefere o risco sozinho. Desenho declarado sem coleta, com a fronteira de nunca prometer retorno escrita antes de qualquer pergunta. Fonte do método: Green e Srinivasan, Conjoint Analysis in Consumer Research. Nenhum número de preferência é afirmado antes da coleta: atributo, nível e tarefa ficam declarados para a utilidade parcial nascer da escolha, e não de opinião sobre item solto.

### Priorização MoSCoW por prazo fixo

Prazo fixo que manda nesta priorização: ciclo de treino e avaliação do modelo LSTM em modo simulado e testnet, antes de qualquer decisão de dinheiro real com a própria chave. Fonte do método: Clegg e Barker, MoSCoW prioritisation do método DSDM. Com data que não anda, a pergunta deixa de ser o que é bom e passa a ser o que precisa existir quando o prazo chegar.

Must have, sem o que o prazo chega e o produto falha: DRY_RUN simulando sem enviar ordem, BINANCE_TESTNET separando ensaio de dinheiro real e métricas locais desligáveis, com teste nos dois estados de cada trava.
Should have, importante e esperado, mas o prazo não quebra sem ele: relatório de risco com stop loss e take profit por operação simulada e registro de versões do modelo treinado.
Could have, entra se sobrar fôlego depois do Must e do Should provados: treino assistido com comparação entre versões do modelo no mesmo período simulado.
Won't have neste ciclo, fora por decisão registrada e não por esquecimento: ordem com dinheiro real pela mão do suporte, promessa de retorno e chave do operador guardada fora da máquina dele, porque acompanhar o bot não é operar por ninguém.

### Pontuação RICE

Pontuação RICE das iniciativas reais deste produto, na fórmula Reach vezes Impact vezes Confidence dividido por Effort. Reach é alcance estimado por trimestre, Impact segue a escala de 0,25 a 3, Confidence é percentual de confiança na estimativa e Effort é semanas-pessoa. Todos os números são estimativa de planejamento declarada para ordenar o trabalho, nunca métrica de usuário coletada, porque nenhuma telemetria de uso existe hoje neste produto. Fonte do método: Intercom, RICE scoring model.

| Iniciativa | Reach | Impact | Confidence | Effort | RICE | Leitura |
|---|---|---|---|---|---|---|
| trava de perda máxima do dia no modo simulado e no testnet | 450 | 3 | 90% | 1 | 1215 | limite de perda do dia é a trava que falta quando o mercado vira |
| relatório de risco por operação simulada com stop e alvo marcados | 500 | 3 | 80% | 2 | 600 | operador sem relatório de risco confunde sorte de semana com estratégia |
| registro de decisão de sair do simulado para o testnet | 350 | 1 | 90% | 1 | 315 | decisão registrada separa ensaio de impulso |
| comparação de versões do modelo no mesmo período simulado | 400 | 2 | 70% | 2 | 280 | trocar o modelo sem comparar no mesmo período é trocar no escuro |
| painel de métricas locais com leitura por semana | 600 | 1 | 80% | 2 | 240 | métrica semanal ajuda quem já tem relatório de risco, não quem não tem |

Ordenação resultante: 1º trava de perda máxima do dia no modo simulado e no testnet (1215); 2º relatório de risco por operação simulada com stop e alvo marcados (600); 3º registro de decisão de sair do simulado para o testnet (315); 4º comparação de versões do modelo no mesmo período simulado (280); 5º painel de métricas locais com leitura por semana (240). Limiar de corte deste ciclo: RICE de pelo menos 298; acima dele a iniciativa entra na fila do ciclo, abaixo espera a próxima rodada de pontuação, sem entrar por entusiasmo informal. Recalcular qualquer número pede registro nesta seção com motivo, para a ordenação não mudar em silêncio.

### OKR do ciclo

Objetivo: Operador entendendo o risco do próprio bot em simulado e testnet antes de pensar em dinheiro real, sem promessa de retorno em nenhuma tela.
Resultados-chave: (1) linha de base hoje, DRY_RUN, testnet e métricas locais entregues, sem relatório de risco por operação simulada; meta, relatório com stop loss e take profit entregue e coberto por teste. (2) linha de base hoje, nenhuma contagem publicada de cenários de trava conferidos; meta, contagem publicada e 100% das travas testadas nos dois estados, simulado e testnet nunca misturados. (3) linha de base hoje, zero iniciativas acima do corte RICE entregues; meta, as três primeiras da ordenação entregues com CI verde e zero garantia de retorno no produto.
Nenhum KR promete lucro, acerto de previsão ou operador ganhando: sem coleta, mede-se trava provada e risco mostrado. Fonte do método: Doerr, Measure What Matters, sobre objetivos e resultados-chave.

### Mapeamento de histórias do usuário

Mapa de histórias (story mapping) deste produto, lido da esquerda para a direita na ordem em que a pessoa vive a tarefa. Espinha dorsal, as atividades em sequência: treinar o modelo e registrar a versão, rodar em simulado com DRY_RUN, ler o relatório de risco das operações, ensaiar no testnet e só então decidir, com registro, se um dia usa a própria chave. Fonte do método: Patton, User Story Mapping.

Esqueleto andante, a primeira fatia horizontal que atravessa a espinha inteira e já entrega valor de ponta a ponta: ciclo simulado completo com trava de não enviar ordem e métricas locais, porque é o menor caminho que já mostra o comportamento do bot sem risco.
Fatias seguintes, em ordem de liberação e sempre cortando a espinha inteira em vez de aprofundar um ponto só: a fatia seguinte soma relatório de risco por operação e comparação de versões do modelo; depois entra o registro de decisão para o testnet, que depende do relatório já existir. História nova entra no mapa na atividade certa antes de entrar na fila, para nenhuma funcionalidade nascer fora da jornada de quem usa.
