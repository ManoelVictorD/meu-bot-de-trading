"""Estratégia de trading e gestão de risco.

Regras:
- Sinal de entrada: compra apenas se a previsão estiver acima do preço atual
  E o preço atual estiver acima da EMA 20 (filtro de tendência).
- Dimensionamento de posição pelo RISCO: a quantidade é calculada a partir
  da distância até o stop loss — ``qty = (capital * risco) / (preço * stop%)``.
  A versão anterior calculava ``(capital * risco) / preço``, o que gerava
  ordens no valor do próprio risco (ex.: US$ 0,18 com capital de US$ 18),
  abaixo do valor mínimo da Binance (US$ 10) — toda ordem seria rejeitada.
- A quantidade é truncada (floor) para o passo de precisão do par: o
  ``amount_to_precision`` da exchange pode arredondar para cima e empurrar
  a perda máxima para acima do risco configurado; o floor garante que a
  perda realizada nunca exceda o risco pretendido.
- Saída: stop loss e take profit são verificados a cada ciclo (a versão
  anterior não tinha lógica de venda: o bot comprava uma vez e nunca mais
  operava, pois ``trade_active`` nunca voltava a False).
- Nenhuma função aqui acessa rede ou estado global: tudo é função pura,
  testável sem dependências externas (ver ``tests/test_strategy.py``).
"""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_FLOOR
from typing import Optional

# Precisão padrão de quantidade para BTC (passo 0,00001) quando a exchange
# não está disponível para informar a precisão real do par.
DEFAULT_AMOUNT_DECIMALS = 5

BUY = "BUY"
SELL = "SELL"
HOLD = "HOLD"


def get_signal(pred_price: float, current_price: float, ema_recent: float) -> str:
    """Sinal de entrada com filtro de tendência (EMA 20).

    BUY: previsão acima do preço atual e preço acima da EMA 20.
    SELL: previsão abaixo do preço atual e preço abaixo da EMA 20.
    Caso contrário: HOLD.

    Teste adversário (A21, 2026-12-07): preço não finito (NaN ou
    infinito — ex.: previsão corrompida do modelo) NUNCA vira sinal
    de operação. NaN já caía em HOLD por acidente (nenhuma comparação
    casa), mas +inf casava em BUY: a previsão infinita é maior que
    qualquer preço e o preço atual está acima da EMA. A barreira é
    explícita aqui, na função que decide comprar/vender — não no
    chamador, que não valida a saída do modelo.
    """
    if not (
        math.isfinite(pred_price)
        and math.isfinite(current_price)
        and math.isfinite(ema_recent)
    ):
        return HOLD
    if pred_price > current_price and current_price > ema_recent:
        return BUY
    if pred_price < current_price and current_price < ema_recent:
        return SELL
    return HOLD


def stop_loss_price(entry_price: float, stop_loss_pct: float) -> float:
    """Preço do stop loss (ex.: 1,5% abaixo da entrada)."""
    if not math.isfinite(entry_price):
        raise ValueError("Preço de entrada deve ser um número finito.")
    if entry_price <= 0:
        raise ValueError("Preço de entrada deve ser > 0.")
    if not 0 < stop_loss_pct < 1:
        raise ValueError("stop_loss_pct deve estar entre 0 e 1 (ex.: 0.015).")
    return entry_price * (1 - stop_loss_pct)


def take_profit_price(entry_price: float, take_profit_pct: float) -> float:
    """Preço do take profit (ex.: 3,0% acima da entrada)."""
    if not math.isfinite(entry_price):
        raise ValueError("Preço de entrada deve ser um número finito.")
    if entry_price <= 0:
        raise ValueError("Preço de entrada deve ser > 0.")
    if not 0 < take_profit_pct < 1:
        raise ValueError("take_profit_pct deve estar entre 0 e 1 (ex.: 0.03).")
    return entry_price * (1 + take_profit_pct)


def check_exit(
    current_price: float, entry_price: float, stop_loss_pct: float, take_profit_pct: float
) -> Optional[str]:
    """Verifica se uma posição aberta deve ser encerrada.

    Retorna 'STOP_LOSS' se o preço atingiu o stop, 'TAKE_PROFIT' se atingiu
    o alvo, ou None se a posição continua aberta.
    """
    if not math.isfinite(current_price) or current_price <= 0:
        # Preço corrompido (NaN/inf/<=0) nunca fecha nem mantém por
        # acidente: sem saída automática neste ciclo (A9/A10).
        return None
    stop = stop_loss_price(entry_price, stop_loss_pct)
    target = take_profit_price(entry_price, take_profit_pct)
    if current_price <= stop:
        return "STOP_LOSS"
    if current_price >= target:
        return "TAKE_PROFIT"
    return None


