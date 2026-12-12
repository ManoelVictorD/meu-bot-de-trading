"""Testes do registro do modelo (model_registry.py) — só biblioteca padrão.

Roda com:  python -m pytest tests/test_model_registry.py -v

O ``mlflow`` real NÃO é importado aqui: um módulo falso é injetado em
``sys.modules`` antes de importar ``model_registry`` (o import é
preguiçoso, dentro das funções). O mesmo vale para ``model`` (que
importaria o TensorFlow) — a validação de shapes é substituída por um
falso que registra as chamadas.
"""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import model_registry


class FakeTensorflow:
    """Falso de mlflow.tensorflow: registra load_model e devolve um modelo."""

    def __init__(self):
        self.loaded_uris = []
        self.logged_models = []

    def load_model(self, uri):
        self.loaded_uris.append(uri)
        return FakeModel()

    def log_model(self, model, name=None):
        self.logged_models.append((model, name))


class FakeModel:
    input_shape = (None, 90, 3)
    output_shape = (None, 1)


class FakeMlflowClient:
    def __init__(self):
        self.aliases = []

    def set_registered_model_alias(self, name, alias, version):
        self.aliases.append((name, alias, version))


class FakeMlflow:
    def __init__(self):
        self.tensorflow = FakeTensorflow()
        self.params = {}
        self.metrics = {}
        self.registered = []
        self.client = FakeMlflowClient()
        self.tracking_uri = None

    def set_tracking_uri(self, uri):
        self.tracking_uri = uri

    def log_params(self, params):
        self.params.update(params)

    def log_metrics(self, metrics):
        self.metrics.update(metrics)

    def register_model(self, uri, name):
        self.registered.append((uri, name))
        return types.SimpleNamespace(version=7)

    def MlflowClient(self):
        return self.client


@pytest.fixture
def fake_mlflow(monkeypatch, tmp_path):
    fake = FakeMlflow()
    # Artefato baixável com .keras inspecionável (caminho fail-closed A48:
    # sem .keras o load é recusado antes de desserializar).
    artefato = tmp_path / "artefato"
    artefato.mkdir()
    (artefato / "model.keras").write_bytes(b"fake-keras")
    artifacts = types.ModuleType("mlflow.artifacts")
    artifacts.download_artifacts = lambda uri: str(artefato)
    fake.artifacts = artifacts
    monkeypatch.setitem(sys.modules, "mlflow", fake)
    monkeypatch.setitem(sys.modules, "mlflow.artifacts", artifacts)
    return fake


@pytest.fixture
def fake_model_module(monkeypatch):
    validated = []
    module = types.ModuleType("model")

    def validate_model_shapes(model):
        validated.append(model)

    def load_model(path):
        return FakeModel()

    module.validate_model_shapes = validate_model_shapes
    module.load_model = load_model
    module.validated = validated
    monkeypatch.setitem(sys.modules, "model", module)
    return module


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("MODEL_URI", "MODEL_FILE", "MLFLOW_MODEL_NAME",
                "MLFLOW_EXPERIMENT_NAME", "MLFLOW_TRACKING_URI"):
        monkeypatch.delenv(var, raising=False)


class TestIsMlflowUri:
    def test_models_e_runs_sao_mlflow(self):
        assert model_registry.is_mlflow_uri("models:/lstm-btc-usdt@champion") is True
        assert model_registry.is_mlflow_uri("runs:/abc123/model") is True

    def test_caminho_de_arquivo_nao_e_mlflow(self):
        assert model_registry.is_mlflow_uri("lstm_model_advanced.h5") is False
        assert model_registry.is_mlflow_uri("modelo.keras") is False


class TestResolveModelSource:
    def test_padrao_e_o_champion_do_registro(self):
        assert model_registry.resolve_model_source() == "models:/lstm-btc-usdt@champion"

    def test_model_uri_tem_prioridade(self, monkeypatch):
        monkeypatch.setenv("MODEL_URI", "models:/lstm-btc-usdt/3")
        assert model_registry.resolve_model_source() == "models:/lstm-btc-usdt/3"

    def test_model_file_existente_e_usado(self, tmp_path, monkeypatch):
        model_file = tmp_path / "backup.h5"
        model_file.write_bytes(b"fake-h5")
        monkeypatch.setenv("MODEL_FILE", str(model_file))
        assert model_registry.resolve_model_source() == str(model_file)

    def test_model_file_inexistente_cai_no_registro(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MODEL_FILE", str(tmp_path / "nao-existe.h5"))
        assert model_registry.resolve_model_source() == "models:/lstm-btc-usdt@champion"

    def test_nome_do_modelo_vem_do_ambiente(self, monkeypatch):
        monkeypatch.setenv("MLFLOW_MODEL_NAME", "meu-modelo")
        assert model_registry.resolve_model_source() == "models:/meu-modelo@champion"


class TestLoadModel:
    def test_carrega_do_registro_e_valida_shape(
        self, fake_mlflow, fake_model_module
    ):
        # O .keras baixado é inspecionado e carregado pelo caminho de
        # arquivo — nunca por mlflow.tensorflow.load_model (A48).
        model = model_registry.load_model("models:/lstm-btc-usdt@champion")
        assert isinstance(model, FakeModel)
        assert fake_mlflow.tensorflow.loaded_uris == []
        assert fake_model_module.validated == [model]

    def test_carrega_de_arquivo_local(self, fake_model_module):
        model = model_registry.load_model("backup.h5")
        assert isinstance(model, FakeModel)

    def test_sem_keras_inspecionavel_recusa_fail_closed(
        self, fake_mlflow, fake_model_module, monkeypatch, tmp_path
    ):
        # Artefato sem .keras (ex.: SavedModel): recusar ANTES de
        # desserializar — mlflow.tensorflow.load_model nem é chamado.
        vazio = tmp_path / "sem-keras"
        vazio.mkdir()
        monkeypatch.setattr(
            fake_mlflow.artifacts, "download_artifacts", lambda uri: str(vazio)
        )
        with pytest.raises(ValueError, match="fail-closed|A48|inspecion"):
            model_registry.load_model("models:/lstm-btc-usdt@champion")
        assert fake_mlflow.tensorflow.loaded_uris == []


class TestRegisterTrainedModel:
    def test_registra_params_metricas_modelo_e_alias(
        self, fake_mlflow, fake_model_module
    ):
        model = FakeModel()
        version = model_registry.register_trained_model(
            model,
            run_id="abc123",
            params={"epochs": 50, "lookback": 90},
            metrics={"val_loss": 0.001, "val_mae": 0.02},
        )
        assert version == "7"
        assert fake_mlflow.params == {"epochs": 50, "lookback": 90}
        assert fake_mlflow.metrics == {"val_loss": 0.001, "val_mae": 0.02}
        assert fake_mlflow.tensorflow.logged_models == [(model, "model")]
        assert fake_mlflow.registered == [("runs:/abc123/model", "lstm-btc-usdt")]
        assert fake_mlflow.client.aliases == [("lstm-btc-usdt", "champion", "7")]
