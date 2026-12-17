"""Fila + cache-aside desacoplando ingestão de candles e inferência.

Inspiração: system-design-primer (fila desacoplando produtor/consumidor;
cache-aside com TTL). Implementação deliberadamente leve e sem dependências
novas: só a biblioteca padrão (``sqlite3`` + ``json``). Nada de Redis,
Kafka ou RabbitMQ — um bot de um par, um ciclo por minuto, não precisa de
um broker; o aviso contra sobre-engenharia do awesome-scalability vale
aqui (nada de CQRS/event sourcing num repo pequeno).

Desenho (ver docs/architecture.md §3.10 e §4.7):

    Binance ──► [ingestão: fetch_ohlcv_cached] ──► IngestionQueue ──► [inferência]
                      ▲  (cache-aside, TTL)              │  (SQLite, FIFO)
                      │                                  ▼
                CandleCache (SQLite)              pop_latest() → DataFrame
                                                       → LSTM → sinal

- **Cache-aside** (``CandleCache``): a ingestão consulta o cache por
  ``symbol|timeframe|limit``; só vai à rede em miss ou TTL expirado.
  O valor guardado são as linhas OHLCV brutas (JSON), nunca o DataFrame
  com indicadores — os indicadores são recalculados a cada consumo, para
  não haver divergência entre o que foi cacheado e a definição atual de
  features (ver ``data_handler.ohlcv_to_dataframe``).
- **Fila** (``IngestionQueue``): a ingestão enfileira um snapshot
  ``{symbol, timeframe, fetched_at_ms, ohlcv}``; a inferência consome o
  snapshot MAIS RECENTE pendente e descarta os mais antigos (para
  inferência só o candle mais fresco importa; snapshots antigos são
  obsoletos por construção). A fila é persistida em SQLite: se o processo
  cair entre o ``enqueue`` e o ``pop_latest``, o snapshot continua
  pendente e é consumido na próxima execução.
- **Um só arquivo SQLite, uma só conexão**: ``connect_pipeline_db``
  abre a conexão; ``CandleCache`` e ``IngestionQueue`` recebem a conexão
  (não abrem a sua própria) para não haver lock entre escritores.
  O caminho vem de ``PIPELINE_DB_PATH`` (padrão ``pipeline.sqlite3``)
  e o arquivo está no ``.gitignore`` — é estado local, nunca commitado.
- **Tempo**: todos os carimbos são ms UTC (ver ``time_utils``).
  ``fetched_at_ms`` é a hora em que a ingestão recebeu os candles.

Evolução futura (documentada, não implementada): o produtor pode virar
uma thread (ou processo) separada que enfileira a cada
``POLL_INTERVAL_SECONDS``, e a inferência consumir em seu próprio ritmo —
a interface (``enqueue``/``pop_latest``) já é a fronteira entre os dois
lados, então a mudança é só de quem chama, não do contrato.

Este módulo só usa a biblioteca padrão, para que os testes rodem sem
TensorFlow ou CCXT (ver ``tests/test_pipeline.py``).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any, Callable, Optional

from time_utils import exchange_timestamp_to_ms, is_expired, now_ms

logger = logging.getLogger("trading_bot.pipeline")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS candle_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ingestion_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT NOT NULL,
    enqueued_at_ms INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
);
CREATE INDEX IF NOT EXISTS idx_ingestion_queue_status_id
    ON ingestion_queue (status, id);
"""


def connect_pipeline_db(path: str) -> sqlite3.Connection:
    """Abre (criando se preciso) o SQLite da fila + cache e cria o schema."""
    conn = sqlite3.connect(path)
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def cache_key(symbol: str, timeframe: str, limit: int) -> str:
    """Chave do cache-aside: par + timeframe + quantidade de candles."""
    return f"{symbol}|{timeframe}|{limit}"


def snapshot_payload(
    symbol: str, timeframe: str, ohlcv: list[list[Any]], fetched_at_ms: int
) -> dict[str, Any]:
    """Monta o snapshot enfileirado pela ingestão (JSON-serializável)."""
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "fetched_at_ms": fetched_at_ms,
        "ohlcv": ohlcv,
    }


