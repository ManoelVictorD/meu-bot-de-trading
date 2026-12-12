"""Testes da fila + cache-aside (pipeline.py) — só biblioteca padrão.

Roda com:  python -m pytest tests/test_pipeline.py -v

Os testes usam SQLite em memória (``:memory:``), sem tocar no disco e sem
rede — a fonte de candles é uma função falsa (``fetch_fn``).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from pipeline import (
    CandleCache,
    IngestionQueue,
    cache_key,
    connect_pipeline_db,
    snapshot_payload,
)

# Candles sintéticos: [timestamp_ms, open, high, low, close, volume].
OHLCV = [
    [1_796_473_800_000, 97000.0, 97100.0, 96900.0, 97050.0, 12.5],
    [1_796_473_800_001, 97050.0, 97200.0, 97000.0, 97150.0, 9.1],
]


@pytest.fixture
def conn():
    connection = connect_pipeline_db(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def cache(conn):
    return CandleCache(conn)


@pytest.fixture
def queue(conn):
    return IngestionQueue(conn)


class TestCacheKey:
    def test_chave_inclui_par_timeframe_limite(self):
        assert cache_key("BTC/USDT", "15m", 160) == "BTC/USDT|15m|160"
        assert cache_key("BTC/USDT", "15m", 160) != cache_key("BTC/USDT", "1h", 160)
        assert cache_key("BTC/USDT", "15m", 160) != cache_key("BTC/USDT", "15m", 200)


class TestCandleCache:
    def test_miss_retorna_none(self, cache):
        assert cache.get("BTC/USDT|15m|160", ttl_seconds=60) is None

    def test_put_e_get_dentro_do_ttl(self, cache):
        cache.put("BTC/USDT|15m|160", OHLCV, fetched_at_ms=1_000_000)
        assert cache.get("BTC/USDT|15m|160", ttl_seconds=60, now=1_030_000) == OHLCV

    def test_expirado_retorna_none(self, cache):
        cache.put("BTC/USDT|15m|160", OHLCV, fetched_at_ms=1_000_000)
        assert cache.get("BTC/USDT|15m|160", ttl_seconds=60, now=1_061_000) is None

    def test_get_or_fetch_busca_na_fonte_em_miss_e_grava(self, cache):
        chamadas = []

        def fetch_fn():
            chamadas.append(1)
            return [row[:] for row in OHLCV]

        result = cache.get_or_fetch("BTC/USDT|15m|160", fetch_fn, ttl_seconds=60)
        assert result == OHLCV
        assert len(chamadas) == 1
        # Segunda chamada: hit, a fonte não é chamada de novo.
        result2 = cache.get_or_fetch("BTC/USDT|15m|160", fetch_fn, ttl_seconds=60)
        assert result2 == OHLCV
        assert len(chamadas) == 1

    def test_get_or_fetch_nao_cacheia_falha(self, cache):
        def fetch_fn():
            raise RuntimeError("rede fora do ar")

        assert cache.get_or_fetch("BTC/USDT|15m|160", fetch_fn, ttl_seconds=60) is None
        # Nada foi gravado: o próximo get continua sendo miss.
        assert cache.get("BTC/USDT|15m|160", ttl_seconds=60) is None

    def test_get_or_fetch_nao_cacheia_vazio(self, cache):
        assert cache.get_or_fetch("BTC/USDT|15m|160", lambda: [], ttl_seconds=60) is None
        assert cache.get("BTC/USDT|15m|160", ttl_seconds=60) is None

    def test_contadores_de_hits_e_misses(self, cache):
        assert (cache.hits, cache.misses) == (0, 0)
        cache.get("BTC/USDT|15m|160", ttl_seconds=60)  # miss
        cache.put("BTC/USDT|15m|160", OHLCV, fetched_at_ms=1_000_000)
        cache.get("BTC/USDT|15m|160", ttl_seconds=60, now=1_030_000)  # hit
        cache.get("BTC/USDT|15m|160", ttl_seconds=60, now=1_061_000)  # expirado = miss
        assert (cache.hits, cache.misses) == (1, 2)

    def test_get_or_fetch_rejeita_timestamp_em_segundos(self, cache):
        def fetch_fn():
            return [[1_796_473_800, 1.0, 1.0, 1.0, 1.0, 1.0]]  # segundos, não ms

        with pytest.raises(ValueError, match="SEGUNDOS"):
            cache.get_or_fetch("BTC/USDT|15m|160", fetch_fn, ttl_seconds=60)


class TestIngestionQueue:
    def test_fila_vazia(self, queue):
        assert queue.pending_count() == 0
        assert queue.latest() is None
        assert queue.pop_latest() is None

    def test_enqueue_e_pop_latest(self, queue):
        payload = snapshot_payload("BTC/USDT", "15m", OHLCV, 1_796_473_800_000)
        row_id = queue.enqueue(payload)
        assert row_id == 1
        assert queue.pending_count() == 1
        assert queue.latest() == payload
        assert queue.pop_latest() == payload
        assert queue.pending_count() == 0
        assert queue.latest() is None

    def test_pop_latest_devolve_o_mais_recente_e_descarta_antigos(self, queue):
        old = snapshot_payload("BTC/USDT", "15m", OHLCV, 1_796_473_800_000)
        new = snapshot_payload("BTC/USDT", "15m", OHLCV, 1_796_473_860_000)
        queue.enqueue(old)
        queue.enqueue(new)
        assert queue.pending_count() == 2
        assert queue.pop_latest() == new
        # O antigo foi descartado junto (obsoleto para inferência).
        assert queue.pending_count() == 0

    def test_enqueue_rejeita_sem_fetched_at_ms(self, queue):
        with pytest.raises(ValueError, match="fetched_at_ms"):
            queue.enqueue({"symbol": "BTC/USDT", "ohlcv": OHLCV})

    def test_enqueue_rejeita_sem_candles(self, queue):
        with pytest.raises(ValueError, match="ohlcv vazio"):
            queue.enqueue(
                {"symbol": "BTC/USDT", "ohlcv": [], "fetched_at_ms": 1_796_473_800_000}
            )

    def test_purge_consumed_limpa_a_fila(self, queue):
        queue.enqueue(snapshot_payload("BTC/USDT", "15m", OHLCV, 1_796_473_800_000))
        queue.pop_latest()
        # pop_latest já purga os consumidos na mesma passada (A22 —
        # a fila não cresce para sempre); purge manual vira no-op.
        assert queue.purge_consumed() == 0

    def test_snapshot_sobrevive_a_reabertura(self, tmp_path):
        # Persistência é o ponto do SQLite: o snapshot enfileirado antes
        # de uma queda do processo continua lá depois.
        db_path = str(tmp_path / "pipeline.sqlite3")
        conn = connect_pipeline_db(db_path)
        q = IngestionQueue(conn)
        payload = snapshot_payload("BTC/USDT", "15m", OHLCV, 1_796_473_800_000)
        q.enqueue(payload)
        conn.close()
        conn2 = connect_pipeline_db(db_path)
        q2 = IngestionQueue(conn2)
        assert q2.pop_latest() == payload
        conn2.close()
