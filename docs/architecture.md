# Arquitetura — meu-bot-de-trading

> Documento de arquitetura do bot de trading BTC/USDT na Binance com
> previsão LSTM. Baseado no código real do repositório (P0 + P1,
> 2026-12-05). Nada aqui descreve funcionalidade que não existe no
> código.

---

## 1. Casos de uso e restrições

### 1.1 O que o bot faz (casos de uso)

| # | Caso de uso | Descrição |
|---|-------------|-----------|
| UC-1 | Operar BTC/USDT automaticamente | A cada ciclo (padrão 60 s), buscar candles, prever o preço do próximo candle com a LSTM, gerar sinal BUY/SELL/HOLD e executar ordens limite na Binance. |
| UC-2 | Gerenciar risco por operação | Dimensionar cada posição pelo risco (fração do capital arriscada), com stop loss (1,5%) e take profit (3,0%) verificados a cada ciclo. |
| UC-3 | Operar sem dinheiro real | Rodar em DRY_RUN (ordens simuladas) e/ou na testnet da Binance, para validar estratégia e modelo sem expor capital. |
| UC-4 | Alertar o operador | Enviar alertas de abertura/fechamento de posição e de erros ao Telegram (opcional). |
| UC-5 | Retreinar o modelo | Regerar o modelo LSTM com `train.py`, registrando params, métricas e avaliação no MLflow e publicando a nova versão no registro (`lstm-btc-usdt`, alias `champion`). |

### 1.2 O que o bot NÃO faz (fora de escopo)

- Não opera outros pares além do configurado em `SYMBOL` (padrão `BTC/USDT`).
- Não faz alavancagem, margem, futuros ou short — apenas ordens limite spot de compra e venda.
- Não otimiza hiperparâmetros, não faz backtest e não re-treina sozinho: o retreino é manual (`train.py`).
- Guarda estado entre execuções: posição e intenções de ordem persistem no SQLite do pipeline (`position_store.py`), separadas por modo (dry_run/testnet/mainnet). Restart retoma a posição (stop/take) e reconcilia com a exchange antes de enviar qualquer ordem; erro de consulta é fail-closed (nenhuma ordem no ciclo).
- Não há interface web, API REST ou dashboard — a operação é via logs e Telegram.

### 1.3 Restrições

- **Dinheiro real é opt-in duplo:** exige `DRY_RUN=false` **e** `BINANCE_TESTNET=false` explícitos no `.env`. O padrão é seguro (`DRY_RUN=true`, `BINANCE_TESTNET=true`).
- **Dependência de rede:** o bot precisa da API da Binance (candles, ordens, cotação USDT/BRL) e, opcionalmente, do Telegram. Sem rede, os ciclos falham e tentam de novo — o loop nunca morre por erro transitório.
- **Mínimo da exchange:** o par BTC/USDT exige ordem de no mínimo ~US$ 10. Com o capital padrão (R$ 100), o custo da ordem fica ~US$ 11–12 — margem fina, monitorada por aviso em log (ver §4.3).
- **Modelo versionado no registro:** o `.h5` não é mais versionado no
  Git (ver §4.4). O modelo vive no registro do MLflow (local, SQLite `mlflow.db`).
- **Modelo fixo:** a arquitetura e as features do modelo registrado não
  podem mudar sem retreino (ver §4.4).
- **Python 3.11+** e dependências fixadas em `requirements.txt` (TensorFlow 2.20, MLflow 3.18, ccxt 4.5.40, pandas 2.3.2, entre outras).

---

## 2. Visão de alto nível

