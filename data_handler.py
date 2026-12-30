"""Busca de dados históricos e preparação de entrada para o modelo LSTM.

Compatibilidade com o modelo treinado (não alterar sem retreinar):
- O modelo ``lstm_model_advanced.h5`` foi treinado com EXATAMENTE 3 features,
  nesta ordem: ``[close, atr, ema_20]``. A primeira camada LSTM do arquivo
  salvo tem kernel de shape (3, 256), o que comprova 3 features de entrada.
  Versões anteriores deste arquivo alimentavam apenas [close, atr] (2
  features) — o que quebraria ``model.predict`` com erro de shape.
- O ATR aqui é a média móvel do range (high - low). Não é o ATR "clássico"
  de Wilder (que usa o fechamento anterior). A definição foi mantida
  deliberadamente idêntica à do treinamento: mudar a definição das features
  sem retreinar o modelo degradaria as previsões. Se um dia o ATR for
  corrigido para a definição clássica, o modelo DEVE ser retreinado
  (ver ``train.py``).
- O scaler (MinMaxScaler) é ajustado apenas nas ÚLTIMAS ``lookback``
  linhas a cada inferência (``df.tail(lookback)``) — exatamente como o
  treino ajusta um scaler por janela de 90 candles em ``train.py``.
  Ajustar o scaler no histórico inteiro antes de recortar criaria uma
  divergência treino/inferência (train/serve skew). A inversão usa um
  array dummy com a previsão na coluna do preço (coluna 0).
- Tempo (ver ``time_utils``): todo timestamp é UTC em milissegundos.
  A coluna ``timestamp`` do DataFrame é tz-aware (UTC); timestamps da
  exchange são validados como ms antes de qualquer uso.
"""

from __future__ import annotations

import logging
from typing import Optional

import ccxt
import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler

from time_utils import exchange_timestamp_to_ms

logger = logging.getLogger("trading_bot.data")

# Features na ordem exata esperada pelo modelo treinado. NÃO reordenar.
FEATURE_COLUMNS = ["close", "atr", "ema_20"]
N_FEATURES = len(FEATURE_COLUMNS)


def validar_esquema_features(df: pd.DataFrame, minimo_linhas: int) -> None:
    """Esquema dos dados de treino e de servico (ESP-21, 2026-12-30).

    Exige as tres colunas do modelo, na leitura numerica e finita, com
    linhas bastantes para a janela. Candle com NaN, infinito ou texto
    nunca vira janela silenciosa: levanta ValueError nomeado, porque
    previsao sobre dado quebrado pode virar ordem com dinheiro real.
    """
    faltando = [c for c in FEATURE_COLUMNS if c not in df.columns]
    if faltando:
        raise ValueError(f"Esquema de features sem as colunas {faltando}.")
    if len(df) < minimo_linhas:
        raise ValueError(
            f"Esquema de features com {len(df)} linhas, minimo {minimo_linhas}."
        )
    valores = df[FEATURE_COLUMNS].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(valores).all():
        raise ValueError("Esquema de features com valor nao numerico ou nao finito.")


def validar_previsao(predicao) -> float:
    """Valida a resposta do modelo servido: um unico numero finito."""
    arr = np.asarray(predicao, dtype=float)
    if arr.shape != (1, 1) or not np.isfinite(arr).all():
        raise ValueError(f"Previsao fora do esquema (1, 1) finito: shape {arr.shape}.")
    return float(arr[0, 0])


def _public_exchange() -> ccxt.binance:
    """Cliente público (sem chaves) apenas para dados de mercado."""
    # Timeout explícito de 10 s (camada adicional 2026-12-06 — igual
    # ao get_binance_conn): padrão do CCXT, agora declarado.
    return ccxt.binance({"enableRateLimit": True, "timeout": 10000})


def ohlcv_to_dataframe(
    ohlcv: list[list[float]],
    lookback: int,
    ema_period: int,
    volatility_lookback: int,
) -> Optional[pd.DataFrame]:
    """Constrói o DataFrame com indicadores a partir das linhas OHLCV brutas.

    Única fonte da conversão OHLCV → DataFrame: usada tanto por
    ``fetch_historical_data`` (busca direta) quanto pelo caminho com
    cache-aside/fila (``pipeline``), para que um candle cacheado passe
    exatamente pela mesma construção de features que um candle fresco.
    Cada timestamp é validado como ms UTC (ver ``time_utils``) e a coluna
    ``timestamp`` do DataFrame é tz-aware (UTC) — nunca naive.
    Retorna None se os dados forem insuficientes após a limpeza.
    """
    if not ohlcv:
        logger.error("Nenhum candle recebido para montar o DataFrame.")
        return None

    df = pd.DataFrame(
        ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"]
    )
    df["timestamp"] = pd.to_datetime(
        [exchange_timestamp_to_ms(int(ts)) for ts in df["timestamp"]],
        unit="ms",
        utc=True,
    )

    # Indicadores (definições idênticas às do treinamento — ver docstring).
    df["range"] = df["high"] - df["low"]
    df["atr"] = df["range"].rolling(window=volatility_lookback, min_periods=1).mean()
    df["ema_20"] = df["close"].ewm(span=ema_period, adjust=False).mean()

    df = df.dropna()
    if len(df) < lookback:
        logger.error(
            "Dados insuficientes: %d candles após limpeza, necessário %d.",
            len(df),
            lookback,
        )
        return None
    return df


