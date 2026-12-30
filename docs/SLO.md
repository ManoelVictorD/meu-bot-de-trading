# SLO e recuperação — Advanced Crypto Predictor: LSTM-Based Trading Bot

- **Objetivo:** demonstração/serviço disponível e íntegro; orçamento
  de erro mensal de 1% das verificações de uptime (quando há uptime).
- **Detecção:** workflow de uptime/console do CI; falha abre alerta e
  só fecha com recuperação verificada, nunca por silêncio.
- **Recuperação:** rollback pela release anterior (docs/ROLLBACK.md);
  dado local do usuário não é tocado pela recuperação.
- **Revisão:** SLO e orçamento revistos a cada rotação de especialistas.

## Capacidade do ciclo (29/12/2026)

Demanda medida pelo desenho, sem adivinhar: um par, BTC/USDT, um ciclo
a cada 60 segundos no padrão, janela de 90 candles por previsão e uma
posição por par e modo na tabela de posições. A margem é o próprio
ciclo: se a consulta à exchange atrasar, o ciclo seguinte não empilha
ordem, porque a intenção do ciclo anterior é relida antes de qualquer
envio novo. Perda da instância não perde a posição, que está no SQLite
com WAL e sincronização completa. Não há Kubernetes nem carga
replicada neste repo, logo não há orçamento de interrupção de pods a
declarar; o gatilho de revisão é mudar o intervalo do ciclo, operar
mais de um par ou rodar mais de uma instância sobre a mesma conta.

## Quando chamar uma pessoa (ESP-20, 2026-12-30)

Chame uma pessoa quando tres coisas aparecerem juntas: urgencia de
minutos, porque ordem real pode sair no proximo ciclo; acao possivel
de quem recebe, como pausar o bot, conferir a posicao na exchange ou
revogar a chave; e impacto visivel, por exemplo posicao no SQLite
divergindo da exchange, ordem duplicada pelo mesmo ciclo ou previsao
fora do esquema recusada em sequencia. Falha isolada de rede que o
proximo ciclo absorve, sem posicao aberta divergente, fica em log e
metrica, sem acordar ninguem.