```
                    ┌─────────────────────┐
                    │   Binance (CCXT)    │  candles · ordens · USDT/BRL
                    │  testnet (padrão)   │
                    └────────┬────────────┘
                             │
                    ┌────────┴────────────┐
                    │  exchange_connector │  conexão + validação + ordens
                    └────────┬────────────┘
                             │
   .env ─────────────► ┌─────┴──────────────┐
   (configuração)      │   bot_trading.py   │  loop principal (main)
                       │   (orquestrador)   │
                       └─┬───────┬──────┬───┘
                         │       │      │
              ┌──────────┘       │      └───────────┐
              ▼                  ▼                  ▼
     ┌──────────────┐   ┌──────────────┐   ┌──────────────────┐
     │   pipeline   │   │    model     │   │    strategy      │
     │ fila + cache │   │  LSTM (90,3) │   │  sinal · stop/   │
     │ (SQLite)     │   │  -> preço    │   │  alvo · sizing   │
     └──────┬───────┘   └──────▲───────┘   └──────────────────┘
            │                  │
            ▼                  │ MLflow registry
     ┌──────────────┐   ┌──────┴───────┐
     │ data_handler │   │model_registry│
     │ candles +    │   │ (champion)   │
     │ indicadores  │   └──────────────┘
     └──────────────┘
              │                  │
              └──────────────────┴──────────────────┘
                          │
                 ┌────────┴─────────┐
                 ▼                  ▼
        ┌──────────────┐   ┌──────────────────┐
        │    utils     │   │ telegram_notifier│
        │ log seguro · │   │ alertas (opcional)│
        │ env · retry  │   └──────────────────┘
        │ time_utils   │
        │ (UTC/ms)     │
        └──────────────┘

O bot é um **processo único, síncrono, em loop** — mas, desde a P1, a
ingestão e a inferência não se falam diretamente: a ingestão busca os
candles (com cache-aside) e enfileira o snapshot; a inferência consome
o snapshot mais recente da fila (ver §3.10). Não há workers, banco de
dados de séries nem serviços externos além da Binance, do Telegram e do
registro local do MLflow. Cada ciclo é independente (exceto pela posição
em memória) e dura segundos; entre ciclos o processo dorme por
`POLL_INTERVAL_SECONDS`.

**Princípio de desenho:** módulos separados por responsabilidade, com as
regras de decisão (estratégia) em **funções puras** — sem rede, sem estado
global — para serem testáveis sem dependências pesadas. O que toca rede
(`exchange_connector`, `data_handler.fetch_historical_data`,
`telegram_notifier`) é isolado do que decide (`strategy`).

---

## 3. Componentes principais

| Módulo | Arquivo | Papel |
|---|---|---|
| Orquestrador | `bot_trading.py` | Loop principal, ciclo de decisão, estado da posição, shutdown limpo |
| Dados | `data_handler.py` | Busca de candles, indicadores, preparação da entrada do modelo |
| Pipeline | `pipeline.py` | Fila de ingestão + cache-aside de candles (SQLite, TTL) |
| Métricas | `metrics.py` | Servidor `/metrics` Prometheus (desabilitado por padrão) |
| Modelo | `model.py` | Definição da LSTM, validação de shapes e carregamento por arquivo (legado) |
| Registro | `model_registry.py` | Resolução da origem do modelo e registro/carregamento via MLflow |
| Tempo | `time_utils.py` | Disciplina de tempo: UTC em ms, sem datetime naive |
| Estratégia | `strategy.py` | Sinal, stop/take profit, dimensionamento por risco (funções puras) |
| Exchange | `exchange_connector.py` | Conexão Binance via CCXT, validação e envio de ordens |
| Notificação | `telegram_notifier.py` | Alertas via Telegram (opcional) |
| Utilitários | `utils.py` | Logging com redação de segredos, leitura de env, retry |
| Treino | `train.py` | Retreino da LSTM, avaliação e publicação no registro do MLflow |
| Testes | `tests/` | Testes unitários (`test_strategy.py`, `test_utils.py`, `test_time_utils.py`, `test_pipeline.py`, `test_model_registry.py`) |

### 3.1 `bot_trading.py` — orquestrador (entrypoint)

- `run()` é o loop principal: roda até SIGINT/SIGTERM. Valida a
  configuração (`_validate_config`), liga o logging, conecta na exchange,
  carrega o modelo do registro do MLflow (`model_registry.load_model`) e
  abre o SQLite da fila/cache (`pipeline.connect_pipeline_db`) — e só
  então entra no ciclo.
- Cada ciclo: (1) cotação USDT/BRL → capital em USD; (2) ingestão:
  candles via cache-aside + enqueue do snapshot; (3) inferência:
  consumo do snapshot mais recente da fila, indicadores, previsão da
  LSTM; (4) sinal; (5) gerência da posição.
- A posição é um `dataclass Position` com estados `pending_buy` →
  `open` → `pending_sell` → encerrada. **Uma ordem só vira posição
  aberta após confirmação de preenchimento** (`fetch_order_status` ==
  `"closed"`); ordens canceladas/expiradas/rejeitadas descartam a
  posição pendente (e, se era uma venda, a posição volta a `open`).
- Erros de ciclo são registrados e o loop continua; após 5 erros
  consecutivos, um alerta vai ao Telegram. Em DRY_RUN, compras e vendas
  são apenas simuladas em log — nenhuma ordem é enviada.
- Desligamento limpo: SIGINT/SIGTERM cancela ordem pendente antes de sair.

### 3.2 `data_handler.py` — dados e features

- `ohlcv_to_dataframe(ohlcv, lookback, ema_period, volatility_lookback)`:
  única fonte da conversão de linhas OHLCV brutas para o DataFrame com
  indicadores — usada tanto pela busca direta quanto pelo caminho com
  cache/fila, para que um candle cacheado passe exatamente pela mesma
  construção de features que um candle fresco. Timestamps validados como
  ms UTC (`time_utils.exchange_timestamp_to_ms`) e a coluna `timestamp`
  é tz-aware (UTC).
- `fetch_historical_data(symbol, timeframe, lookback, ema_period,
  volatility_lookback, exchange, limit)`: busca candles OHLCV via CCXT
  (reutiliza a conexão quando fornecida; senão usa um cliente público
  sem chaves) e delega a `ohlcv_to_dataframe`. Retorna `None` em falha —
  o chamador decide (o bot tenta no próximo ciclo). Usada por `train.py`;
  o loop do bot usa o caminho com cache/fila (`pipeline`).
- **Features fixas, nesta ordem:** `[close, atr, ema_20]`
  (`FEATURE_COLUMNS`). O ATR aqui é a média móvel do range
  (`high - low`) — **não** o ATR clássico de Wilder. A definição foi
  mantida idêntica à do treinamento deliberadamente: mudar a definição
  sem retreinar degradaria as previsões.
- `prepare_input_data(df, lookback)`: devolve a janela
  `(1, lookback, 3)` e o `MinMaxScaler` ajustado **apenas nas últimas
  `lookback` linhas** — o mesmo procedimento do treino, para não haver
  divergência treino/inferência (train/serve skew).
- `inverse_transform_price(scaler, scaled_price)`: desfaz a escala do
  preço previsto (coluna 0 = close).
- `build_training_dataset(df, lookback, horizon)`: monta as janelas
  (X, y) usadas por `train.py`.

### 3.3 `model.py` — rede LSTM

- Arquitetura do modelo registrado, verificada nos pesos:
  `Input(90, 3) -> LSTM(64, return_sequences=True) -> LSTM(64) ->
  Dense(32) -> Dense(1)`. Entrada = 90 candles × 3 features;
  saída = 1 valor (preço do próximo candle).
- `build_lstm_model(input_shape=(90, 3), output_shape=1)` reproduz
  exatamente essa arquitetura (sem Dropout nem regularização — qualquer
  mudança impediria o carregamento dos pesos salvos).
- `validate_model_shapes(model)` é a validação única de arquitetura,
  usada tanto pelo carregamento por arquivo quanto pelo carregamento via
  MLflow (`model_registry`).
- `load_model(model_path)` carrega um arquivo `.h5`/`.keras` com
  `compile=False` (inferência não precisa do otimizador) e valida os
  shapes. É o caminho **legado**: o `.h5` não é mais versionado no Git;
  o caminho oficial é `model_registry.load_model` (ver §3.11).

### 3.4 `strategy.py` — decisão e risco (funções puras)

- `get_signal(pred_price, current_price, ema_recent)`: BUY só se a
  previsão está acima do preço atual **e** o preço está acima da EMA 20
  (filtro de tendência); SELL no caso simétrico; HOLD nos demais.
- `stop_loss_price` / `take_profit_price`: preços de saída a partir da
  entrada (padrões 1,5% / 3,0%). `check_exit` retorna `"STOP_LOSS"`,
  `"TAKE_PROFIT"` ou `None`.
- `calculate_quantity(capital, risk_pct, price, stop_loss_pct, exchange,
  symbol)`: dimensionamento **pelo risco** —
  `qty = (capital × risco) / (preço × stop%)`. A perda máxima no stop é
  exatamente `capital × risco`. A quantidade é truncada (floor) para o
  passo de precisão do par, porque `amount_to_precision` pode
  arredondar para cima e empurrar a perda acima do risco configurado.
  Retorna `0.0` se a quantidade ficar abaixo da menor unidade negociável.
- Nenhuma função aqui acessa rede ou estado global — é o módulo coberto
  pelos testes sem dependências externas.

### 3.5 `exchange_connector.py` — Binance via CCXT

- `get_binance_conn(require_keys)`: cria o cliente `ccxt.binance` com
  chaves lidas **somente** de variáveis de ambiente. `BINANCE_TESTNET`
  tem padrão `true` (sandbox); mainnet exige `BINANCE_TESTNET=false`
  explícito. Em DRY_RUN o bot pode operar sem chaves (`require_keys=False`).
- `get_usdt_brl_rate`: cotação USDT/BRL (o capital é configurado em
  reais e convertido a cada ciclo).
- `get_market_limits` / `validate_order`: carregam os limites do par
  (quantidade e custo mínimos) e rejeitam ordens inválidas **antes** do
  envio. Se os limites não puderem ser carregados, a validação é
  ignorada com registro de ERROR (fail-open documentado — ver §4.3).
- `execute_limit_order`: envia ordem limite (compra/venda) com
  quantidade e preço formatados na precisão da exchange; retorna o dict
  da ordem ou `None` em erro. `fetch_order_status` e `cancel_order`
  completam o ciclo de vida da ordem.

### 3.6 `telegram_notifier.py` — alertas (opcional)

- `TelegramNotifier`: wrapper síncrono sobre a biblioteca assíncrona
  `python-telegram-bot` (cada envio roda em seu próprio event loop).
- Desabilitado por padrão: sem `TELEGRAM_BOT_TOKEN` e
  `TELEGRAM_CHAT_ID`, todas as chamadas viram no-ops com aviso em log.
- Métodos: `trade_opened`, `trade_closed` (com PnL %) e `error`.
  Falha de envio **nunca** interrompe o loop de trading.

### 3.7 `utils.py` — logging seguro, env e retry

- `setup_logging`: console + arquivo `bot.log`, com
  `SecretRedactingFilter` — valores de `BINANCE_API_KEY`,
  `BINANCE_API_SECRET` e `TELEGRAM_BOT_TOKEN` são substituídos por
  `***REDACTED***` antes de qualquer linha ser emitida. Os valores são
  re-coletados do ambiente a cada registro (rotação de chaves continua
  mascarada). O filtro é defensivo por desenho: se a própria redação
  falhar, o registro segue sem mascarar em vez de derrubar o logging
  (`# nosec B110` justificado em `utils.py:68`).
