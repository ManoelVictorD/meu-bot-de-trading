"""Testes de model_safety — inspeção do artefato ANTES do load (A21).

Só biblioteca padrão (+ h5py sob demanda, que já vem com o TensorFlow).
Nenhum teste importa o TensorFlow nem toca em rede: os artefatos são
zips/HDF5 sintéticos montados em tmp_path.
"""

import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import model_safety


def _config_legitimo():
    return {
        "class_name": "Sequential",
        "config": {
            "layers": [
                {"class_name": "InputLayer",
                 "config": {"batch_shape": [None, 90, 3]}},
                {"class_name": "LSTM",
                 "config": {"units": 64, "return_sequences": True}},
                {"class_name": "LSTM", "config": {"units": 64}},
                {"class_name": "Dense", "config": {"units": 32}},
                {"class_name": "Dense", "config": {"units": 1}},
            ]
        },
    }


def _escrever_keras(tmp_path, nome, config):
    caminho = tmp_path / nome
    with zipfile.ZipFile(caminho, "w") as zf:
        zf.writestr("config.json", json.dumps(config))
        zf.writestr("metadata.json", "{}")
    return str(caminho)


def test_config_legitimo_passa():
    model_safety.inspect_model_config(_config_legitimo())


def test_lambda_rejeitado():
    config = _config_legitimo()
    config["config"]["layers"].append(
        {"class_name": "Lambda", "config": {"function": "lambda x: x"}})
    with pytest.raises(ValueError, match="Lambda"):
        model_safety.inspect_model_config(config)


def test_lambda_aninhado_rejeitado():
    # TimeDistributed(Lambda): a varredura é recursiva, o aninhamento
    # não esconde a camada perigosa.
    config = _config_legitimo()
    config["config"]["layers"].append({
        "class_name": "TimeDistributed",
        "config": {"layer": {"class_name": "Lambda",
                             "config": {"function": "lambda x: x"}}},
    })
    with pytest.raises(ValueError, match="Lambda"):
        model_safety.inspect_model_config(config)


def test_objeto_customizado_rejeitado():
    config = _config_legitimo()
    config["config"]["layers"].append({"class_name": "MinhaCamadaEsperta"})
    with pytest.raises(ValueError, match="allowlist"):
        model_safety.inspect_model_config(config)


def test_topo_desconhecido_rejeitado():
    with pytest.raises(ValueError, match="Topo"):
        model_safety.inspect_model_config({"class_name": "SubclassedModel",
                                           "config": {}})


def test_config_que_nao_e_dict_rejeitado():
    with pytest.raises(ValueError):
        model_safety.inspect_model_config(["Sequential"])


def test_keras_legitimo_inspecionado_do_arquivo(tmp_path):
    caminho = _escrever_keras(tmp_path, "modelo.keras", _config_legitimo())
    config = model_safety.inspect_model_file(caminho)
    assert config["class_name"] == "Sequential"


def test_keras_com_lambda_rejeitado_do_arquivo(tmp_path):
    config = _config_legitimo()
    config["config"]["layers"].append({"class_name": "Lambda"})
    caminho = _escrever_keras(tmp_path, "malicioso.keras", config)
    with pytest.raises(ValueError, match="Lambda"):
        model_safety.inspect_model_file(caminho)


def test_keras_sem_config_rejeitado(tmp_path):
    caminho = tmp_path / "sem-config.keras"
    with zipfile.ZipFile(caminho, "w") as zf:
        zf.writestr("metadata.json", "{}")
    with pytest.raises(ValueError, match="config.json"):
        model_safety.inspect_model_file(str(caminho))


def test_formato_desconhecido_rejeitado(tmp_path):
    caminho = tmp_path / "modelo.bin"
    caminho.write_bytes(b"nao-e-um-modelo")
    with pytest.raises(ValueError, match="Formato"):
        model_safety.inspect_model_file(str(caminho))


def test_arquivo_inexistente_e_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        model_safety.inspect_model_file(str(tmp_path / "nao-existe.keras"))


def test_h5_legitimo_inspecionado(tmp_path):
    h5py = pytest.importorskip("h5py")
    caminho = str(tmp_path / "modelo.h5")
    with h5py.File(caminho, "w") as fh:
        fh.attrs["model_config"] = json.dumps(_config_legitimo())
    config = model_safety.inspect_model_file(caminho)
    assert config["class_name"] == "Sequential"


def test_h5_com_lambda_rejeitado(tmp_path):
    h5py = pytest.importorskip("h5py")
    config = _config_legitimo()
    config["config"]["layers"].append({"class_name": "Lambda"})
    caminho = str(tmp_path / "malicioso.h5")
    with h5py.File(caminho, "w") as fh:
        fh.attrs["model_config"] = json.dumps(config)
    with pytest.raises(ValueError, match="Lambda"):
        model_safety.inspect_model_file(caminho)