class CandleCache:
    """Cache-aside de candles brutos (OHLCV) com TTL, persistido em SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        # Contadores acumulados de hits/misses, lidos por ``metrics.py``
        # (``set_pipeline``) para o ``/metrics`` — só contagem, sem
        # efeito no comportamento do cache.
        self.hits = 0
        self.misses = 0

    def get(
        self, key: str, ttl_seconds: float, now: int | None = None
    ) -> Optional[list[list[Any]]]:
        """Retorna as linhas OHLCV cacheadas, ou None em miss/expirado."""
        row = self._conn.execute(
            "SELECT payload, fetched_at_ms FROM candle_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
        if row is None:
            self.misses += 1
            return None
        payload, fetched_at_ms = row
        current = now if now is not None else now_ms()
        if not isinstance(fetched_at_ms, int) or fetched_at_ms > current + 60_000:
            # Carimbo no futuro (relógio/adulteração): hit eterno nunca —
            # invalida a entrada e trata como miss (A10/A22).
            self._conn.execute(
                "DELETE FROM candle_cache WHERE cache_key = ?", (key,)
            )
            self._conn.commit()
            self.misses += 1
            return None
        if is_expired(fetched_at_ms, ttl_seconds, now=now):
            logger.debug("Cache expirado para %s (TTL %.0fs).", key, ttl_seconds)
            self.misses += 1
            return None
        try:
            dados = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            # Cache corrompido se invalida sozinho em vez de quebrar
            # toda leitura para sempre (A10/A22).
            self._conn.execute(
                "DELETE FROM candle_cache WHERE cache_key = ?", (key,)
            )
            self._conn.commit()
            self.misses += 1
            return None
        logger.debug("Cache hit para %s.", key)
        self.hits += 1
        return dados

    def put(
        self, key: str, ohlcv: list[list[Any]], fetched_at_ms: int | None = None
    ) -> None:
        """Grava (ou substitui) as linhas OHLCV de uma chave."""
        self._conn.execute(
            "INSERT OR REPLACE INTO candle_cache (cache_key, payload, fetched_at_ms)"
            " VALUES (?, ?, ?)",
            (key, json.dumps(ohlcv), fetched_at_ms if fetched_at_ms is not None else now_ms()),
        )
        self._conn.commit()

    def get_or_fetch(
        self,
        key: str,
        fetch_fn: Callable[[], Optional[list[list[Any]]]],
        ttl_seconds: float,
    ) -> Optional[list[list[Any]]]:
        """Cache-aside: hit dentro do TTL, senão ``fetch_fn()`` + grava.

        ``fetch_fn`` devolve as linhas OHLCV brutas ou None em falha (nada
        é cacheado em falha — um miss continua sendo um miss). Cada linha
        tem o timestamp validado como ms UTC antes de ser guardada.
        """
        cached = self.get(key, ttl_seconds)
        if cached is not None:
            return cached
        try:
            fresh = fetch_fn()
        except Exception as exc:  # noqa: BLE001 - falha de rede não pode derrubar o ciclo
            logger.warning("Falha ao buscar candles para %s: %s", key, exc)
            return None
        if not fresh:
            logger.warning("A fonte não retornou candles para %s.", key)
            return None
        # Forma validada antes do acesso (linha vazia/curta não vira
        # IndexError); timestamp inválido continua levantando ValueError
        # claro da validação de ms — erro de fonte não é mascarado.
        for row in fresh:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                raise ValueError(
                    f"Candle sem forma válida para {key}: {row!r} "
                    "(esperado [timestamp_ms, open, high, low, close, volume])."
                )
        validated = [[exchange_timestamp_to_ms(row[0]), *row[1:]] for row in fresh]
        self.put(key, validated)
        return validated


class IngestionQueue:
    """Fila FIFO persistida (SQLite) entre ingestão e inferência.

    A inferência consome sempre o snapshot MAIS RECENTE pendente
    (``pop_latest``): snapshots mais antigos são marcados como consumidos
    junto — para previsão só o candle mais fresco importa.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def enqueue(self, payload: dict[str, Any]) -> int:
        """Enfileira um snapshot; retorna o id da linha. Valida o carimbo."""
        fetched_at_ms = payload.get("fetched_at_ms")
        if not isinstance(fetched_at_ms, int) or isinstance(fetched_at_ms, bool):
            raise ValueError(
                "Snapshot sem fetched_at_ms válido (ms UTC, int). Recebido: "
                f"{fetched_at_ms!r}."
            )
        if not payload.get("ohlcv"):
            raise ValueError("Snapshot sem candles (ohlcv vazio).")
        cursor = self._conn.execute(
            "INSERT INTO ingestion_queue (payload, enqueued_at_ms) VALUES (?, ?)",
            (json.dumps(payload), now_ms()),
        )
        self._conn.commit()
        assert cursor.lastrowid is not None
        return int(cursor.lastrowid)

    def pending_count(self) -> int:
        """Quantos snapshots aguardam consumo."""
        row = self._conn.execute(
            "SELECT COUNT(*) FROM ingestion_queue WHERE status = 'pending'"
        ).fetchone()
        return int(row[0])

    def latest(self) -> Optional[dict[str, Any]]:
        """Espia o snapshot pendente mais recente, sem consumi-lo."""
        row = self._conn.execute(
            "SELECT payload FROM ingestion_queue WHERE status = 'pending'"
            " ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return json.loads(row[0]) if row else None

    def pop_latest(self) -> Optional[dict[str, Any]]:
        """Consome o snapshot pendente mais recente (e descarta os antigos).

        Retorna None se a fila estiver vazia. Todos os pendentes são
        marcados como consumidos: só o mais recente é devolvido, os demais
        já estavam obsoletos.
        """
        snapshot = self.latest()
        if snapshot is None:
            return None
        self._conn.execute(
            "UPDATE ingestion_queue SET status = 'consumed' WHERE status = 'pending'"
        )
        self._conn.commit()
        # Manutenção na mesma passada: sem purge, a fila cresce ~1
        # snapshot/minuto para sempre (A22).
        self.purge_consumed()
        return snapshot

    def purge_consumed(self) -> int:
        """Remove linhas já consumidas; retorna quantas foram removidas."""
        cursor = self._conn.execute(
            "DELETE FROM ingestion_queue WHERE status = 'consumed'"
        )
        self._conn.commit()
        return int(cursor.rowcount)