- `get_env_str/float/int/bool`: leitura tipada de variáveis de ambiente
  com padrão e erro claro quando o valor é inválido.
- `retry`: decorador de retry com backoff exponencial para chamadas de
  rede instáveis.

### 3.8 `train.py` — retreino e publicação no MLflow

- CLI: `python train.py [--epochs 50] [--limit 1500] [--output
  modelo.keras]`. Busca candles, monta o dataset com normalização
  **por janela** (cada janela de 90 candles escalada com um scaler
  ajustado na própria janela — idêntico à inferência), divide
  treino/validação cronologicamente (80/20, sem embaralhar — embaralhar
  séries temporais vazaria informação do futuro) e treina com
  `EarlyStopping` (restaura os melhores pesos).
- Dentro de uma run do experimento `lstm-btc-usdt`, registra params
  (épocas, batch, lookback, símbolo, features, arquitetura) e métricas
  de avaliação (`val_loss` da melhor época, `val_mae`, `val_rmse` em
  unidades escaladas) e publica o modelo no registro como
  `lstm-btc-usdt`, apontando o alias `champion` para a nova versão
  (ver §3.11). O bot carrega o campeão na próxima inicialização.
- **Atenção:** retreinar e registrar SUBSTITUI o `champion`. Faça backup
  da decisão (a versão anterior continua no registro — o alias é que
  muda) e valide o novo modelo em DRY_RUN antes de operar com ele.
  `--output` é só uma exportação local opcional (`.keras`), nunca
  commitada.

