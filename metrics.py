"""Métricas Prometheus (``/metrics``) para o Grafana — P3.

DESABILITADO por padrão: o bot não muda de comportamento sem
``METRICS_ENABLED=true`` no ``.env``. Quando habilitado, sobe um
servidor HTTP leve (``prometheus_client.start_http_server``) na porta
de ``METRICS_PORT`` (padrão 8001) e expõe as métricas abaixo em
``http://localhost:8001/metrics`` — sem autenticação, por isso a porta
só deve ser exposta na rede local / ao Prometheus (nunca pública).

Métricas expostas (prefixo ``trading_bot_``):

- ``cycles_total{result="ok"|"error"}`` — ciclos do loop concluídos.
- ``cycle_duration_seconds`` — duração de cada ciclo (histograma).
- ``last_cycle_timestamp_seconds`` — instante (ms UTC → s) do último
  ciclo concluído; no Grafana, ``time() - ...`` mostra há quanto tempo
  o bot não cicla (detecção de bot parado).
- ``current_price_usd`` / ``predicted_price_usd`` — preço atual e
  previsto pelo LSTM no último ciclo.
- ``signal`` — sinal do último ciclo: ``BUY=1``, ``HOLD=0``, ``SELL=-1``.
- ``position_open`` — ``1`` com posição aberta, ``0`` sem posição.
- ``queue_pending`` — snapshots pendentes na fila de ingestão.
- ``dry_run`` — ``1`` em testnet/simulado, ``0`` com dinheiro real.
- ``cache_hits_total`` / ``cache_misses_total`` — hits/misses do
  cache-aside de candles (ver ``pipeline.CandleCache``).

Este módulo só importa a biblioteca padrão no topo: o
``prometheus_client`` é importado de forma preguiçosa dentro de
``start_metrics_server``. Sem a biblioteca instalada, habilitar as
métricas só registra um aviso e o bot segue normalmente (sem
``/metrics``) — e todas as funções de atualização viram no-ops quando
o servidor não foi iniciado, para o loop nunca pagar o custo de
métricas desabilitadas. Ver ``tests/test_metrics.py``.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from time_utils import now_ms

logger = logging.getLogger("trading_bot.metrics")

# Sinal → valor numérico do gauge ``trading_bot_signal`` (documentado
# acima; HOLD=0 para o Grafana mostrar "sem sinal" como zero).
SIGNAL_VALUES = {"HOLD": 0, "BUY": 1, "SELL": -1}

_metrics: Optional[dict] = None
_cache_hits_seen = 0
_cache_misses_seen = 0


def _build_metrics(prometheus_client) -> tuple[dict, Any]:
    """Cria os objetos de métrica num Registry próprio (só chamado com o
    servidor habilitado).

    Registry dedicado (não o global): uma nova tentativa de subida após
    falha não esbarra em "Duplicated timeseries" no registro global, e
    cada ``start_metrics_server`` é independente.
    """
    registry = prometheus_client.CollectorRegistry()
    common = {"registry": registry}
    return {
        "cycles_total": prometheus_client.Counter(
            "trading_bot_cycles_total",
            "Ciclos do loop principal concluídos, por resultado.",
            ["result"],
            **common,
        ),
        "cycle_duration": prometheus_client.Histogram(
            "trading_bot_cycle_duration_seconds",
            "Duração de cada ciclo do loop principal.",
            **common,
        ),
        "last_cycle_timestamp": prometheus_client.Gauge(
            "trading_bot_last_cycle_timestamp_seconds",
            "Instante (segundos UTC) do último ciclo concluído.",
            **common,
        ),
        "current_price": prometheus_client.Gauge(
            "trading_bot_current_price_usd",
            "Preço atual do par no último ciclo.",
            **common,
        ),
        "predicted_price": prometheus_client.Gauge(
            "trading_bot_predicted_price_usd",
            "Preço previsto pelo LSTM no último ciclo.",
            **common,
        ),
        "signal": prometheus_client.Gauge(
            "trading_bot_signal",
            "Sinal do último ciclo (BUY=1, HOLD=0, SELL=-1).",
            **common,
        ),
        "position_open": prometheus_client.Gauge(
            "trading_bot_position_open",
            "1 com posição aberta, 0 sem posição.",
            **common,
        ),
        "queue_pending": prometheus_client.Gauge(
            "trading_bot_queue_pending",
            "Snapshots pendentes na fila de ingestão.",
            **common,
        ),
        "cache_hits_total": prometheus_client.Counter(
            "trading_bot_cache_hits_total",
            "Hits do cache-aside de candles.",
            **common,
        ),
        "cache_misses_total": prometheus_client.Counter(
            "trading_bot_cache_misses_total",
            "Misses do cache-aside de candles.",
            **common,
        ),
        "dry_run": prometheus_client.Gauge(
            "trading_bot_dry_run",
            "1 = testnet/simulado, 0 = dinheiro real.",
            **common,
        ),
    }, registry


def start_metrics_server(port: int = 8001) -> Optional[int]:
    """Sobe o servidor HTTP do ``/metrics`` e retorna a porta.

    Retorna None (e só registra um aviso) se o ``prometheus_client``
    não estiver instalado ou se a porta não puder ser aberta — o bot
    segue operando normalmente, sem métricas. Idempotente: a segunda
    chamada devolve a porta já ativa sem subir outro servidor.
    """
    global _metrics
    if _metrics is not None:
        return port
    try:
        from prometheus_client import start_http_server
    except ImportError:
        logger.warning(
            "METRICS_ENABLED=true mas prometheus_client não está "
            "instalado — /metrics desabilitado. Instale com "
            "`pip install -r requirements.txt`."
        )
        return None
    try:
        import prometheus_client

        _metrics, registry = _build_metrics(prometheus_client)
        # Bind SÓ em localhost (camada adicional 2026-12-06): o
        # start_http_server do prometheus_client escuta em 0.0.0.0 por
        # padrão — o /metrics ficaria exposto na rede local. O servidor
        # continua acessível em http://localhost:<porta>/metrics.
        start_http_server(port, addr="127.0.0.1", registry=registry)
    except OSError as exc:
        logger.warning("Não foi possível abrir /metrics na porta %d: %s", port, exc)
        _metrics = None
        return None
    logger.info("Métricas Prometheus em http://localhost:%d/metrics", port)
    return port


def set_dry_run(dry_run: bool) -> None:
    """Atualiza o gauge de modo simulado (no-op se desabilitado)."""
    if _metrics is None:
        return
    _metrics["dry_run"].set(1 if dry_run else 0)


def record_cycle_ok(duration_seconds: float) -> None:
    """Registra um ciclo concluído com sucesso (no-op se desabilitado)."""
    if _metrics is None:
        return
    _metrics["cycles_total"].labels(result="ok").inc()
    _metrics["cycle_duration"].observe(duration_seconds)
    _metrics["last_cycle_timestamp"].set(now_ms() / 1000)


def record_cycle_error(duration_seconds: float) -> None:
    """Registra um ciclo que terminou em exceção (no-op se desabilitado)."""
    if _metrics is None:
        return
    _metrics["cycles_total"].labels(result="error").inc()
    _metrics["cycle_duration"].observe(duration_seconds)
    _metrics["last_cycle_timestamp"].set(now_ms() / 1000)


def set_market(current_price: float, predicted_price: float, signal: str) -> None:
    """Atualiza preço atual, previsto e sinal (no-op se desabilitado)."""
    if _metrics is None:
        return
    _metrics["current_price"].set(current_price)
    _metrics["predicted_price"].set(predicted_price)
    _metrics["signal"].set(SIGNAL_VALUES.get(signal, 0))


def set_position(is_open: bool) -> None:
    """Atualiza o estado da posição (no-op se desabilitado)."""
    if _metrics is None:
        return
    _metrics["position_open"].set(1 if is_open else 0)


def set_pipeline(pending: int, cache_hits: int, cache_misses: int) -> None:
    """Atualiza fila pendente e contadores do cache (no-op se desabilitado).

    ``cache_hits``/``cache_misses`` são os totais acumulados do
    ``CandleCache`` — os Counters do Prometheus só andam para frente,
    então aqui só é somado o delta desde a última chamada.
    """
    global _cache_hits_seen, _cache_misses_seen
    if _metrics is None:
        return
    _metrics["queue_pending"].set(pending)
    if cache_hits > _cache_hits_seen:
        _metrics["cache_hits_total"].inc(cache_hits - _cache_hits_seen)
        _cache_hits_seen = cache_hits
    if cache_misses > _cache_misses_seen:
        _metrics["cache_misses_total"].inc(cache_misses - _cache_misses_seen)
        _cache_misses_seen = cache_misses