def fetch_historical_data(
    symbol: str,
    timeframe: str,
    lookback: int,
    ema_period: int,
    volatility_lookback: int,
    exchange: Optional[ccxt.binance] = None,
    limit: Optional[int] = None,
) -> Optional[pd.DataFrame]:
    """Busca candles e calcula indicadores. Retorna DataFrame ou None.

    Args:
        exchange: conexão CCXT reutilizada quando fornecida (evita criar um
            cliente novo a cada chamada). Se None, usa um cliente público.
        limit: número de candles a buscar. Padrão: lookback + ema_period + 50
            (suficiente para inferência). Treinamento usa um valor maior.
    Retorna None se os dados forem insuficientes ou a busca falhar (sem
    retry: o chamador decide como reagir — em geral, tenta no próximo ciclo).
    """
    if limit is None:
        limit = lookback + ema_period + 50
    client = exchange if exchange is not None else _public_exchange()
    try:
        ohlcv = client.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
        logger.error("Erro ao buscar OHLCV de %s (%s): %s", symbol, timeframe, exc)
        return None

    if not ohlcv:
        logger.error("A exchange não retornou candles para %s (%s).", symbol, timeframe)
        return None

    return ohlcv_to_dataframe(ohlcv, lookback, ema_period, volatility_lookback)


def prepare_input_data(
    df: pd.DataFrame, lookback: int
) -> tuple[np.ndarray, MinMaxScaler]:
    """Prepara a janela de entrada do modelo: shape (1, lookback, 3).

    Features: [close, atr, ema_20], na ordem de FEATURE_COLUMNS.
    O scaler é ajustado APENAS nas últimas ``lookback`` linhas — o mesmo
    procedimento do treino (``train.py`` ajusta um scaler por janela de 90
    candles). Ajustar o scaler no DataFrame inteiro antes de recortar
    mudaria a distribuição vista pelo modelo (train/serve skew).
    Levanta ValueError se houver linhas insuficientes ou colunas ausentes.
    """
    validar_esquema_features(df.tail(lookback), lookback)
    window = df[FEATURE_COLUMNS].tail(lookback).values
    scaler = MinMaxScaler()
    scaled_window = scaler.fit_transform(window)
    x_input = scaled_window.reshape(1, lookback, N_FEATURES)
    return x_input, scaler


def inverse_transform_price(scaler: MinMaxScaler, scaled_price: float) -> float:
    """Desfaz a escala de um preço previsto (coluna 0 = close).

    O scaler foi ajustado sobre [close, atr, ema_20]; o valor previsto entra
    na coluna 0 e as demais colunas recebem 0 (são irrelevantes para o
    preço — apenas a coluna 0 é lida de volta).
    """
    dummy = np.zeros((1, N_FEATURES))
    dummy[0, 0] = scaled_price
    unscaled = scaler.inverse_transform(dummy)
    return float(unscaled[0, 0])


def build_training_dataset(
    df: pd.DataFrame, lookback: int, horizon: int = 1
) -> tuple[np.ndarray, np.ndarray]:
    """Monta janelas (X, y) para treinamento a partir do DataFrame completo.

    X: janelas de ``lookback`` candles com as 3 features.
    y: preço de fechamento ``horizon`` candle(s) à frente (valor bruto,
    sem escala — o scaler é aplicado pelo chamador, ver ``train.py``).
    """
    validar_esquema_features(df, lookback + horizon)
    values = df[FEATURE_COLUMNS].values
    closes = df["close"].values
    x_windows: list[np.ndarray] = []
    y_targets: list[float] = []
    for i in range(lookback, len(values) - horizon + 1):
        x_windows.append(values[i - lookback : i])
        y_targets.append(float(closes[i + horizon - 1]))
    if not x_windows:
        raise ValueError(
            f"Dados insuficientes para montar o dataset: {len(values)} linhas, "
            f"lookback={lookback}, horizon={horizon}."
        )
    return np.asarray(x_windows), np.asarray(y_targets)
