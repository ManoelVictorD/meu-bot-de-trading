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