### 3.9 `tests/` — testes unitários

- `tests/test_strategy.py`: sinal, stop/take profit, dimensionamento
  por risco (inclui o caso da exchange que arredonda para cima e a
  garantia de que a perda máxima nunca excede o risco).
- `tests/test_utils.py`: leitura de env (bool/float/int) e redação de
  segredos.
- `tests/test_time_utils.py`: disciplina de tempo — round-trip
  ms↔datetime, rejeição de datetime naive e de timestamp em segundos,
  expiração de TTL.
- `tests/test_pipeline.py`: fila + cache-aside — hit/miss/expiração do
  cache, `get_or_fetch` sem cachear falha, semântica de `pop_latest`
  (só o mais recente), persistência do snapshot após reabrir o SQLite.
- `tests/test_model_registry.py`: resolução da origem do modelo
  (`MODEL_URI` > `MODEL_FILE` existente > `champion`), carregamento do
  registro e publicação (params/métricas/alias) — com um MLflow falso,
  sem TensorFlow.
- `tests/test_metrics.py`: `/metrics` — subida do servidor e conteúdo
  do endpoint, mapeamento do sinal, delta dos contadores de cache e
  no-ops com o servidor desabilitado (com `importorskip` do
  `prometheus_client`).
- **76 testes, todos passando** (`pytest`, 2026-12-06). `strategy`,
  `utils`, `time_utils`, `pipeline` e `model_registry` rodam só com a
  biblioteca padrão — não importam dependências pesadas por desenho, e
  o CI não precisa instalar o TensorFlow para testar a lógica de decisão
  (o job de CI instala o `requirements.txt` completo de qualquer forma;
  ver `.github/workflows/ci.yml`).
- O que **não** é testado: `data_handler` (precisa de rede/dados),
  `model` (precisa de TensorFlow), `exchange_connector` (precisa da
  Binance) e `bot_trading.run()` (loop infinito com dependências
  externas). Esses caminhos são validados por revisão e por execução
  em DRY_RUN/testnet.

### 3.10 `pipeline.py` — fila + cache-aside (P1)

