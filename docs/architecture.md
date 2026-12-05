# Arquitetura — meu-bot-de-trading

> Documento de arquitetura do bot de trading BTC/USDT na Binance com
> previsão LSTM. Baseado no código real do repositório (commit `999ab02`
> + correções locais da auditoria 2026-12-05). Nada aqui descreve
> funcionalidade que não existe no código.

---

## 1. Casos de uso e restrições

### 1.1 O que o bot faz (casos de uso)

| # | Caso de uso | Descrição |
|---|-------------|-----------|
| UC-1 | Operar BTC/USDT automaticamente | A cada ciclo (padrão 60 s), buscar candles, prever o preço do próximo candle com a LSTM, gerar sinal BUY/SELL/HOLD e executar ordens limite na Binance. |
| UC-2 | Gerenciar risco por operação | Dimensionar cada posição pelo risco (fração do capital arriscada), com stop loss (1,5%) e take profit (3,0%) verificados a cada ciclo. |
| UC-3 | Operar sem dinheiro real | Rodar em DRY_RUN (ordens simuladas) e/ou na testnet da Binance, para validar estratégia e modelo sem expor capital. |
| UC-4 | Alertar o operador | Enviar alertas de abertura/fechamento de posição e de erros ao Telegram (opcional). |
| UC-5 | Retreinar o modelo | Regerar o arquivo `lstm_model_advanced.h5` com `train.py`, mantendo as mesmas features e arquitetura. |

### 1.2 O que o bot NÃO faz (fora de escopo)

- Não opera outros pares além do configurado em `SYMBOL` (padrão `BTC/USDT`).
- Não faz alavancagem, margem, futuros ou short — apenas ordens limite spot de compra e venda.
- Não otimiza hiperparâmetros, não faz backtest e não re-treina sozinho: o retreino é manual (`train.py`).
- Não guarda estado entre execuções: a posição vive só em memória. Se o processo reiniciar com uma posição aberta na exchange, ela **não** é retomada automaticamente.
- Não há interface web, API REST ou dashboard — a operação é via logs e Telegram.

### 1.3 Restrições

- **Dinheiro real é opt-in duplo:** exige `DRY_RUN=false` **e** `BINANCE_TESTNET=false` explícitos no `.env`. O padrão é seguro (`DRY_RUN=true`, `BINANCE_TESTNET=true`).
- **Dependência de rede:** o bot precisa da API da Binance (candles, ordens, cotação USDT/BRL) e, opcionalmente, do Telegram. Sem rede, os ciclos falham e tentam de novo — o loop nunca morre por erro transitório.
- **Mínimo da exchange:** o par BTC/USDT exige ordem de no mínimo ~US$ 10. Com o capital padrão (R$ 100), o custo da ordem fica ~US$ 11–12 — margem fina, monitorada por aviso em log (ver §4.3).
- **Python 3.11+** e dependências fixadas em `requirements.txt` (TensorFlow 2.20, ccxt 4.5.40, pandas 2.3.2, entre outras).
- **Modelo fixo:** a arquitetura e as features do modelo salvo não podem mudar sem retreino (ver §4.4).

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
                       └──┬──────┬──────┬──┘
                          │      │      │
              ┌───────────┘      │      └───────────┐
              ▼                  ▼                  ▼
     ┌──────────────┐   ┌──────────────┐   ┌──────────────────┐
     │ data_handler │   │    model     │   │    strategy      │
     │ candles +    │   │  LSTM (90,3) │   │  sinal · stop/   │
     │ indicadores  │   │  -> preço    │   │  alvo · sizing   │
     └──────────────┘   └──────────────┘   └──────────────────┘
              │                  │                  │
              └──────────────────┴──────────────────┘
                          │
                 ┌────────┴─────────┐
                 ▼                  ▼
        ┌──────────────┐   ┌──────────────────┐
        │    utils     │   │ telegram_notifier│
        │ log seguro · │   │ alertas (opcional)│
        │ env · retry  │   └──────────────────┘
        └──────────────┘
