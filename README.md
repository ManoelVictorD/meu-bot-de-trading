# Advanced Crypto Predictor: LSTM-Based Trading Bot

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![TensorFlow](https://img.shields.io/badge/TensorFlow-2.20-FF6F00?style=for-the-badge&logo=tensorflow&logoColor=white)
![Keras](https://img.shields.io/badge/Keras-3.11-D00000?style=for-the-badge&logo=keras&logoColor=white)
![CCXT](https://img.shields.io/badge/CCXT-4.5-3776AB?style=for-the-badge)
![Binance](https://img.shields.io/badge/Binance-F3BA2F?style=for-the-badge&logo=binance&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)

Bot de trading algorítmico para o par **BTC/USDT** na **Binance**, que combina uma rede neural **LSTM** para previsão de preços com regras clássicas de análise técnica (EMA 20, ATR) e gestão de risco (stop loss, take profit, dimensionamento por risco).

## 📌 Visão Geral

A cada ciclo (padrão: 60 segundos), o bot:

1. Busca os candles recentes do par via CCXT e calcula os indicadores.
2. Alimenta a LSTM com uma janela de 90 candles × 3 features e prevê o preço do próximo candle.
3. Gera o sinal (compra/venda/espera) com filtro de tendência (EMA 20).
4. Executa a operação com dimensionamento de posição pelo risco e acompanha a posição com **stop loss** e **take profit** até o encerramento.

O sistema é modular: dados, estratégia, modelo, exchange e notificações vivem em módulos separados e testáveis.

## 🧠 Arquitetura do Modelo (Deep Learning)

Rede LSTM registrada no MLflow (`lstm-btc-usdt`, alias `champion`):

| Camada | Detalhe |
|---|---|
| Entrada | Janela de 90 candles × 3 features |
| Features | Preço de fechamento, ATR e EMA 20 (nesta ordem) |
| LSTM 1 | 64 neurônios, `return_sequences=True` |
| LSTM 2 | 64 neurônios |
| Densa | 32 neurônios |
| Saída | 1 valor — preço previsto do próximo candle |

A arquitetura em `model.py` é idêntica à do modelo registrado. O modelo
**não** é versionado no Git: `train.py` treina, avalia (`val_loss`,
`val_mae`, `val_rmse`) e publica a versão no registro local do MLflow
(SQLite `mlflow.db` + artefatos em `./mlruns`, custo zero), e o bot carrega o campeão com
`models:/lstm-btc-usdt@champion` (ver `model_registry.py`). Para rodar o
bot após o clone, execute `python train.py` primeiro — sem modelo
registrado, o bot falha rápido orientando a treinar. Quem tem um backup
local do `.h5` antigo pode apontar `MODEL_FILE` para ele (legado).

## 🛠️ Stack Tecnológica

| Camada | Tecnologias |
|---|---|
| Linguagem | Python 3.12 |
| Inteligência Artificial | TensorFlow, Keras (LSTM), Scikit-learn (MinMaxScaler), H5py, Joblib |
| MLOps | MLflow (tracking de experimentos e registro do modelo) |
| Fila e cache | SQLite (fila de ingestão + cache-aside de candles, sem dependências novas) |
| Processamento de Dados | Pandas, NumPy, SciPy |
| Exchange | CCXT, Binance |
| APIs e Rede | Requests, Aiohttp, Urllib3, Certifi, Cryptography |
| Notificações | Python-Telegram-Bot |
| Configuração | Python-Dotenv, Pytz, Typing-Extensions, Packaging |
| Testes | Unittest (biblioteca padrão) |

## 🛡️ Estratégia e Gestão de Risco

- **Filtro de tendência:** compras só são autorizadas se o preço atual estiver acima da EMA 20.
- **Stop loss:** 1,5% abaixo do preço de entrada (`STOP_LOSS_PCT`).
- **Take profit:** 3,0% acima do preço de entrada (`TAKE_PROFIT_PCT`).
- **Dimensionamento de posição:** a perda máxima por operação é exatamente o risco configurado (padrão: 1% do capital). A quantidade é calculada pela distância até o stop loss, truncada (floor) para o passo de precisão do par e validada contra a quantidade e o valor mínimo antes do envio; ordens abaixo do mínimo são recusadas com log (não ajustadas para cima).
- **Margem fina sobre o mínimo da Binance:** com o capital padrão (R$ 100), risco 1% e stop 1,5%, a ordem de compra custa ~US$ 12,35 — apenas ~20% acima do valor mínimo de US$ 10 do par BTC/USDT (cotação assumida: USDT/BRL ≈ 5,40). Abaixo de ~R$ 83 de capital, ou com USDT/BRL acima de ~6,67, toda compra é rejeitada pela exchange e o bot apenas registra o motivo em log, sem operar. O bot emite um aviso destacado quando o custo da ordem fica abaixo de 1,2× o mínimo. Para operar com folga, considere `TRADING_CAPITAL_BRL=150` a `200` — decisão pendente do usuário (ver `AUDIT-FIX-REPORT.md`, §9).
- **Confirmação de execução:** a posição só é considerada aberta após a confirmação de preenchimento (fill) da ordem. Ordens pendentes são acompanhadas a cada ciclo e canceladas no desligamento.
- **Padrões seguros:** o bot nasce em **DRY_RUN** (ordens simuladas) e na **testnet** da Binance. Dinheiro real exige desativar ambos explicitamente no `.env`.

## 📁 Estrutura do Projeto

```text
├── bot_trading.py        # Loop principal: previsão, sinais, abertura/fechamento
├── data_handler.py       # Busca de candles, indicadores e preparação da entrada
├── exchange_connector.py # Conexão Binance (CCXT), validação e execução de ordens
├── strategy.py           # Sinais, dimensionamento, stop loss e take profit
├── model.py              # Arquitetura LSTM e carregamento por arquivo (legado)
├── model_registry.py     # Registro/carregamento do modelo via MLflow
├── pipeline.py           # Fila de ingestão + cache-aside de candles (SQLite)
├── metrics.py            # Métricas Prometheus (/metrics) — desabilitado por padrão
├── time_utils.py         # Disciplina de tempo: UTC em milissegundos
├── telegram_notifier.py  # Alertas de operação via Telegram (opcional)
├── train.py              # Retreina, avalia e registra o modelo no MLflow
├── utils.py              # Logging seguro, leitura de ambiente, retry
├── Dockerfile            # Imagem multi-stage, non-root, base fixada por digest
├── .dockerignore         # Nada de segredo/estado na imagem
├── requirements.txt      # Dependências com versões fixadas
├── .env.example          # Modelo de configuração (copie para .env)
├── docs/
│   ├── architecture.md   # Arquitetura (método em 4 passos)
│   ├── THREAT-MODEL.md   # Modelo de ameaça (STRIDE, kill chains)
│   └── runbook-chaves.md # Runbook das chaves (rotação, kill-switch)
├── CONTRIBUTING.md       # Como contribuir
├── CHANGELOG.md          # Histórico de mudanças
└── tests/                # Testes unitários (pytest)
    ├── test_strategy.py
    ├── test_utils.py
    ├── test_time_utils.py
    ├── test_pipeline.py
    ├── test_metrics.py
    └── test_model_registry.py
```

## 🚀 Como Executar

### 1. Instalação

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configuração

```bash
cp .env.example .env
```

Edite o `.env` com suas chaves da Binance (crie em **Binance → Perfil → API Management**, sem permissão de saque) e, opcionalmente, o token do bot do Telegram. **Nunca commite o `.env`.**

| `BINANCE_API_KEY` / `BINANCE_API_SECRET` | — | Chaves da API Binance |
| `BINANCE_TESTNET` | `true` | `true` = testnet (sandbox); `false` = mainnet |
| `DRY_RUN` | `true` | `true` = simula ordens; `false` = envia ordens reais |
| `SYMBOL` | `BTC/USDT` | Par negociado |
| `TIMEFRAME` | `15m` | Intervalo dos candles |
| `MODEL_URI` | — | URI do modelo (ex.: `models:/lstm-btc-usdt@champion`); vazio = campeão do registro local |
| `MODEL_FILE` | — | Legado: caminho de um `.h5`/`.keras` local existente |
| `MLFLOW_MODEL_NAME` | `lstm-btc-usdt` | Nome do modelo no registro do MLflow |
| `MLFLOW_TRACKING_URI` | — | URI de tracking; vazio = SQLite local (`mlflow.db`) |
| `PIPELINE_DB_PATH` | `pipeline.sqlite3` | SQLite da fila + cache de candles + posição/intenções de ordem persistidas (por modo dry_run/testnet/mainnet) |
| `CANDLE_CACHE_TTL_SECONDS` | `90` | TTL do cache-aside de candles, em segundos |
| `TRADING_CAPITAL_BRL` | `100` | Capital em reais |
| `RISK_PER_TRADE` | `0.01` | Risco por operação (1%) |
| `STOP_LOSS_PCT` | `0.015` | Stop loss (1,5%) |
| `TAKE_PROFIT_PCT` | `0.03` | Take profit (3,0%) |
| `POLL_INTERVAL_SECONDS` | `60` | Intervalo entre ciclos |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | — | Alertas no Telegram (opcional) |
| `LOG_LEVEL` | `INFO` | Nível de log |

> **Primeira execução:** rode com `DRY_RUN=true` e `BINANCE_TESTNET=true` (padrões) e observe os logs antes de operar com dinheiro real.

### 3. Execução

```bash
python train.py --epochs 50 --limit 1500   # primeira vez: treina e registra o modelo
python bot_trading.py
```

> **Primeira execução após o clone:** o modelo não vem no repositório
> (vive no registro local do MLflow). Rode `python train.py` antes de
> `python bot_trading.py` — sem modelo registrado, o bot falha rápido
> orientando a treinar. O registro fica em `mlflow.db` (artefatos em
> `./mlruns`) — local, nunca commitado.

Os logs vão para o console e para `bot.log`. Para parar com segurança, use `Ctrl+C` — ordens pendentes são canceladas.

### 4. Retreinar o modelo

```bash
python train.py --epochs 50 --limit 1500
```

Treina a LSTM, avalia no conjunto de validação (`val_loss`, `val_mae`,
`val_rmse`) e publica a nova versão no registro do MLflow
(`lstm-btc-usdt`, alias `champion`). O bot passa a carregar a nova
versão na próxima inicialização. Valide o novo modelo em `DRY_RUN`
antes de operar com ele. Opcional: `--output modelo.keras` exporta
uma cópia local (nunca commitar). Ver `train.py` e `model_registry.py`.

### 5. Testes

```bash
python -m pytest tests/ -q
```

### 6. Métricas (Prometheus/Grafana)

Desabilitado por padrão — o bot não muda de comportamento sem opt-in:

```bash
# no .env:
METRICS_ENABLED=true
METRICS_PORT=8001
```

Com isso o bot expõe `http://localhost:8001/metrics` (sem autenticação —
só rede local, nunca exponha a porta publicamente). Métricas
(`trading_bot_*`): ciclos por resultado (`ok`/`error`), duração do
ciclo, instante do último ciclo (no Grafana, `time() -
trading_bot_last_cycle_timestamp_seconds` mostra há quanto tempo o bot
não cicla), preço atual e previsto, sinal (`BUY=1`, `HOLD=0`,
`SELL=-1`), posição aberta (0/1), snapshots pendentes na fila e
hits/misses do cache-aside e modo simulado (`dry_run`: 1 = testnet,
0 = dinheiro real). Exemplo de `scrape_config` do Prometheus:

```yaml
scrape_configs:
  - job_name: trading-bot
    static_configs:
      - targets: ["localhost:8001"]
```

Ver `metrics.py` para a lista completa.

### 7. Docker

```bash
docker build -t meu-bot-de-trading .
docker run --rm --env-file .env -v "$PWD/mlruns:/app/mlruns" -v "$PWD/mlflow.db:/app/mlflow.db" meu-bot-de-trading
```

A imagem é multi-stage (base fixada por tag e digest, usuário
não-root) e não contém segredos nem o modelo — o `.env` entra por
`--env-file` e o registro do MLflow por volume. Varredura local:
`trivy image --severity HIGH,CRITICAL --ignore-unfixed meu-bot-de-trading`
(o CI faz o build e a varredura a cada push).

## 🔒 Segurança

- Chaves de API e tokens vivem **somente** em variáveis de ambiente (`.env`). Nenhum segredo existe no código ou no histórico do Git.
- Logs passam por um filtro que mascara valores de segredos antes de qualquer linha ser emitida.
- Testnet e DRY_RUN são os padrões: dinheiro real exige opt-in explícito.
- Ordens são validadas contra os limites mínimos do par (quantidade e valor mínimo) antes do envio.
- O modelo é carregado do registro do MLflow com a arquitetura validada na abertura — divergências de shape falham rápido, com mensagem clara. Modelos só vêm do treino local (registro em `mlflow.db`); o bot nunca baixa modelo de origem externa.
- Modelo de ameaça (STRIDE + kill chains) em `docs/THREAT-MODEL.md`; runbook das chaves — criação sem saque, whitelist de IP, rotação a cada 90 dias, kill-switch e resposta a incidente — em `docs/runbook-chaves.md`.
- CI: Bandit, Semgrep, CodeQL, Gitleaks (histórico completo) e Trivy (imagem Docker) a cada push/PR. O CI também gera o SBOM da imagem em CycloneDX (`sbom.cyclonedx.json`) e o publica como artefato do workflow.
- Todo timestamp é UTC em milissegundos (ver `time_utils.py`) — sem datetime naive, sem horário local, sem confusão entre segundos e ms.
- **Canary token (A49):** tripwire de detecção — https://canarytokens.com/stuff/tags/wuixwnovwp1khcqfcbk1iipa7/submit.aspx — se alguém acessar essa URL, um alerta vai para o e-mail de monitoramento do mantenedor.

## ⚠️ Disclaimer

Este software é para fins educacionais e de pesquisa. O mercado de criptoativos é volátil e envolve alto risco de perda — inclusive perda total do capital. O desempenho passado do modelo não garante resultados futuros. O desenvolvedor não se responsabiliza por perdas financeiras decorrentes do uso deste bot. Opere apenas com valores que você pode perder e, preferencialmente, valide a estratégia na testnet antes de usar dinheiro real.

---

Desenvolvido por **Manoel Victor Duarte** — Transformação Digital e IA Aplicada.

<!-- Branch protection só-status-checks ativada em 2026-12-06 (decisão 6, camadas adicionais de segurança). -->

## Próximos passos / Roadmap

- ~~Retomada de posição após reinício~~ — feita em 14/12/2026: posição/intenções persistidas no SQLite (`position_store.py`), reconciliação fail-closed na inicialização e `newClientOrderId` determinístico por ciclo/sinal (ver `docs/architecture.md`).
- Smoke test da imagem Docker no CI (subir o container em DRY_RUN).
- Alertas de divergência entre posição local e ordens abertas na exchange.


Matriz de camadas de testes (baseline A65): [docs/MATRIZ-TESTES.md](docs/MATRIZ-TESTES.md).

## Como usar

```bash
python3 -m pip install -r requirements.txt  # quando houver
```

Testes: rode a suíte do repositório antes de qualquer mudança (comando no `package.json`/CI). Contribuição: veja `CONTRIBUTING.md`.