- **Por quê (system-design-primer):** fila desacoplando ingestão e
  inferência; cache-aside de candles. O bot original buscava candles e
  previa no mesmo passo, na mesma função — uma falha de rede na busca
  era uma falha do ciclo inteiro, e cada ciclo pagava uma chamada à
  Binance mesmo quando os dados ainda estavam frescos.
- **Implementação leve, sem dependências novas:** só a biblioteca
  padrão (`sqlite3` + `json`). Nada de Redis/Kafka: um par, um ciclo
  por minuto, não precisa de broker. O aviso contra sobre-engenharia
  (awesome-scalability) vale aqui — nada de CQRS/event sourcing num
  repo pequeno.
- `CandleCache`: cache-aside por chave `symbol|timeframe|limit`, com
  TTL (padrão 90 s, `CANDLE_CACHE_TTL_SECONDS`). Guarda as linhas OHLCV
  brutas — nunca o DataFrame com indicadores, para não haver divergência
  entre o cacheado e a definição atual de features. Em falha da fonte,
  nada é cacheado (um miss continua sendo um miss).
- `IngestionQueue`: fila FIFO persistida. A ingestão enfileira
  `{symbol, timeframe, fetched_at_ms, ohlcv}`; a inferência consome o
  snapshot **mais recente** pendente (`pop_latest`) e descarta os mais
  antigos — para previsão só o candle mais fresco importa. Se o processo
  cair entre o `enqueue` e o consumo, o snapshot continua pendente no
  SQLite e é consumido na próxima execução.
- Uma só conexão SQLite para os dois (`connect_pipeline_db`), caminho
  em `PIPELINE_DB_PATH` (padrão `pipeline.sqlite3`, no `.gitignore` —
  é estado local, nunca commitado).
- **Evolução futura (documentada, não implementada):** o produtor pode
  virar uma thread/processo separado que enfileira a cada
  `POLL_INTERVAL_SECONDS`, e a inferência consumir em seu próprio ritmo.
  A interface (`enqueue`/`pop_latest`) já é a fronteira entre os dois
  lados — a mudança é só de quem chama, não do contrato. O próximo
  passo antes disso é persistir a posição (§4.5), não paralelizar.

### 3.11 `model_registry.py` — MLflow (P1)

- Tracking local em SQLite (`mlflow.db`, custo zero, nenhum servidor) e registro
  do modelo `lstm-btc-usdt` com alias `champion`.
- `resolve_model_source()`: prioridade `MODEL_URI` (env) >
  `MODEL_FILE` existente (legado) > `models:/lstm-btc-usdt@champion`.
- `load_model(source)`: despacha entre URI do MLflow
  (`models:/`, `runs:/` — carregado com `mlflow.tensorflow.load_model`
  + validação de shapes) e arquivo local.
- `register_trained_model(model, run_id, params, metrics)`: registra
  params/métricas, salva o modelo (flavor TensorFlow), cria a versão
  no registro e aponta o alias `champion` para ela.
- O `mlflow` é importado de forma preguiçosa (dentro das funções):
  quem não treina nem carrega modelo não paga o import.

### 3.13 `metrics.py` — /metrics Prometheus (P3)

- **Desabilitado por padrão** (`METRICS_ENABLED=false`): o bot não muda
  de comportamento sem opt-in explícito no `.env`. Com
  `METRICS_ENABLED=true`, sobe um servidor HTTP leve
  (`prometheus_client.start_http_server`) em `METRICS_PORT` (padrão
  8001) e expõe `http://localhost:8001/metrics` — sem autenticação,
  por isso só rede local (nunca exponha a porta publicamente).
- Métricas (`trading_bot_*`): `cycles_total{result="ok"|"error"}`,
  `cycle_duration_seconds`, `last_cycle_timestamp_seconds` (para o
  Grafana detectar bot parado: `time() - ...`), `current_price_usd`,
  `predicted_price_usd`, `signal` (BUY=1, HOLD=0, SELL=-1),
  `position_open` (0/1), `queue_pending`, `cache_hits_total` /
  `cache_misses_total`.
- O `prometheus_client` é importado de forma preguiçosa e as funções de
  atualização viram no-ops sem o servidor — o loop nunca paga o custo
  de métricas desabilitadas, e o bot segue operando se a biblioteca
  faltar ou a porta estiver ocupada (só um aviso em log). Registry
  dedicado por subida (não o global): uma nova tentativa após falha
  não esbarra em "Duplicated timeseries".
- `CandleCache` expõe contadores acumulados `hits`/`misses`
  (lidos por `metrics.set_pipeline`, que soma só o delta aos
  Counters do Prometheus). O `bot_trading.py` atualiza preço, sinal,
  posição, fila e cache a cada ciclo e registra ok/erro com a duração.

