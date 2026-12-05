"""Retreina o modelo LSTM e o publica no registro do MLflow.

Uso:
    python train.py [--epochs 50] [--limit 1500] [--output modelo.keras]

O que este script faz (fluxo MLflow, custo zero — tracking local em
SQLite (``mlflow.db``), artefatos em ``./mlruns``, nenhum servidor):
1. Busca candles, monta o dataset e treina a LSTM (mesma arquitetura e
   mesmas features da inferência — ver docstring de
   ``prepare_window_scaled_dataset``).
2. Avalia no conjunto de validação (20% finais, cronológico): registra
   ``val_loss`` (melhor época), ``val_mae`` e ``val_rmse`` — em unidades
   escaladas (0–1), pois cada janela tem seu próprio scaler; servem para
   comparar treinos entre si, não como erro em dólares.
3. Registra params, métricas e o modelo no experimento ``lstm-btc-usdt``
   e publica a versão no registro como ``lstm-btc-usdt``, apontando o
   alias ``champion`` para ela. O bot carrega o campeão com
   ``models:/lstm-btc-usdt@champion`` (ver ``model_registry``).
4. Opcional: ``--output`` exporta também uma cópia local do modelo
   (formato Keras nativo ``.keras``) — só para backup/inspeção; o arquivo
   NÃO deve ser commitado (``*.keras`` está no ``.gitignore``).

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
- EarlyStopping restaura os melhores pesos; o modelo registrado é o de
  menor perda de validação.

Atenção: retreinar e registrar SUBSTITUI o ``champion`` — o bot passa a
carregar o novo modelo na próxima inicialização. Valide o novo modelo em
DRY_RUN antes de operar com ele.
"""

from __future__ import annotations

import argparse
import logging
import os

import mlflow
import numpy as np
from sklearn.preprocessing import MinMaxScaler
from tensorflow import keras

from data_handler import build_training_dataset, fetch_historical_data
from model import DEFAULT_INPUT_SHAPE, build_lstm_model
from model_registry import (
    DEFAULT_CHAMPION_ALIAS,
    get_experiment_name,
    get_model_name,
    register_trained_model,
)
from time_utils import format_utc_iso, now_ms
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


def evaluate_model(model, x_val, y_val) -> dict[str, float]:
    """Avalia o modelo no conjunto de validação (unidades escaladas 0–1).

    Retorna val_mae e val_rmse do conjunto de validação. O val_loss (MSE)
    já vem do histórico do treino; aqui ele é recalculado junto para o
    registro ficar autocontido.
    """
    predictions = model.predict(x_val, verbose=0).reshape(-1)
    errors = predictions - y_val
    return {
        "val_mae": float(np.mean(np.abs(errors))),
        "val_rmse": float(np.sqrt(np.mean(errors**2))),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Retreina o modelo LSTM do bot.")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--limit", type=int, default=1500, help="Candles para treino.")
    parser.add_argument(
        "--output",
        default=None,
        help="Exportação local opcional do modelo treinado (formato .keras). "
        "O modelo registrado no MLflow é a fonte oficial; este arquivo é "
        "só backup/inspeção e NÃO deve ser commitado.",
    )
    args = parser.parse_args()

    setup_logging(get_env_str("LOG_LEVEL", "INFO"))
    lookback = get_env_int("FEATURE_LOOKBACK", 90)
    symbol = get_env_str("SYMBOL", "BTC/USDT")
    timeframe = get_env_str("TIMEFRAME", "15m")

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

    mlflow.set_experiment(get_experiment_name())
    run_name = (
        f"train-{symbol.replace('/', '')}-{timeframe}-"
        f"{format_utc_iso(now_ms()).replace(':', '').replace('-', '')}"
    )
    with mlflow.start_run(run_name=run_name) as run:
        callbacks = [
            keras.callbacks.EarlyStopping(
                monitor="val_loss", patience=10, restore_best_weights=True
            )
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
        metrics = {"val_loss": float(best_val_loss)}
        metrics.update(evaluate_model(model, x_val, y_val))
        logger.info(
            "Treino concluído. Melhor val_loss: %.6f | val_mae: %.6f | "
            "val_rmse: %.6f (unidades escaladas).",
            metrics["val_loss"],
            metrics["val_mae"],
            metrics["val_rmse"],
        )

        params = {
            "epochs": args.epochs,
            "batch_size": args.batch_size,
            "limit": args.limit,
            "lookback": lookback,
            "symbol": symbol,
            "timeframe": timeframe,
            "features": "close,atr,ema_20",
            "architecture": "lstm64(return_sequences)-lstm64-dense32-dense1",
            "validation": "cronologica-80/20-sem-embaralhar",
        }
        version = register_trained_model(model, run.info.run_id, params, metrics)
        logger.info(
            "Modelo %s versão %s registrado (alias '%s'). "
            "O bot carregará esta versão como champion na próxima "
            "inicialização.",
            get_model_name(),
            version,
            DEFAULT_CHAMPION_ALIAS,
        )

    if args.output:
        model.save(args.output)
        logger.info("Cópia local exportada em %s (não commitar).", args.output)
    logger.info("Valide o novo modelo em DRY_RUN antes de operar com dinheiro real.")


if __name__ == "__main__":
    main()