```

O bot é um **processo único, síncrono, em loop**: não há filas, workers,
banco de dados nem serviços externos além da Binance e do Telegram.
Cada ciclo é independente (exceto pela posição em memória) e dura
segundos; entre ciclos o processo dorme por `POLL_INTERVAL_SECONDS`.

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
| Modelo | `model.py` | Definição da LSTM e carregamento do `.h5` |
| Estratégia | `strategy.py` | Sinal, stop/take profit, dimensionamento por risco (funções puras) |
| Exchange | `exchange_connector.py` | Conexão Binance via CCXT, validação e envio de ordens |
| Notificação | `telegram_notifier.py` | Alertas via Telegram (opcional) |
| Utilitários | `utils.py` | Logging com redação de segredos, leitura de env, retry |
| Treino | `train.py` | Retreino da LSTM e regeneração do `.h5` |
| Testes | `tests/` | 27 testes unitários (`test_strategy.py`, `test_utils.py`) |

### 3.1 `bot_trading.py` — orquestrador (entrypoint)

- `run()` é o loop principal: roda até SIGINT/SIGTERM. Valida a
  configuração (`_validate_config`), liga o logging, conecta na exchange
  e carrega o modelo — e só então entra no ciclo.
- Cada ciclo: (1) cotação USDT/BRL → capital em USD; (2) candles +
  indicadores; (3) previsão da LSTM; (4) sinal; (5) gerência da posição.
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

- `fetch_historical_data(symbol, timeframe, lookback, ema_period,
  volatility_lookback, exchange, limit)`: busca candles OHLCV via CCXT
  (reutiliza a conexão quando fornecida; senão usa um cliente público
  sem chaves) e calcula os indicadores. Retorna `None` em falha —
  o chamador decide (o bot tenta no próximo ciclo).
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

- Arquitetura do modelo salvo, verificada nos pesos do `.h5`:
  `Input(90, 3) -> LSTM(64, return_sequences=True) -> LSTM(64) ->
  Dense(32) -> Dense(1)`. Entrada = 90 candles × 3 features;
  saída = 1 valor (preço do próximo candle).
- `build_lstm_model(input_shape=(90, 3), output_shape=1)` reproduz
  exatamente essa arquitetura (sem Dropout nem regularização — qualquer
  mudança impediria o carregamento dos pesos salvos).
- `load_model(model_path)` carrega com `compile=False` (inferência não
  precisa do otimizador) e **valida** input/output contra o esperado,
  falhando rápido com mensagem clara se o arquivo for incompatível.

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

### 3.8 `train.py` — retreino

- CLI: `python train.py [--epochs 50] [--limit 1500] [--output
  lstm_model_advanced.h5]`. Busca candles, monta o dataset com
  normalização **por janela** (cada janela de 90 candles escalada com um
  scaler ajustado na própria janela — idêntico à inferência),
  divide treino/validação cronologicamente (80/20, sem embaralhar —
  embaralhar séries temporais vazaria informação do futuro) e treina
  com `EarlyStopping` (restaura os melhores pesos) +
  `ModelCheckpoint` (salva o melhor `val_loss`).
- **Atenção:** rodar sobrescreve o `.h5` atual. Faça backup do modelo em
  uso e valide o novo modelo em DRY_RUN antes de operar com ele.

### 3.9 `tests/` — testes unitários

- `tests/test_strategy.py`: sinal, stop/take profit, dimensionamento
  por risco (inclui o caso da exchange que arredonda para cima e a
  garantia de que a perda máxima nunca excede o risco).
- `tests/test_utils.py`: leitura de env (bool/float/int) e redação de
  segredos.
- **27 testes, todos passando** (`pytest`, 2026-12-05). Rodam só com a
  biblioteca padrão — `strategy.py` e `utils.py` não importam
  dependências pesadas por desenho, então o CI não precisa instalar
  TensorFlow para testar a lógica de decisão (o job de CI instala o
  `requirements.txt` completo de qualquer forma; ver
  `.github/workflows/ci.yml`).
- O que **não** é testado: `data_handler` (precisa de rede/dados),
  `model` (precisa de TensorFlow), `exchange_connector` (precisa da
  Binance) e `bot_trading.run()` (loop infinito com dependências
  externas). Esses caminhos são validados por revisão e por execução
  em DRY_RUN/testnet.

---

## 4. Fluxo de dados, segurança, escala e trade-offs

### 4.1 Fluxo de dados (um ciclo)

```
.env ──► config (símbolo, capital, risco, stop/alvo, DRY_RUN, testnet)
                │