### 3.12 `time_utils.py` — disciplina de tempo (P1)

- **Regra de código (every-programmer-should-know — falsidades sobre
  tempo/fusos): todo timestamp do bot é UTC, representado como
  milissegundos desde a época Unix (`int`).** Não existem datetimes
  naive, timestamps em segundos ou horário local no código.
- `now_ms()` / `utc_now()` / `to_epoch_ms()` / `from_epoch_ms()` /
  `format_utc_iso()` (só para logs) / `exchange_timestamp_to_ms()`
  (valida e normaliza o timestamp do candle; rejeita segundos por
  engano) / `is_expired()` (comparação de TTL em ms UTC).
- A Binance devolve ms UTC; o pandas, o SQLite e os logs concordam
  sobre o que um número significa porque todos passam por aqui.

---

## 4. Fluxo de dados, segurança, escala e trade-offs

### 4.1 Fluxo de dados (um ciclo)

```
.env ──► config (símbolo, capital, risco, stop/alvo, DRY_RUN, testnet)
                │
Binance ──► fetch_ohlcv (BTC/USDT, 15m, ~160 candles)
                │  + cotação USDT/BRL
                │  [cache-aside: hit dentro do TTL (90 s) evita a rede]
                ▼
        IngestionQueue.enqueue(snapshot {symbol, timeframe,
                                         fetched_at_ms, ohlcv})
                │
                ▼
        IngestionQueue.pop_latest() ──► snapshot mais recente
                │
                ▼
        ohlcv_to_dataframe ──► indicadores: atr (média do range), ema_20
                │
                ▼
        janela (1, 90, 3) [close, atr, ema_20]
        + MinMaxScaler (fit nas últimas 90 linhas)
                │
                ▼
        LSTM (do registro do MLflow, champion) ──► preço previsto
                │
                ▼
        get_signal(previsto, atual, ema_20) ──► BUY / SELL / HOLD
                │
        ┌───────┴────────┐
        │ sem posição    │ com posição
        │ + BUY          │ + stop/alvo/SELL
        ▼                ▼
  calculate_quantity   ordem de venda
  (risco 1% do capital)  (limite, a mercado atual)
        │                │
        ▼                ▼
  ordem limite de compra ──► aguarda fill ──► posição aberta
  (só vira "open" após status "closed")
        │
        ▼
  Telegram: abertura / fechamento / erro (opcional)
  Logs: console + bot.log (segredos mascarados, timestamps UTC em ms)
```

### 4.2 Segurança

- **Segredos só via ambiente.** `BINANCE_API_KEY`,
  `BINANCE_API_SECRET` e `TELEGRAM_BOT_TOKEN` são lidos de variáveis de
  ambiente (`.env` via `python-dotenv`); nunca há chave no código.
  O `.env` está no `.gitignore` e nunca é commitado. O `.env.example`
  contém apenas placeholders.
- **Redação em logs.** `SecretRedactingFilter` mascara os valores dos
  segredos em console e arquivo antes da emissão (ver §3.7).
- **Padrões seguros.** `DRY_RUN=true` e `BINANCE_TESTNET=true` por
  padrão. Dinheiro real exige duas mudanças explícitas no `.env`.
  Chaves de API devem ser criadas **sem permissão de saque** e, de
  preferência, com IP fixo e apenas "Spot & Margin Trading".
- **Validação antes do envio.** Ordens são validadas contra os limites
  mínimos do par e formatadas na precisão da exchange antes de ir à
  Binance; valores inválidos levantam `ValueError` nas funções puras.
- **Análise estática e varredura no CI.** Bandit, Semgrep, CodeQL,
  Gitleaks e Trivy (imagem Docker) rodam a cada push/PR (ver
  `.github/workflows/ci.yml`). O CI também gera o SBOM da imagem em
  CycloneDX e o publica como artefato do workflow (job `sbom`). Ver `SECURITY.md` para o processo de
  reporte de vulnerabilidades.
- **Modelo de ameaça e runbook.** `docs/THREAT-MODEL.md` (STRIDE,
  kill chains da chave e do modelo) e `docs/runbook-chaves.md`
  (criação sem saque, whitelist de IP, rotação a cada 90 dias,
  kill-switch, resposta a incidente). A chave é a joia da coroa —
  os dois documentos são parte da arquitetura, não apêndice.
- **Imagem Docker endurecida.** A base é fixada por tag e digest, mas
  um digest envelhece: o scan Trivy da imagem (2026-12-05) encontrou
  59 achados HIGH/CRITICAL — 52 em pacotes Debian da base
  (openssl, gnutls, perl-base, zlib1g, apt, krb5, pcre2 etc., todos
  com correção no bookworm-security) e 7 em `setuptools`/`wheel`
  (a base traz 65.5.0/0.45.1). Por isso o stage final do `Dockerfile`
  roda `apt-get upgrade` e atualiza `setuptools`/`wheel` da base, e
  o `requirements.txt` fixa `setuptools==84.2.1` e `wheel==0.48.0`
  (o venv). Lição registrada: pin de digest não dispensa atualizar
  a base — o scan de imagem é o que prova isso a cada push.
