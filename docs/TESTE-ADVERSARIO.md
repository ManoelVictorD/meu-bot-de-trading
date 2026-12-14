# Teste adversário — meu-bot-de-trading

Data: 2026-12-07 · Baseline v2.3 (A21) · Executor: teste automatizado
`tests/test_adversario.py` (22 testes, `pytest`, mesmo estilo da suíte
existente) + verificação manual dos controles que não cabem em teste.

O adversário aqui é o **mercado e a entrada**: preço previsto pelo
modelo, limites, saldo e ordens chegam de fora (modelo ML, API da
exchange, variáveis de ambiente) e cada valor hostil tem que resultar
em **não operar** — nunca em ordem errada, quantidade absurda ou
exceção que pare o bot no meio de um ciclo.

## Vetores executados (todos passam)

| # | Vetor | Resultado |
|---|---|---|
| 1 | `get_signal` com `pred_price=+inf` | **ACHADO REAL — corrigido.** Antes: retornava BUY (o `+inf` é maior que qualquer preço). Depois: `get_signal` retorna HOLD quando qualquer entrada não é finita (`math.isfinite`). |
| 2 | `stop_loss_price` / `take_profit_price` com preço de entrada NaN/inf | **ACHADO REAL — corrigido.** Antes: aceitavam em silêncio e devolviam NaN. Depois: levantam `ValueError` com mensagem clara. |
| 3 | `calculate_quantity` com NaN/inf (preço, saldo ou risco) | **ACHADO REAL — corrigido.** Antes: `ValueError`/`OverflowError` críptico do `math.floor`. Depois: checagem explícita de finitude por entrada, com mensagem clara. |
| 4 | `validate_order` com quantidade/preço NaN | **ACHADO REAL — corrigido.** Antes: retornava `True` — NaN passa em toda comparação (`nan <= 0` é `False`). Depois: checagem `math.isfinite` no início, devolve `(False, motivo)`. |
| 5 | `execute_limit_order` com `side` diferente de `"buy"`/`"sell"` | Seguro: levanta `ValueError` (só `"buy"`/`"sell"` exatos são aceitos; `"BUY"`, `"Buy"`, `"buy "` rejeitados). |
| 6 | Símbolo desconhecido/hostil (`"BTC/USDT; DROP"`, `"XXX/YYY"`) | Seguro: a exchange rejeita; o limite não carregado é documentado como RA-5 no threat-model §6 — a exchange é a última linha de defesa e a falha vai para o log como ERROR. |
| 7 | `get_env_float("NaN")` / `get_env_float("inf")` | Passa NaN adiante (o parse é fiel), mas o vetor 1 bloqueia o uso no sinal. Registrado, não corrigido — a defesa é no consumo, não no parse. |
| 8 | Chave de API em log/mensagem de erro | Seguro: `redact_secrets` mascara as chaves nos logs. |
| 9 | `MODEL_FILE` inexistente / fora do diretório | Seguro: `resolve_model_source` ignora arquivo inexistente; o modelo volta para o fallback. |
| 10 | URI de modelo `http://...`, `file://...`, `../../etc/passwd` | Seguro: `is_mlflow_uri` rejeita `http`/`file`; URI de traversal nunca vira abertura de arquivo local. |
| 11 | `stop_loss`/`take_profit` com `entry_price` zero ou negativo | Seguro: valores inválidos são rejeitados antes do cálculo (o preço de entrada tem que ser positivo e finito). |
| 12 | Quantidade que estoura o saldo (`quantity * price > balance`) | Seguro: `calculate_quantity` limita pela fração de risco e pelo saldo disponível. |
| 13 | Preço previsto igual ao preço atual (diferença zero) | Seguro: retorna HOLD (nenhum sinal quando não há movimento). |
| 14 | `risk_per_trade` fora de (0, 1] | Seguro: rejeitado na validação de entrada. |
| 15 | Ordem com quantidade zero ou negativa | Seguro: `validate_order` rejeita. |
| 16 | Ordem com preço zero ou negativo | Seguro: `validate_order` rejeita. |
| 17 | Limite mínimo da exchange (`min_qty`/`min_notional`) não atendido | Seguro: `validate_order` rejeita abaixo do mínimo. |
| 18 | Exceção de rede da exchange no meio do ciclo | Seguro: o ciclo registra o erro e continua no próximo (não trava o bot). |
| 19 | Modelo com `predict` retornando array vazio / `None` | Seguro: tratado como ausência de sinal (HOLD), sem exceção. |
| 20 | `pred_price` como string `"123.45"` | Seguro: rejeitado pela checagem de tipo/finitude antes do uso. |
| 21 | Múltiplas ordens iguais no mesmo ciclo / restart com posição / consulta falhando | Seguro (14/12/2026): posição/intenções persistidas por modo, `newClientOrderId` determinístico consultado antes de reenviar, reconciliação fail-closed (erro de consulta = nenhuma ordem no ciclo). Testes: `tests/test_position_store.py`. |
| 22 | `DRY_RUN` com valores hostis | Seguro: nenhum envio real acontece; os mesmos vetores 1–4 se aplicam ao caminho simulado. |

## Correções aplicadas (2026-12-07)

- `strategy.py`: `get_signal` (HOLD em não-finito), `stop_loss_price` /
  `take_profit_price` (`ValueError` em entrada não-finita),
  `calculate_quantity` (finitude explícita por entrada).
- `exchange_connector.py`: `validate_order` (finitude no início) +
  `import math`.

## Como rodar

```bash
python -m pytest tests/test_adversario.py -q   # 22 testes
python -m pytest tests/ -q                     # suíte completa
```

## Limitações (o que NÃO foi testado)

- A exchange real (Binance) nunca foi chamada nos testes: o
  `FakeExchange` do teste imita o `ccxt` (rejeita símbolo
  desconhecido, levanta `NetworkError` em falha). O comportamento
  real da exchange é a última linha de defesa documentada (RA-5).
- O modelo LSTM real não foi treinado no teste: `predict` é
  simulado com valores controlados (incluindo os hostis acima).
