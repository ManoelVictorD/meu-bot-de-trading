"""ESP-21 (2026-12-30): esquema dos dados de treino e de servico."""
import numpy as np
import pandas as pd
import pytest

from data_handler import (
    build_training_dataset,
    prepare_input_data,
    validar_esquema_features,
    validar_previsao,
)


def _df(linhas=95):
    base = np.arange(linhas, dtype=float)
    return pd.DataFrame({"close": 100 + base, "atr": 1 + base / 100, "ema_20": 99 + base})


def test_janela_valida_de_servico_e_de_treino():
    x, _scaler = prepare_input_data(_df(), 90)
    assert x.shape == (1, 90, 3)
    xt, yt = build_training_dataset(_df(), 90)
    assert xt.shape[1:] == (90, 3) and len(xt) == len(yt)


@pytest.mark.parametrize("mutacao", ["sem_coluna", "nan", "infinito", "texto", "curto"])
def test_desvio_de_esquema_recusado(mutacao):
    df = _df()
    if mutacao == "sem_coluna":
        df = df.drop(columns=["atr"])
    elif mutacao == "nan":
        df.loc[94, "close"] = np.nan
    elif mutacao == "infinito":
        df.loc[94, "ema_20"] = np.inf
    elif mutacao == "texto":
        df.loc[94, "atr"] = "quebrado"
    else:
        df = df.head(10)
    with pytest.raises(ValueError):
        validar_esquema_features(df.tail(90), 90)


def test_previsao_valida_e_desvios():
    assert validar_previsao(np.array([[0.42]])) == pytest.approx(0.42)
    for ruim in (np.array([[np.nan]]), np.array([[0.1, 0.2]]), np.array([])):
        with pytest.raises(ValueError):
            validar_previsao(ruim)