Binance ──► fetch_ohlcv (BTC/USDT, 15m, ~160 candles)
                │  + cotação USDT/BRL
                ▼
        indicadores: atr (média do range), ema_20
                │
                ▼
        janela (1, 90, 3) [close, atr, ema_20]
        + MinMaxScaler (fit nas últimas 90 linhas)
                │
                ▼
        LSTM ──► preço previsto do próximo candle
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
  Logs: console + bot.log (segredos mascarados)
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
- **Análise estática no CI.** Bandit, Semgrep, CodeQL e Gitleaks rodam
  a cada push/PR (ver `.github/workflows/ci.yml`). Ver `SECURITY.md`
  para o processo de reporte de vulnerabilidades.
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
| Posição só em memória | Simplicidade — sem banco de dados | Reinício do processo perde a posição aberta; não há reconciliação com a exchange na inicialização |
| Fail-open na validação de limites | Não travar o bot quando a exchange não responde `load_markets` | Ordem abaixo do mínimo pode ser enviada e rejeitada pela Binance (registrado como ERROR) |
| ATR = média do range (não Wilder) | Fidelidade ao treinamento — mudar sem retreinar degradaria o modelo | Indicador não é o ATR "clássico"; quem ler o código sem o comentário pode achar que é bug |

### 4.4 Modelo versionado — decisão registrada (2026-12-05)

**Decisão: o arquivo `lstm_model_advanced.h5` (657 KB) permanece
versionado no Git, commitado normalmente. NÃO usar Git LFS e NÃO
descomitar o arquivo.**

Motivos:

1. **Tamanho:** 657 KB está muito abaixo do limite de 100 MB por
   arquivo do GitHub e do limite de 1 GB por repositório — não há
   custo nem bloqueio.
2. **Custo zero:** Git LFS tem cota gratuita limitada (1 GB de
   armazenamento / 1 GB de banda por mês) e adicionaria uma dependência
   de serviço; sem benefício para um arquivo de 657 KB.
3. **Reprodutibilidade:** o `.h5` é o artefato que o bot carrega por
   padrão (`MODEL_FILE=lstm_model_advanced.h5`). Versioná-lo garante
   que qualquer clone rode o bot sem precisar retreinar (que exige
   TensorFlow + download de candles + tempo de treino).
4. **Regenerável:** `train.py` regenera o arquivo com a mesma
   arquitetura; um retreino futuro substitui o `.h5` por um novo commit
   — o histórico do Git guarda as versões anteriores.

O `.gitignore` contém a regra `*.h5` **apenas** para impedir que novos
arquivos de modelo sejam commitados por acidente — o arquivo atual já
estava rastreado antes da regra existir e **continua rastreado**
(o Git não deixa de rastrear um arquivo só porque ele casa com uma
regra nova do `.gitignore`). Para remover o rastreamento um dia (ex.:
migrar para LFS), seria preciso `git rm --cached <arquivo>` — decisão
futura, não desta fundação.

### 4.5 Escala

- **Hoje:** processo único, um par, um ciclo por minuto, sem estado
  persistente. Escala vertical zero — o gargalo é a latência da API,
  não CPU (a inferência da LSTM é uma passada por ciclo).
- **Se crescer:** (a) persistir a posição (arquivo/SQLite) para
  sobreviver a reinícios; (b) separar ingestão de dados, inferência e
  execução em serviços; (c) backtest com dados históricos antes de
  qualquer mudança de estratégia; (d) múltiplos pares/símbolos com
  um modelo por par. Nada disso existe hoje — e não deve ser
  adicionado sem testes cobrindo o novo caminho.

---

## 5. Como rodar (resumo)

```bash
cp .env.example .env   # preencher chaves (testnet, sem saque)
pip install -r requirements.txt
python -m pytest tests/          # 27 testes
python bot_trading.py            # DRY_RUN + testnet por padrão
python train.py                  # retreina e sobrescreve o .h5
```

Ver `README.md` para o guia completo e `SECURITY.md` para o reporte
de vulnerabilidades.
