"""Testes do /metrics Prometheus (metrics.py) — só biblioteca padrão +
prometheus_client (dependência de runtime, fixada no requirements.txt).

Roda com:  python -m pytest tests/test_metrics.py -v

Os testes do caminho real usam ``pytest.importorskip``: sem o
``prometheus_client`` instalado eles são pulados (o caminho sem a
biblioteca — no-ops — é testado separadamente, sem depender dela).
"""

import http.client
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import metrics

pytest.importorskip("prometheus_client")


def _get_metrics_body(port: int) -> str:
    """Lê o corpo de /metrics via http.client (evita o B310 do Bandit,
    que sinaliza urllib.request.urlopen mesmo para 127.0.0.1)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/metrics")
    body = conn.getresponse().read().decode()
    conn.close()
    return body


@pytest.fixture(autouse=True)
def _reset_metrics():
    """Cada teste começa com o servidor parado e contadores zerados."""
    metrics._metrics = None
    metrics._cache_hits_seen = 0
    metrics._cache_misses_seen = 0
    yield
    metrics._metrics = None
    metrics._cache_hits_seen = 0
    metrics._cache_misses_seen = 0


class TestStartMetricsServer:
    def test_sobe_e_expoe_as_metricas(self):
        port = metrics.start_metrics_server(18081)
        assert port == 18081
        metrics.set_market(97050.0, 97100.0, "BUY")
        metrics.set_position(True)
        metrics.set_pipeline(pending=2, cache_hits=5, cache_misses=3)
        metrics.record_cycle_ok(0.42)
        body = _get_metrics_body(18081)
        assert "trading_bot_current_price_usd 97050.0" in body
        assert "trading_bot_predicted_price_usd 97100.0" in body
        assert "trading_bot_signal 1.0" in body  # BUY = 1
        assert "trading_bot_position_open 1.0" in body
        assert "trading_bot_queue_pending 2.0" in body
        assert "trading_bot_cache_hits_total 5.0" in body
        assert "trading_bot_cache_misses_total 3.0" in body
        assert 'trading_bot_cycles_total{result="ok"} 1.0' in body
        metrics.set_dry_run(True)
        body = _get_metrics_body(18081)
        assert "trading_bot_dry_run 1.0" in body
        metrics.set_dry_run(False)
        body = _get_metrics_body(18081)
        assert "trading_bot_dry_run 0.0" in body

    def test_segunda_chamada_e_idempotente(self):
        assert metrics.start_metrics_server(18082) == 18082
        assert metrics.start_metrics_server(18082) == 18082

    def test_porta_ocupada_retorna_none_e_nao_derruba_o_bot(self):
        assert metrics.start_metrics_server(18083) == 18083
        # O registro global já existe: a segunda subida na mesma porta
        # usa o servidor ativo (idempotente). Para simular porta ocupada
        # por OUTRO processo, resetamos o estado e tentamos de novo.
        metrics._metrics = None
        assert metrics.start_metrics_server(18083) is None
        # Sem métricas ativas, as atualizações viram no-ops.
        metrics.set_market(1.0, 2.0, "BUY")
        metrics.record_cycle_ok(0.1)

    def test_record_cycle_error_conta_erros(self):
        metrics.start_metrics_server(18084)
        metrics.record_cycle_error(0.5)
        body = _get_metrics_body(18084)
        assert 'trading_bot_cycles_total{result="error"} 1.0' in body

    def test_sinal_hold_e_sell(self):
        metrics.start_metrics_server(18085)
        metrics.set_market(97050.0, 97000.0, "HOLD")
        body = _get_metrics_body(18085)
        assert "trading_bot_signal 0.0" in body
        metrics.set_market(97050.0, 96900.0, "SELL")
        body = _get_metrics_body(18085)
        assert "trading_bot_signal -1.0" in body

    def test_set_pipeline_soma_so_o_delta(self):
        metrics.start_metrics_server(18086)
        metrics.set_pipeline(pending=0, cache_hits=5, cache_misses=3)
        metrics.set_pipeline(pending=0, cache_hits=7, cache_misses=3)
        body = _get_metrics_body(18086)
        assert "trading_bot_cache_hits_total 7.0" in body
        assert "trading_bot_cache_misses_total 3.0" in body


class TestDisabledNoops:
    def test_atualizacoes_sem_servidor_sao_noops(self):
        # Sem start_metrics_server, nada é criado e nada explode.
        assert metrics._metrics is None
        metrics.set_market(1.0, 2.0, "BUY")
        metrics.set_position(True)
        metrics.set_pipeline(pending=1, cache_hits=1, cache_misses=1)
        metrics.record_cycle_ok(0.1)
        metrics.record_cycle_error(0.1)
        metrics.set_dry_run(True)
        assert metrics._metrics is None
