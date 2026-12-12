# meu-bot-de-trading — imagem do bot (multi-stage, sem root, base fixada)
#
# Build:
#   docker build -t meu-bot-de-trading .
# Execução (DRY_RUN + testnet são os padrões do código; o .env NÃO vai
# para a imagem — monte-o em runtime):
#   docker run --rm --env-file .env meu-bot-de-trading
# Varredura de vulnerabilidades (ver .github/workflows/ci.yml, job trivy):
#   trivy image --severity HIGH,CRITICAL --ignore-unfixed meu-bot-de-trading
#
# Notas de segurança:
# - Base fixada por tag E digest (python:3.12.16-slim-bookworm): builds
#   reproduzíveis; um digest diferente falha em vez de trocar a base
#   silenciosamente. Como o digest envelhece, o stage final roda
#   `apt-get upgrade` (security updates do bookworm) e atualiza
#   pip/setuptools/wheel da base por hash (requirements-build.txt) —
#   sem isso o scan Trivy falha (ver AUDIT-FIX-REPORT.md, seção P1).
# - O bot roda como usuário não-root (`bot`, uid 10001).
# - O SBOM do pip (`pip/_vendor/bom.cdx.json`) é removido no build: o
#   pip 26.x lista ali o setuptools 70.3.0 (dependência de build do
#   próprio pip) e o Trivy o interpreta como pacote instalado — falso
#   positivo CVE-2025-47273. Nenhum setuptools 70.3.0 existe na imagem
#   (venv e base têm 84.2.1); o arquivo é só metadado do pip.
# - Nenhum segredo vai para a imagem: .env, mlruns/ e o SQLite do pipeline
#   estão no .dockerignore; as chaves entram por --env-file em runtime.
# - A imagem é grande (~2 GB, por causa do TensorFlow) — é o custo da
#   inferência local da LSTM; não há variante menor sem trocar o runtime.

# ---------------------------------------------------------------------------
# Stage 1 — builder: instala as dependências num venv isolado.
# ---------------------------------------------------------------------------
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

# Ferramentas de build (só neste stage; não vão para a imagem final).
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements.lock requirements-build.txt .
# Remove o SBOM do pip (`pip/_vendor/bom.cdx.json`, CycloneDX): o pip
# 26.x lista ali o setuptools 70.3.0 (dependência de build do próprio
# pip), e o Trivy interpreta esse SBOM como pacotes instalados —
# falso positivo CVE-2025-47273 (nenhum setuptools 70.3.0 existe na
# imagem: o venv e a base têm 84.2.1, verificado no CI e localmente).
# O arquivo é só metadado informativo do pip; removê-lo não afeta o
# pip nem o bot (o bot nunca invoca o pip em runtime).
# Ferramentas de build pinadas POR HASH (requirements-build.txt,
# --require-hashes): o Scorecard (PinnedDependencies) exige hash em
# TODO `pip install` do Dockerfile — o `pip install --upgrade pip
# setuptools wheel` sem hashes gerava os alertas #35 e #29.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --require-hashes -r requirements-build.txt \
    && /opt/venv/bin/pip install --require-hashes -r requirements.lock \
    && rm -f /opt/venv/lib/python3.12/site-packages/pip/_vendor/bom.cdx.json

# ---------------------------------------------------------------------------
# Stage 2 — runtime: só o venv pronto + o código do bot.
# ---------------------------------------------------------------------------
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Atualiza os pacotes Debian da base (a imagem fixada por digest traz
# versões com CVEs HIGH/CRITICAL já corrigidos no bookworm-security:
# openssl, gnutls, perl-base, zlib1g, apt, krb5, pcre2 etc.) e as cópias
# de pip/setuptools/wheel da imagem base (/usr/local — pip 24.0,
# setuptools 65.5.0, wheel 0.45.1, com CVEs HIGH). O venv copiado do
# builder já vem corrigido pelo pin em requirements.txt. As ferramentas
# da base são atualizadas POR HASH (requirements-build.txt,
# --require-hashes — Scorecard PinnedDependencies, alerta #29):
# o pip 26.0 instalado aqui passa a gerar o SBOM `bom.cdx.json`, que é
# removido logo abaixo (ver comentário no stage builder). Tudo como
# root, antes do USER bot.
COPY requirements-build.txt /tmp/requirements-build.txt
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --require-hashes -r /tmp/requirements-build.txt \
    && rm -f /tmp/requirements-build.txt \
    && rm -f /usr/local/lib/python3.12/site-packages/pip/_vendor/bom.cdx.json

# Usuário não-root (uid fixo, sem shell de login).
RUN groupadd --system --gid 10001 bot \
    && useradd --system --uid 10001 --gid bot --no-log-init \
       --home-dir /app --shell /usr/sbin/nologin bot \
    && mkdir -p /app/mlruns /app/.mlflow-checkpoints \
    && chown -R bot:bot /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=bot:bot bot_trading.py data_handler.py exchange_connector.py \
    metrics.py model.py model_registry.py model_safety.py pipeline.py \
    strategy.py telegram_notifier.py time_utils.py train.py utils.py ./
COPY --chown=bot:bot .env.example ./

USER bot

# O modelo NÃO vai na imagem: na primeira execução, rode o treino
# (gera o registro local — mlflow.db + mlruns — em /app) ou monte um registro existente:
#   docker run --rm --env-file .env -v "$PWD/mlruns:/app/mlruns" -v "$PWD/mlflow.db:/app/mlflow.db" meu-bot-de-trading
# Sem modelo registrado, o bot falha rápido orientando a rodar train.py.
CMD ["python", "bot_trading.py"]

