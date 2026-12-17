"""Disciplina de tempo do bot — REGRA DE CÓDIGO (ver docs/architecture.md §4.6).

Regra: **todo timestamp do bot é UTC, representado como milissegundos desde
a época Unix (``int``)**. Não existem datetimes "naive" (sem fuso horário)
neste projeto, nem timestamps em segundos, nem horário local.

Por quê (every-programmer-should-know — "falsidades que programadores
acreditam sobre tempo"): a Binance devolve candles com timestamp em
milissegundos UTC; o pandas, o SQLite e os logs do bot precisam concordar
sobre o que um número significa. Misturar segundos com milissegundos, ou
UTC com horário local, já produziu bugs silenciosos em bots de trading
(janela de features deslocada, cache que nunca expira, logs impossíveis de
correlacionar com as ordens da exchange). A regra é imposta aqui, num só
lugar, e todo o resto do código usa estas funções:

- ``now_ms()`` — instante atual, UTC, em ms (para carimbos, TTL e fila).
- ``utc_now()`` — instante atual como ``datetime`` com ``tzinfo=UTC``.
- ``to_epoch_ms(dt)`` / ``from_epoch_ms(ms)`` — conversão canônica
  (``to_epoch_ms`` rejeita datetime naive; ``from_epoch_ms`` sempre
  devolve datetime com ``tzinfo=UTC``).
- ``format_utc_iso(ms)`` — representação legível (ISO 8601 com ``Z``),
  só para logs e mensagens; nunca para armazenamento ou comparação.
- ``exchange_timestamp_to_ms(value)`` — normaliza o timestamp que vem da
  exchange (int de ms, ou string numérica) e valida que é plausível
  (entre 2010-01-01 e 2100-01-01); rejeita segundos por engano
  (valores < 1e12 seriam segundos ou datas anteriores a 2001).

Este módulo só usa a biblioteca padrão, para que os testes rodem sem
TensorFlow ou CCXT (ver ``tests/test_time_utils.py``).
"""

from __future__ import annotations

from datetime import datetime, timezone

# Limites de sanidade para um timestamp em milissegundos UTC:
# 2010-01-01T00:00:00Z .. 2100-01-01T00:00:00Z. Um valor fora desta faixa é
# quase certamente segundos (ex.: 1_700_000_000) ou lixo — falhar rápido
# é melhor do que treinar/inferir com a janela deslocada em 1000×.
_MIN_PLAUSIBLE_MS = 1_262_304_000_000  # 2010-01-01T00:00:00Z
_MAX_PLAUSIBLE_MS = 4_102_444_800_000  # 2100-01-01T00:00:00Z


def now_ms() -> int:
    """Instante atual em milissegundos UTC desde a época Unix."""
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def utc_now() -> datetime:
    """Instante atual como ``datetime`` com ``tzinfo=timezone.utc``."""
    return datetime.now(timezone.utc)


def to_epoch_ms(moment: datetime) -> int:
    """Converte um ``datetime`` para ms UTC desde a época.

    Rejeita datetimes naive (sem ``tzinfo``): um datetime sem fuso é
    ambíguo e não pode entrar no sistema. Quem chama deve localizar
    explicitamente (``replace(tzinfo=timezone.utc)`` só se souber que o
    valor já é UTC; caso contrário, converta a partir do fuso de origem).
    """
    if moment.tzinfo is None:
        raise ValueError(
            "Datetime naive não é permitido: todo timestamp deve ter "
            "tzinfo explícito (use timezone.utc). Recebido: "
            f"{moment!r}."
        )
    return int(moment.timestamp() * 1000)


def from_epoch_ms(epoch_ms: int) -> datetime:
    """Converte ms UTC desde a época para ``datetime`` com ``tzinfo=UTC``."""
    if not isinstance(epoch_ms, int) or isinstance(epoch_ms, bool):
        raise ValueError(f"epoch_ms deve ser int (ms UTC). Recebido: {epoch_ms!r}.")
    if not _MIN_PLAUSIBLE_MS <= epoch_ms <= _MAX_PLAUSIBLE_MS:
        raise ValueError(
            f"epoch_ms fora da faixa plausível (2010–2100): {epoch_ms}. "
            "Verifique se o valor está em milissegundos, não segundos."
        )
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)


def format_utc_iso(epoch_ms: int) -> str:
    """Representação ISO 8601 UTC (``...Z``) de um timestamp em ms.

    Só para logs e mensagens. Nunca use a string para armazenar, comparar
    ou ordenar — o valor canônico é sempre o ``int`` de ms.
    """
    return from_epoch_ms(epoch_ms).strftime("%Y-%m-%dT%H:%M:%S.") + f"{epoch_ms % 1000:03d}Z"


def exchange_timestamp_to_ms(value: object) -> int:
    """Normaliza o timestamp de um candle da exchange para ms UTC (int).

    Aceita ``int`` de ms (o formato da Binance/CCXT) ou string numérica.
    Rejeita valores que parecem segundos (``< 1e12``) ou fora da faixa
    plausível, com erro claro — em vez de deixar a janela de features
    deslocada silenciosamente.
    """
    if isinstance(value, bool) or (
        isinstance(value, float) and not value.is_integer()
    ):
        raise ValueError(f"Timestamp de candle inválido: {value!r}.")
    try:
        epoch_ms = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Timestamp de candle inválido: {value!r}.") from exc
    if epoch_ms < 1_000_000_000_000:
        raise ValueError(
            f"Timestamp {epoch_ms} parece estar em SEGUNDOS, não "
            "milissegundos. A Binance/CCXT devolve ms — verifique a fonte."
        )
    if not _MIN_PLAUSIBLE_MS <= epoch_ms <= _MAX_PLAUSIBLE_MS:
        raise ValueError(
            f"Timestamp {epoch_ms} fora da faixa plausível (2010–2100). "
            "Verifique a fonte dos dados."
        )
    return epoch_ms


def is_expired(fetched_at_ms: int, ttl_seconds: float, now: int | None = None) -> bool:
    """True se ``fetched_at_ms`` + TTL já passou (comparação em ms UTC)."""
    current = now if now is not None else now_ms()
    return (current - fetched_at_ms) >= int(ttl_seconds * 1000)
