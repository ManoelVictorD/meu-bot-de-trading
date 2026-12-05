"""Definição da rede LSTM e carregamento do modelo treinado.

Compatibilidade com o artefato commitado (não alterar sem retreinar):
- O arquivo ``lstm_model_advanced.h5`` tem a seguinte arquitetura, verificada
  diretamente nos pesos salvos (Keras 3.9.2 / TensorFlow):
  ``Input(90, 3) -> LSTM(64, return_sequences=True) -> LSTM(64) -> Dense(32)
  -> Dense(1)``.
- Portanto: entrada = 90 candles x 3 features [close, atr, ema_20] e saída =
  1 valor (preço do próximo candle). Versões anteriores deste módulo usavam
  ``input_shape=(90, 2)`` e ``output_shape=5``, o que NÃO corresponde ao
  modelo salvo — essa função não conseguiria reproduzi-lo.
- A arquitetura é mantida EXATAMENTE como no artefato: não há camadas de
  Dropout nem regularização aqui, porque qualquer mudança de arquitetura
  impediria o carregamento dos pesos salvos. Melhorias arquiteturais só
  entram em um novo treinamento (ver ``train.py``), que gera um novo .h5.
"""

from __future__ import annotations

import logging
import os
from typing import Tuple

import tensorflow as tf

logger = logging.getLogger("trading_bot.model")

# Arquitetura do modelo salvo. Alterar exige retreinar e regerar o .h5.
DEFAULT_INPUT_SHAPE: Tuple[int, int] = (90, 3)  # (lookback, n_features)
DEFAULT_OUTPUT_SHAPE: int = 1  # preço do próximo candle


def build_lstm_model(
    input_shape: Tuple[int, int] = DEFAULT_INPUT_SHAPE,
    output_shape: int = DEFAULT_OUTPUT_SHAPE,
) -> tf.keras.Model:
    """Constrói a rede LSTM idêntica à do modelo treinado.

    Args:
        input_shape: (lookback, n_features) — (90, 3) no modelo atual.
        output_shape: número de valores previstos — 1 no modelo atual.
    """
    model = tf.keras.Sequential(
        [
            tf.keras.layers.LSTM(64, return_sequences=True, input_shape=input_shape),
            tf.keras.layers.LSTM(64),
            tf.keras.layers.Dense(32),
            tf.keras.layers.Dense(output_shape),
        ]
    )
    model.compile(optimizer="adam", loss="mean_squared_error")
    return model


def load_model(model_path: str) -> tf.keras.Model:
    """Carrega o modelo .h5 e valida que a arquitetura é a esperada.

    Levanta FileNotFoundError com orientação se o arquivo não existir, e
    ValueError se as dimensões de entrada/saída divergirem do esperado —
    isso evita falhas silenciosas de shape durante a previsão.
    """
    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Modelo não encontrado: {model_path}. "
            "Treine um novo modelo com `python train.py` ou verifique o "
            "caminho em MODEL_FILE no .env."
        )
    # compile=False: para inferência não precisamos do estado do otimizador,
    # e isso evita erros de desserialização de otimizadores antigos.
    model = tf.keras.models.load_model(model_path, compile=False)

    expected_input = (None, DEFAULT_INPUT_SHAPE[0], DEFAULT_INPUT_SHAPE[1])
    if tuple(model.input_shape) != expected_input:
        raise ValueError(
            f"Modelo incompatível: entrada esperada {expected_input}, "
            f"mas o arquivo tem {tuple(model.input_shape)}. "
            "O modelo precisa ter 3 features [close, atr, ema_20]."
        )
    expected_output = (None, DEFAULT_OUTPUT_SHAPE)
    if tuple(model.output_shape) != expected_output:
        raise ValueError(
            f"Modelo incompatível: saída esperada {expected_output}, "
            f"mas o arquivo tem {tuple(model.output_shape)}."
        )
    logger.info("Modelo carregado: %s (entrada %s, saída %s).", model_path, model.input_shape, model.output_shape)
    return model
