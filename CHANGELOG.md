# Changelog — meu-bot-de-trading

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
Versões seguem [SemVer](https://semver.org/lang/pt-BR/) quando houver
releases publicadas; até lá, o histórico é por data (ver commits).

## [Unreleased]

### Corrigido

- **CVE-2026-137940 do Pillow sem correção publicada (auditoria
  quíntupla 25/12/2026):** o pip-audit reprovava o CI pelo Pillow
  13.0.0 transitivo de matplotlib e tensorboard, última versão no
  PyPI e ainda afetada. O pin entrou explícito em
  `requirements.txt`, igual ao do lock. Nenhum módulo importa `PIL`,
  com guarda executável nova, e o ignore do pip-audit vale só para
  este CVE, expirando sozinho quando sair versão corrigida.

- **Posição persistida + reconciliação fail-closed (auditoria
  quíntupla 14/12/2026):** a posição não vive mais só em memória —
  posição e intenções de ordem persistem no SQLite do pipeline
  (`position_store.py`), separadas por modo (dry_run/testnet/mainnet),
  e o restart retoma stop/take reconciliando com a exchange antes de
  enviar qualquer ordem. `fetch_open_orders` levanta
  `ExchangeQueryError` em erro (nunca lista vazia): consulta falhando
  = nenhuma ordem no ciclo. Toda ordem leva `newClientOrderId`
  determinístico por ciclo/sinal, registrado antes do envio e
  consultado antes de qualquer reenvio. Padrões `DRY_RUN=true` e
  testnet inalterados. Testes com falha injetada e restart simulado
  (mocks, sem rede) em `tests/test_position_store.py`.

- **Segurança P0 — keras 3.11.3 → 3.16.0:** corrige os 13 alertas do
  Dependabot do keras (7 HIGH de desserialização insegura / path
  traversal no carregamento de modelos + 5 medium + 1 low). O
  `tensorflow` continua em 2.20.0: o pin dele é só `keras>=3.10.0`
  (sem teto) — o keras 3.16.0 instala e roda junto com o TF 2.20.0,
  validado com a suíte de testes do repo. As 7 exceções do keras no
  `.trivyignore` foram removidas (o risco não existe mais).

### Adicionado

- **Métricas Prometheus / Grafana (P3):** `metrics.py` — servidor
  `/metrics` leve (`prometheus_client==0.26.0`), DESABILITADO por
  padrão (`METRICS_ENABLED=false`, porta em `METRICS_PORT`, padrão
  8001 — alinhada ao contrato do stack de observabilidade). Expõe
  ciclos por resultado, duração do ciclo, instante do último ciclo,
  preço atual/previsto, sinal, posição, fila pendente,
  hits/misses do cache-aside e modo simulado (`dry_run`).
  `CandleCache` ganhou contadores
  acumulados `hits`/`misses`. Testes em `tests/test_metrics.py`.
- **SBOM em CI (P3):** job `sbom` no workflow — Trivy gera o SBOM da
  imagem Docker em CycloneDX (`sbom.cyclonedx.json`) e o publica como
  artefato do workflow a cada push/PR. Ver
  `.github/workflows/ci.yml`.
- **Fila + cache-aside (P1):** `pipeline.py` — fila de ingestão e cache
  de candles com TTL, persistidos em SQLite (`pipeline.sqlite3`, estado
  local), sem dependências novas. A ingestão (busca de candles) e a
  inferência (LSTM) agora se comunicam só pela fila; o bot consome o
  snapshot mais recente a cada ciclo. TTL padrão 90 s
  (`CANDLE_CACHE_TTL_SECONDS`). Ver `docs/architecture.md` §3.10 e §4.7.
- **MLflow (P1):** tracking de experimentos e registro do modelo LSTM
  (`model_registry.py`). `train.py` registra params/métricas/avaliação
  (`val_loss`, `val_mae`, `val_rmse`) e publica o modelo como
  `lstm-btc-usdt` com o alias `champion`; o bot carrega
  `models:/lstm-btc-usdt@champion` por padrão. O `.h5` versionado foi
  **removido do repositório** — o modelo vive no registro local
  (SQLite `mlflow.db` + artefatos em `./mlruns`, custo zero). Ver README §4 e `docs/architecture.md` §4.4.
- **Disciplina de tempo (P1):** `time_utils.py` — regra de código: todo
  timestamp é UTC em milissegundos (`int`); datetimes naive são
  rejeitados; timestamps da exchange são validados como ms. A coluna
  `timestamp` do DataFrame passa a ser tz-aware (UTC).
- **Modelo de ameaça (P1):** `docs/threat-model.md` — ativos, atores,
  fluxos, ameaças STRIDE, mitigações e as duas kill chains (chave vazada
  e modelo envenenado), no formato do OWASP Threat Dragon.
- **Runbook das chaves (P1):** `docs/runbook-chaves.md` — criação da
  chave (sem saque, whitelist de IP), rotação a cada 90 dias,
  kill-switch em 5 passos e resposta a incidente de vazamento.
- **Docker (P1):** `Dockerfile` multi-stage (base `python:3.11.13-slim-bookworm`
  fixada por tag e digest, usuário não-root `bot`, sem segredos na imagem)
  e `.dockerignore`. Job `trivy` no CI: build da imagem + varredura
  HIGH/CRITICAL (só vulnerabilidades corrigíveis bloqueiam).
- `CONTRIBUTING.md` e este `CHANGELOG.md`.
- Testes: `tests/test_pipeline.py` (fila + cache-aside),
  `tests/test_time_utils.py` (disciplina de tempo),
  `tests/test_model_registry.py` (resolução e registro do modelo, com
  MLflow falso — sem TensorFlow).

### Alterado

- Dependências com CVEs HIGH/CRITICAL corrigíveis (varredura Trivy
  local, 2026-12-05 — 29 achados em 5 pacotes): `aiohttp` 3.13.3 →
  3.14.5 (12 CVEs), `certifi` 2025.4.26 → 2026.11.20 (1 CRITICAL),
  `cryptography` 46.0.5 → 50.0.2 (3 CVEs; fica na série 50.x porque
  o `mlflow` 3.18.0 exige `cryptography<51`), `urllib3` 2.4.0 → 2.8.0
  (6 CVEs). O `keras` foi para 3.16.0 em 2026-12-06 (P0 — ver
  "Corrigido" acima); antes ficava em 3.11.3 com os 7 CVEs HIGH no
  `.trivyignore` (a hipótese era que subir o keras exigia o
  `tensorflow` 2.22.0 — o pin do TF 2.20.0 é só `keras>=3.10.0`,
  sem teto, então não exigia).
- `data_handler.py`: a conversão OHLCV → DataFrame virou
  `ohlcv_to_dataframe()` (única fonte, usada pela busca direta e pelo
  caminho com cache/fila); timestamps validados como ms UTC.
- `bot_trading.py`: o ciclo usa a fila + cache-aside e carrega o modelo
  do registro do MLflow (`resolve_model_source()`); `MODEL_FILE` passa a
  ser legado (só vale se o arquivo existir no disco).
- `model.py`: validação de shapes extraída para `validate_model_shapes()`
  (reutilizada pelo carregamento via MLflow); docstring atualizada para
  o modelo registrado.
- `train.py`: `--output` passa a ser exportação local opcional (`.keras`);
  o artefato oficial é o modelo registrado no MLflow. `ModelCheckpoint`
  em arquivo removido (o EarlyStopping já restaura os melhores pesos).
- `requirements.txt`: adicionado `mlflow==3.18.0`.
- `.env.example`: novas variáveis (`MODEL_URI`, `MLFLOW_MODEL_NAME`,
  `MLFLOW_TRACKING_URI`, `PIPELINE_DB_PATH`,
  `CANDLE_CACHE_TTL_SECONDS`); `MODEL_FILE` documentado como legado.
- `.gitignore`: `*.keras`, `mlruns/`, `mlflow.db`, `*.sqlite3`.
- `.trivyignore`: exceções documentadas dos 7 CVEs do `keras` 3.11.3
  (ver acima).

### Removido

- `lstm_model_advanced.h5` do repositório (657 KB): o modelo agora vive
  no registro do MLflow. O blob continua no histórico do Git (é um
  artefato, não um segredo — não há reescrita de histórico). Para rodar
  o bot após o clone, execute `python train.py` (treina e registra) ou
  restaure um backup local do `.h5` e aponte `MODEL_FILE` para ele.

### Corrigido

- **CI — job `trivy` (2026-12-05):** a primeira execução falhou no
  "Set up job" — `aquasecurity/trivy-action@0.36.0` não existe; a tag
  é `v0.36.0` (com o prefixo `v`). Corrigido para `@v0.36.0`.
- **Imagem Docker — 59 achados HIGH/CRITICAL do scan Trivy
  (2026-12-05):** 52 em pacotes Debian da base fixada (openssl,
  gnutls, perl-base, zlib1g, apt, krb5, pcre2, libcap, libzstd,
  libpam, gpgv — 7 CRITICAL, 45 HIGH) e 7 em `setuptools`/`wheel`
  da imagem/venv. Corrigido com `apt-get upgrade` no stage final do
  `Dockerfile`, atualização de `setuptools`/`wheel` da base e os pins
  `setuptools==84.2.1` / `wheel==0.48.0` no `requirements.txt`.
  Scan local de `requirements.txt` e `trivy config` do `Dockerfile`:
  0 achados; o scan da imagem é validado pelo job `trivy` do CI.
- **Imagem Docker — falso positivo setuptools 70.3.0 / CVE-2025-47273
  (2026-12-06):** após a correção acima restou 1 achado HIGH. A
  investigação (ver `AUDIT-FIX-REPORT.md`, seção P1) provou que nenhum
  setuptools 70.3.0 existe na imagem: base, venv e `/usr/local` têm
  84.2.1 (confirmado com `pip list` e `find /` dentro da imagem
  real, e reproduzido localmente com `trivy rootfs`). A origem é o
  SBOM do pip (`pip/_vendor/bom.cdx.json`, CycloneDX), que lista o
  setuptools 70.3.0 como dependência de build do próprio pip — o
  Trivy o interpreta como pacote instalado, mas não há código
  setuptools 70.3.0 na imagem (nem diretório em `pip/_vendor`, nem
  dist-info). Corrigido removendo o `bom.cdx.json` no `Dockerfile`
  (builder e stage final) — arquivo só informativo do pip, sem
  efeito no pip nem no bot (o bot nunca invoca o pip em runtime).

## [2026-12-05] — Fundação (P0)

- CI (GitHub Actions): testes, Bandit, Semgrep, CodeQL, Gitleaks
  (histórico completo) a cada push/PR.
- Dependabot habilitado.
- `SECURITY.md` (política de reporte de vulnerabilidades).
- `docs/architecture.md` (método em 4 passos do system-design-primer).
- 27 testes unitários versionados no repo.
- Correção do job de testes do CI (instalação do pytest).