- **Falso positivo conhecido do Trivy.** O SBOM do pip
  (`pip/_vendor/bom.cdx.json`, CycloneDX) lista o setuptools 70.3.0
  como dependência de build do próprio pip, e o Trivy o interpreta
  como pacote instalado (CVE-2025-47273) — mas não há código
  setuptools 70.3.0 na imagem (venv e base têm 84.2.1; verificado
  com `pip list` e `find /` dentro da imagem real e reproduzido
  localmente com `trivy rootfs`). Por isso o `Dockerfile` remove o
  `bom.cdx.json` no build (é só metadado informativo do pip).
- **Limite honesto:** o fail-open de `validate_order` (ordem enviada
  sem validação de mínimo quando os limites não carregam) é um risco
  conhecido e documentado — a exchange rejeitaria a ordem, mas o bot
  não bloqueia localmente nesse caso. Não há mecanismo de "kill switch"
  remoto nem autenticação além das chaves da exchange.

### 4.3 Gestão de risco e trade-offs operacionais

| Decisão | Por quê | Custo / risco residual |
|---|---|---|
| Dimensionamento pelo risco (1% por operação) | A perda máxima por trade é conhecida antes de entrar | Com capital pequeno (R$ 100), a ordem fica ~US$ 11–12, perto do mínimo de US$ 10 — qualquer desvalorização do real pode passar a rejeitar compras (aviso de 1,2× em log) |
| Stop 1,5% / alvo 3,0% (risco:retorno 1:2) | Assimetria favorável por operação | Stops frequentes em mercado lateral; o modelo erra — stop não protege contra gap |
| Entrada só com confirmação de fill | Evita posição "fantasma" quando a ordem não executa | Latência de um ciclo entre envio e confirmação |
| Loop que nunca morre | Uma falha transitória (rede, API) não derruba o bot | Erro persistente pode gerar 5 ciclos de erro antes do alerta; sem supervisão externa (systemd/supervisor) o processo pode morrer sem ninguém notar |
| Posição persistida + reconciliação fail-closed (14/12/2026) | Restart não perde stop/take nem duplica ordem; `newClientOrderId` determinístico por ciclo/sinal, intenção gravada antes do envio e consultada antes de reenviar | Depende do SQLite local íntegro (WAL + synchronous=FULL); estado corrompido ou compra aberta com posição aberta bloqueia novas ordens até resolução manual |
| Fail-closed na validação de limites e na reconciliação | Sem limites/consulta confiável não há como provar que enviar é seguro | Ciclo sem ordem enquanto a exchange não responde; a posição aberta aguarda a reconciliação para sair |
| ATR = média do range (não Wilder) | Fidelidade ao treinamento — mudar sem retreinar degradaria o modelo | Indicador não é o ATR "clássico"; quem ler o código sem o comentário pode achar que é bug |

### 4.4 Modelo versionado — decisão registrada (2026-12-05, revista na P1)

**Decisão original (P0, 2026-12-05):** o arquivo
`lstm_model_advanced.h5` (657 KB) permanecia versionado no Git,
commitado normalmente — sem Git LFS e sem descomitar. Motivos na época:
tamanho muito abaixo dos limites do GitHub, custo zero do LFS evitado,
reprodutibilidade (qualquer clone rodava o bot sem retreinar) e
regenerabilidade via `train.py`.

**Revisão (P1, 2026-12-05): a decisão foi revertida.** O `.h5` foi
**removido do repositório** e o modelo passou a viver no **registro do
MLflow** (`lstm-btc-usdt`, alias `champion`, tracking local em
SQLite `mlflow.db`). Motivos da reversão:

1. **Versionamento de verdade:** o Git guarda blobs, não modelos — sem
   params, sem métricas, sem avaliação, sem saber qual treino gerou
   qual arquivo. O MLflow registra tudo isso por run e por versão
   (`val_loss`, `val_mae`, `val_rmse`, épocas, lookback, features).
2. **Comparação entre versões:** o alias `champion` aponta para a
   versão aprovada; a anterior continua no registro e pode voltar a ser
   `champion` se o novo treino for pior — com o `.h5` no Git, "voltar"
   era caçar um commit.
3. **Custo zero mantido:** tracking local em SQLite (`mlflow.db`), nenhum servidor,
   nenhum serviço pago — a mesma economia que motivou a decisão original.
