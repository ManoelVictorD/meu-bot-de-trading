"""Definição da rede LSTM e carregamento do modelo treinado.

Compatibilidade com o modelo registrado (não alterar sem retreinar):
- O modelo registrado no MLflow (``lstm-btc-usdt``, alias ``champion``)
  tem a seguinte arquitetura, verificada diretamente nos pesos salvos
  (Keras 3.9.2 / TensorFlow):
  ``Input(90, 3) -> LSTM(64, return_sequences=True) -> LSTM(64) -> Dense(32)
  -> Dense(1)``.
- Portanto: entrada = 90 candles x 3 features [close, atr, ema_20] e saída =
  1 valor (preço do próximo candle). Versões anteriores deste módulo usavam
  ``input_shape=(90, 2)`` e ``output_shape=5``, o que NÃO corresponde ao
  modelo salvo — essa função não conseguiria reproduzi-lo.
- A arquitetura é mantida EXATAMENTE como no modelo registrado: não há
  camadas de Dropout nem regularização aqui, porque qualquer mudança de
  arquitetura impediria o carregamento dos pesos salvos. Melhorias
  arquiteturais só entram em um novo treinamento (ver ``train.py``), que
  publica uma nova versão no registro do MLflow.
- O arquivo ``.h5`` NÃO é mais versionado no Git (removido em 2026-12-05,
  P1): o modelo vive no registro do MLflow; ``model_registry.load_model``
  carrega do registro, e este módulo mantém o carregamento por arquivo
  apenas como caminho legado (``MODEL_FILE`` apontando para um arquivo
  local existente). Ver ``docs/architecture.md`` §4.4.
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


def validate_model_shapes(model: tf.keras.Model) -> None:
    """Valida que um modelo (carregado de arquivo ou do MLflow) tem a
    arquitetura esperada: entrada (None, 90, 3), saída (None, 1).

    Levanta ValueError se as dimensões divergirem — isso evita falhas
    silenciosas de shape durante a previsão.
    """
    expected_input = (None, DEFAULT_INPUT_SHAPE[0], DEFAULT_INPUT_SHAPE[1])
    if tuple(model.input_shape) != expected_input:
        raise ValueError(
            f"Modelo incompatível: entrada esperada {expected_input}, "
            f"mas o modelo tem {tuple(model.input_shape)}. "
            "O modelo precisa ter 3 features [close, atr, ema_20]."
        )
    expected_output = (None, DEFAULT_OUTPUT_SHAPE)
    if tuple(model.output_shape) != expected_output:
        raise ValueError(
            f"Modelo incompatível: saída esperada {expected_output}, "
            f"mas o modelo tem {tuple(model.output_shape)}."
        )


def load_model(model_path: str) -> tf.keras.Model:
    """Carrega o modelo .h5/.keras de um arquivo e valida a arquitetura.

    Levanta FileNotFoundError com orientação se o arquivo não existir, e
    ValueError se as dimensões de entrada/saída divergirem do esperado.
    Para carregar do registro do MLflow, use ``model_registry.load_model``.

    Segurança (A21, passada 4): antes de desserializar, o config do
    artefato é inspecionado por ``model_safety.inspect_model_file`` —
    camada Lambda ou objeto customizado é rejeitado SEM carregar nada.
    O load usa ``safe_mode=True`` explícito (o default do Keras 3 só
    protege o formato .keras; o .h5 legado não é coberto por ele).
    """
    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Modelo não encontrado: {model_path}. "
            "Treine um novo modelo com `python train.py` (ele registra o "
            "modelo no MLflow local) ou verifique o caminho em MODEL_FILE "
            "no .env."
        )
    # Inspeção ANTES do load: um artefato adulterado com Lambda executaria
    # Python arbitrário na desserialização — o ValueError aqui impede isso.
    from model_safety import inspect_model_file

    inspect_model_file(model_path)

    # compile=False: para inferência não precisamos do estado do otimizador,
    # e isso evita erros de desserialização de otimizadores antigos.
    model = tf.keras.models.load_model(model_path, compile=False, safe_mode=True)

    validate_model_shapes(model)
    logger.info("Modelo carregado: %s (entrada %s, saída %s).", model_path, model.input_shape, model.output_shape)
    return model
