"""Testes da disciplina de tempo (time_utils.py) — só biblioteca padrão.

Roda com:  python -m pytest tests/test_time_utils.py -v
"""

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from time_utils import (
    exchange_timestamp_to_ms,
    format_utc_iso,
    from_epoch_ms,
    is_expired,
    now_ms,
    to_epoch_ms,
    utc_now,
)


class TestNowMs:
    def test_now_ms_e_ms_utc_plausivel(self):
        ms = now_ms()
        assert isinstance(ms, int)
        # 2026-12-05 em ms UTC ≈ 1.765e12; faixa larga para não ser frágil.
        assert 1_700_000_000_000 < ms < 1_900_000_000_000

    def test_utc_now_tem_tzinfo_utc(self):
        assert utc_now().tzinfo is timezone.utc


class TestRoundTrip:
    def test_to_e_from_epoch_ms(self):
        moment = datetime(2026, 12, 5, 12, 30, 0, tzinfo=timezone.utc)
        ms = to_epoch_ms(moment)
        assert ms == 1_796_473_800_000
        assert from_epoch_ms(ms) == moment

    def test_to_epoch_ms_rejeita_naive(self):
        with pytest.raises(ValueError, match="naive"):
            to_epoch_ms(datetime(2026, 12, 5, 12, 30, 0))

    def test_from_epoch_ms_rejeita_segundos(self):
        # 1_796_473_800 são SEGUNDOS — fora da faixa de ms, deve falhar.
        with pytest.raises(ValueError, match="fora da faixa"):
            from_epoch_ms(1_796_473_800)

    def test_from_epoch_ms_rejeita_nao_int(self):
        with pytest.raises(ValueError, match="deve ser int"):
            from_epoch_ms("1796473800000")

    def test_format_utc_iso(self):
        assert format_utc_iso(1_796_473_800_000) == "2026-12-05T12:30:00.000Z"
        assert format_utc_iso(1_796_473_800_123) == "2026-12-05T12:30:00.123Z"


class TestExchangeTimestamp:
    def test_aceita_int_ms(self):
        assert exchange_timestamp_to_ms(1_796_473_800_000) == 1_796_473_800_000

    def test_aceita_string_numerica(self):
        assert exchange_timestamp_to_ms("1796473800000") == 1_796_473_800_000

    def test_rejeita_segundos(self):
        with pytest.raises(ValueError, match="SEGUNDOS"):
            exchange_timestamp_to_ms(1_796_473_800)

    def test_rejeita_lixo(self):
        with pytest.raises(ValueError, match="inválido"):
            exchange_timestamp_to_ms("não-é-timestamp")

    def test_rejeita_fora_da_faixa(self):
        # 5_000_000_000_000 ms = ano 2128: acima de 1e12 (não é segundos),
        # mas fora da faixa plausível (2010–2100).
        with pytest.raises(ValueError, match="fora da faixa"):
            exchange_timestamp_to_ms(5_000_000_000_000)


class TestIsExpired:
    def test_nao_expirado_dentro_do_ttl(self):
        assert is_expired(1_000_000, ttl_seconds=60, now=1_030_000) is False

    def test_expirado_no_limite_do_ttl(self):
        assert is_expired(1_000_000, ttl_seconds=60, now=1_060_000) is True

    def test_expirado_depois_do_ttl(self):
        assert is_expired(1_000_000, ttl_seconds=60, now=2_000_000) is True
