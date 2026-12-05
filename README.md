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

Rede LSTM verificada diretamente no arquivo `lstm_model_advanced.h5`:

| Camada | Detalhe |
|---|---|
| Entrada | Janela de 90 candles × 3 features |
| Features | Preço de fechamento, ATR e EMA 20 (nesta ordem) |
| LSTM 1 | 64 neurônios, `return_sequences=True` |
| LSTM 2 | 64 neurônios |
| Densa | 32 neurônios |
| Saída | 1 valor — preço previsto do próximo candle |

A arquitetura em `model.py` é idêntica à do modelo salvo. Para retreinar, use `train.py` (gera um novo `.h5` com a mesma arquitetura).

## 🛠️ Stack Tecnológica

| Camada | Tecnologias |
|---|---|
| Linguagem | Python 3.12 |
| Inteligência Artificial | TensorFlow, Keras (LSTM), Scikit-learn (MinMaxScaler), H5py, Joblib |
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
├── model.py              # Arquitetura LSTM e carregamento do modelo treinado
├── telegram_notifier.py  # Alertas de operação via Telegram (opcional)
├── train.py              # Retreina o modelo e regera o arquivo .h5
├── utils.py              # Logging seguro, leitura de ambiente, retry
├── lstm_model_advanced.h5# Modelo LSTM treinado (657 KB)
├── requirements.txt      # Dependências com versões fixadas
├── .env.example          # Modelo de configuração (copie para .env)
└── tests/                # Testes unitários (unittest)
    ├── test_strategy.py
    └── test_utils.py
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

| Variável | Padrão | Descrição |
|---|---|---|
| `BINANCE_API_KEY` / `BINANCE_API_SECRET` | — | Chaves da API Binance |
| `BINANCE_TESTNET` | `true` | `true` = testnet (sandbox); `false` = mainnet |
| `DRY_RUN` | `true` | `true` = simula ordens; `false` = envia ordens reais |
| `SYMBOL` | `BTC/USDT` | Par negociado |
| `TIMEFRAME` | `15m` | Intervalo dos candles |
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
python bot_trading.py
```

Os logs vão para o console e para `bot.log`. Para parar com segurança, use `Ctrl+C` — ordens pendentes são canceladas.

### 4. Retreinar o modelo

```bash
python train.py --epochs 50 --limit 1500
```

Gera um novo `lstm_model_advanced.h5` com a mesma arquitetura. Faça backup do modelo atual antes e valide o novo modelo em `DRY_RUN`.

### 5. Testes

```bash
python -m unittest discover -s tests -v
```

## 🔒 Segurança

- Chaves de API e tokens vivem **somente** em variáveis de ambiente (`.env`). Nenhum segredo existe no código ou no histórico do Git.
- Logs passam por um filtro que mascara valores de segredos antes de qualquer linha ser emitida.
- Testnet e DRY_RUN são os padrões: dinheiro real exige opt-in explícito.
- Ordens são validadas contra os limites mínimos do par (quantidade e valor mínimo) antes do envio.
- O modelo `.h5` é carregado com `compile=False` e tem a arquitetura validada na abertura — divergências de shape falham rápido, com mensagem clara.

## ⚠️ Disclaimer

Este software é para fins educacionais e de pesquisa. O mercado de criptoativos é volátil e envolve alto risco de perda — inclusive perda total do capital. O desempenho passado do modelo não garante resultados futuros. O desenvolvedor não se responsabiliza por perdas financeiras decorrentes do uso deste bot. Opere apenas com valores que você pode perder e, preferencialmente, valide a estratégia na testnet antes de usar dinheiro real.

---

Desenvolvido por **Manoel Victor Duarte** — Transformação Digital e IA Aplicada.
