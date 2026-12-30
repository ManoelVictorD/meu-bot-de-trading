"""Alvo de fuzzing A46: validação de timestamps vindos da exchange.

Todo timestamp do bot é ms UTC (ver time_utils.py): a Binance/CCXT
devolve os candles com timestamp em ms, e um valor em segundos (ou lixo)
deslocaria a janela de features em 1000x. O alvo alimenta
`exchange_timestamp_to_ms`, `from_epoch_ms` e `format_utc_iso` com bytes
arbitrários (como int e como string).

Exceção documentada (única aceita): ValueError — timestamp inválido, em
segundos ou fora da faixa plausível (2010–2100).
Qualquer outra exceção é um crash e falha o fuzzing.
"""

import os
import sys

import atheris

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from time_utils import exchange_timestamp_to_ms, format_utc_iso, from_epoch_ms  # noqa: E402


def TestOneInput(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")
    n = int.from_bytes(data[:8], "big")
    for value in (n, text, data):
        try:
            exchange_timestamp_to_ms(value)
        except ValueError:
            pass  # timestamp fora da faixa: recusa esperada do fuzz
    try:
        from_epoch_ms(n)
    except ValueError:
        pass  # ISO impossivel para o inteiro sorteado: recusa esperada  # epoch fora da faixa: recusa esperada do fuzz
    try:
        format_utc_iso(n)
    except ValueError:
        pass


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
