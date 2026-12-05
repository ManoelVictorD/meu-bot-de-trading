"""Retreina o modelo LSTM e regera o arquivo ``lstm_model_advanced.h5``.

Uso:
    python train.py [--epochs 50] [--limit 1500] [--output lstm_model_advanced.h5]

Como o treinamento espelha a inferência:
- Features idênticas, na mesma ordem: [close, atr, ema_20].
- Normalização POR JANELA (cada janela de 90 candles é escalada com um
  MinMaxScaler ajustado na própria janela), exatamente como o bot faz em
  produção: a inferência ajusta o scaler apenas nas últimas 90 linhas
  (``data_handler.prepare_input_data`` usa ``df.tail(lookback)`` antes do
  ``fit_transform``). Isso mantém a distribuição de treino igual à de
  inferência — um scaler global ajustado no histórico inteiro criaria
  uma divergência silenciosa.
- Divisão treino/validação cronológica (sem embaralhar): os 20% finais são
  a validação. Embaralhar séries temporais vazaria informação do futuro.
- EarlyStopping restaura os melhores pesos; o modelo salvo é o de menor
  perda de validação.

Atenção: rodar este script SOBRESCREVE o .h5 atual. Faça backup do modelo
em uso antes de retreinar, e valide o novo modelo em DRY_RUN antes de
operar com ele.
"""

from __future__ import annotations

import argparse
import logging
import os

import numpy as np
from sklearn.preprocessing import MinMaxScaler
from tensorflow import keras

from data_handler import build_training_dataset, fetch_historical_data
from model import DEFAULT_INPUT_SHAPE, build_lstm_model
from utils import get_env_int, get_env_str, setup_logging

logger = logging.getLogger("trading_bot.train")


def prepare_window_scaled_dataset(df, lookback: int):
    """Monta (X, y) com normalização por janela (ver docstring do módulo).

    As janelas brutas vêm de ``data_handler.build_training_dataset`` (uma
    única fonte para a lógica de janelas); aqui cada janela é escalada com
    um scaler ajustado na própria janela, e o alvo é o próximo fechamento
    escalado com esse mesmo scaler (coluna 0 = close).
    X: janelas escaladas, shape (n, lookback, 3).
    y: próximo fechamento, escalado com o scaler da própria janela.
    """
    x_windows, y_raw = build_training_dataset(df, lookback, horizon=1)
    x_list: list[np.ndarray] = []
    y_list: list[float] = []
    for window, close_next in zip(x_windows, y_raw):
        scaler = MinMaxScaler()
        x_list.append(scaler.fit_transform(window))
        # y escalado com o MESMO scaler da janela (coluna 0 = close).
        y_scaled = scaler.transform([[close_next, 0.0, 0.0]])[0, 0]
        y_list.append(float(y_scaled))
    return np.asarray(x_list), np.asarray(y_list)


def main() -> None:
    parser = argparse.ArgumentParser(description="Retreina o modelo LSTM do bot.")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--limit", type=int, default=1500, help="Candles para treino.")
    parser.add_argument(
        "--output",
        default=os.getenv("MODEL_FILE", "lstm_model_advanced.h5"),
        help="Arquivo .h5 de saída.",
    )
    args = parser.parse_args()

    setup_logging(get_env_str("LOG_LEVEL", "INFO"))
    lookback = get_env_int("FEATURE_LOOKBACK", 90)
    symbol = get_env_str("SYMBOL", "BTC/USDT")
    timeframe = get_env_str("TIMEFRAME", "15m")

    if os.path.exists(args.output):
        logger.warning(
            "O arquivo %s existe e será SOBRESCRITO. Faça backup antes de continuar.",
            args.output,
        )

    logger.info("Buscando %d candles de %s (%s)...", args.limit, symbol, timeframe)
    df = fetch_historical_data(symbol, timeframe, lookback, 20, 20, limit=args.limit)
    if df is None or len(df) < lookback + 100:
        raise SystemExit("Dados insuficientes para treinar o modelo.")

    x, y = prepare_window_scaled_dataset(df, lookback)
    logger.info("Dataset: X=%s, y=%s", x.shape, y.shape)

    split = int(len(x) * 0.8)
    x_train, x_val = x[:split], x[split:]
    y_train, y_val = y[:split], y[split:]

    model = build_lstm_model(input_shape=DEFAULT_INPUT_SHAPE, output_shape=1)
    model.summary(print_fn=logger.info)

    callbacks = [
        keras.callbacks.EarlyStopping(
            monitor="val_loss", patience=10, restore_best_weights=True
        ),
        keras.callbacks.ModelCheckpoint(
            args.output, monitor="val_loss", save_best_only=True
        ),
    ]
    history = model.fit(
        x_train,
        y_train,
        validation_data=(x_val, y_val),
        epochs=args.epochs,
        batch_size=args.batch_size,
        callbacks=callbacks,
        verbose=1,
    )

    best_val_loss = min(history.history["val_loss"])
    logger.info("Treino concluído. Melhor val_loss: %.6f", best_val_loss)
    logger.info("Modelo salvo em %s", args.output)
    logger.info(
        "Valide o novo modelo em DRY_RUN antes de operar com dinheiro real."
    )


if __name__ == "__main__":
    main()