4. **O trade-off aceito:** um clone fresco não roda o bot sem antes
   rodar `python train.py` (treina e registra localmente) ou restaurar
   um backup do `.h5` e apontar `MODEL_FILE` para ele. O README deixa
   isso explícito no §"Como Executar"; o bot falha rápido com a
   orientação se não houver modelo registrado.

O blob do `.h5` continua no histórico do Git (é um artefato, não um
segredo — não há reescrita de histórico). O `.gitignore` contém `*.h5`,
`*.keras`, `mlruns/` e `*.sqlite3` para que nenhum artefato de modelo
ou estado local volte a ser commitado por acidente.

### 4.5 Escala

- **Hoje:** processo único, um par, um ciclo por minuto, sem estado
  persistente — exceto a fila/cache em SQLite (que sobrevive a
  reinícios) e o registro local do MLflow. Escala vertical zero — o
  gargalo é a latência da API, não CPU (a inferência da LSTM é uma
  passada por ciclo).
- **Consistência (system-design-primer):** forte para ordens (a posição
  só vira "open" após confirmação de fill; ordens são validadas antes
  do envio) e eventual para exibição (o cache-aside pode servir candles
  de até 90 s; a previsão usa o snapshot mais recente da fila, não
  necessariamente o candle do último milissegundo).
- **Se crescer:** (a) persistir a posição (arquivo/SQLite) para
  sobreviver a reinícios; (b) separar ingestão e inferência em
  processos (a fronteira já existe — `pipeline.py`, ver §3.10);
  (c) backtest com dados históricos antes de qualquer mudança de
  estratégia; (d) múltiplos pares/símbolos com um modelo por par;
  (e) tracking remoto do MLflow (servidor) quando houver mais de uma
  máquina treinando. Nada disso existe hoje — e não deve ser
  adicionado sem testes cobrindo o novo caminho.

### 4.6 Disciplina de tempo (P1)

**Regra de código: todo timestamp é UTC, em milissegundos desde a época
Unix (`int`).** Ver `time_utils.py` (§3.12). Consequências práticas:

- A coluna `timestamp` do DataFrame é tz-aware (UTC); timestamps da
  exchange são validados como ms antes de qualquer uso (segundos por
  engano são rejeitados com erro claro, não silenciosamente).
- `fetched_at_ms` (cache e fila) e os logs usam o mesmo relógio — dá
  para correlacionar um ciclo com as ordens da Binance sem conversão.
- O TTL do cache e qualquer comparação de idade são feitos em ms UTC
  (`time_utils.is_expired`), nunca com datetime naive ou horário local.
- `format_utc_iso()` existe só para exibição (logs, mensagens). Nunca
  armazene, compare ou ordene pela string — o valor canônico é o `int`.

### 4.7 Fila + cache-aside (P1)

Ver §3.10 para a implementação. As decisões de desenho:

| Decisão | Por quê | Custo / risco residual |
|---|---|---|
| SQLite em vez de Redis/Kafka | Zero dependência nova, zero custo, zero serviço para operar; o volume é um snapshot por minuto | Concorrência limitada a um processo (aceito — o bot é single-process) |
| Cache guarda OHLCV bruto, não o DataFrame | Indicadores recalculados a cada consumo — sem divergência entre o cacheado e a definição atual de features | Recalcula indicadores no hit (barato: ~160 linhas) |
| `pop_latest` descarta snapshots antigos | Para previsão só o candle mais fresco importa | Um consumidor lento nunca processa dado obsoleto — mas também nunca "vê" o que perdeu (aceito: previsão não é auditoria) |
| TTL 90 s (padrão) | Com `POLL_INTERVAL_SECONDS=60`, ~metade dos ciclos evita a rede | Candles com até 90 s de idade alimentam a previsão (consistência eventual — ver §4.5) |

---

## 5. Como rodar (resumo)

```bash
cp .env.example .env   # preencher chaves (testnet, sem saque)
pip install -r requirements.txt
python -m pytest tests/          # testes unitários
python train.py                  # treina, avalia e registra o modelo no MLflow
python bot_trading.py            # DRY_RUN + testnet por padrão; carrega o champion
```

Na primeira execução após o clone, `python train.py` é obrigatório: o
modelo não vem no repositório (vive no registro local do MLflow, ver
§4.4). Sem modelo registrado, o bot falha rápido orientando a rodar o
treino. Com Docker (ver `Dockerfile`):

```bash
docker build -t meu-bot-de-trading .
docker run --rm --env-file .env -v "$PWD/mlruns:/app/mlruns" -v "$PWD/mlflow.db:/app/mlflow.db" meu-bot-de-trading
```

Ver `README.md` para o guia completo, `SECURITY.md` para o reporte de
vulnerabilidades, `docs/THREAT-MODEL.md` para o modelo de ameaça e
`docs/runbook-chaves.md` para o runbook das chaves.