def calculate_quantity(
    capital_usd: float,
    risk_pct: float,
    current_price: float,
    stop_loss_pct: float = 0.015,
    exchange: Optional[object] = None,
    symbol: Optional[str] = None,
) -> float:
    """Calcula a quantidade a comprar com base no risco por operação.

    A perda máxima se o stop loss for atingido é exatamente
    ``capital * risk_pct``. Fórmula::

        qty = (capital * risk_pct) / (preço * stop_loss_pct)

    Args:
        capital_usd: capital total disponível em dólares.
        risk_pct: fração do capital arriscada por operação (ex.: 0.01 = 1%).
        current_price: preço atual do ativo.
        stop_loss_pct: distância do stop loss em fração (ex.: 0.015 = 1,5%).
        exchange: cliente CCXT (opcional). Quando fornecido, a quantidade é
            ajustada à precisão do par via ``amount_to_precision``.
        symbol: par negociado (ex.: 'BTC/USDT'), usado com ``exchange``.

    Levanta ValueError para entradas inválidas. Retorna 0.0 se a quantidade
    calculada for menor que a menor unidade negociável (nesse caso a ordem
    seria rejeitada pela exchange — o chamador deve registrar o motivo).
    """
    # Teste adversário (A21, 2026-12-07): NaN/inf vindos de .env
    # (``RISK_PCT=NaN`` passa pelo ``float()``) ou de preço corrompido
    # são rejeitados aqui com erro claro — antes, o ``math.floor``
    # levantava ValueError/OverflowError com mensagem críptica.
    for _nome, _valor in (
        ("capital_usd", capital_usd),
        ("risk_pct", risk_pct),
        ("current_price", current_price),
        ("stop_loss_pct", stop_loss_pct),
    ):
        if not math.isfinite(_valor):
            raise ValueError(f"{_nome} deve ser um número finito.")
    if capital_usd <= 0:
        raise ValueError("O capital deve ser > 0.")
    if not 0 < risk_pct < 1:
        raise ValueError("risk_pct deve estar entre 0 e 1 (ex.: 0.01).")
    if current_price <= 0:
        raise ValueError("O preço atual deve ser > 0.")
    if not 0 < stop_loss_pct < 1:
        raise ValueError("stop_loss_pct deve estar entre 0 e 1 (ex.: 0.015).")

    risk_amount = capital_usd * risk_pct
    raw_quantity = risk_amount / (current_price * stop_loss_pct)
    if not math.isfinite(raw_quantity):
        raise ValueError(
            "Quantidade calculada não é finita — capital/preço fora de "
            "faixa plausível; nenhuma ordem é enviada."
        )

    if exchange is not None and symbol:
        try:
            # amount_to_precision() pode ARREDONDAR PARA CIMA (ex.: 0,0066666
            # -> "0,00667"), o que empurraria a perda máxima para acima do
            # risco configurado. Por isso a quantidade bruta é truncada
            # (floor) para o passo de precisão do par ANTES de formatar:
            # o número de casas decimais é lido da própria saída de
            # amount_to_precision, e o floor é feito com Decimal para que
            # erro de ponto flutuante nunca derrube um passo a mais.
            precise_str = str(exchange.amount_to_precision(symbol, raw_quantity))  # type: ignore[attr-defined]
            # Decimal lê também notação científica ("6e-05" -> passo 1e-5);
            # contar casas pela string zerava a quantidade nesse caso.
            expoente = Decimal(precise_str).as_tuple().exponent
            decimals = max(0, -expoente) if isinstance(expoente, int) else 0
            step = Decimal(1).scaleb(-decimals)
            quantity = float(
                Decimal(str(raw_quantity)).quantize(step, rounding=ROUND_FLOOR)
            )
        except Exception:
            quantity = math.floor(raw_quantity * 10**DEFAULT_AMOUNT_DECIMALS) / 10**DEFAULT_AMOUNT_DECIMALS
    else:
        quantity = math.floor(raw_quantity * 10**DEFAULT_AMOUNT_DECIMALS) / 10**DEFAULT_AMOUNT_DECIMALS

    # Arredondamento para baixo pode zerar quantidades muito pequenas.
    return quantity if quantity > 0 else 0.0
