"""Registro e carregamento do modelo LSTM via MLflow (MLOps).

Substitui o ``.h5`` versionado no Git (removido do repositório em 2026-12-05,
P1): o modelo agora vive no **registro do MLflow** (tracking local em
SQLite — ``mlflow.db`` — com artefatos em ``./mlruns``; custo zero,
nenhum servidor, nenhum serviço pago), com versionamento, alias
``champion`` e avaliação registrada a cada treino.

> Por que SQLite e não o file store (``./mlruns`` como tracking)? O
> MLflow 3.x colocou o file store em modo de manutenção — ele se recusa
> a ser usado sem ``MLFLOW_ALLOW_FILE_STORE=true`` e não receberá novos
> recursos. O backend recomendado é o SQLite (``sqlite:///mlflow.db``),
> que é o padrão deste módulo. Os artefatos do modelo continuam em
> ``./mlruns`` (armazenamento local de arquivos, sem restrição).

Fluxo:
- Treino (``train.py``): treina a LSTM, registra params/métricas/avaliação
  no experimento ``lstm-btc-usdt`` e publica o modelo no registro como
  ``lstm-btc-usdt`` versão N, com o alias ``champion`` apontando para a
  versão mais recente aprovada.
- Inferência (``bot_trading.py``): resolve a origem do modelo com
  ``resolve_model_source()`` e carrega com ``load_model()`` — por padrão
  ``models:/lstm-btc-usdt@champion`` (o campeão atual do registro local).

Prioridade de resolução (``resolve_model_source``):
1. ``MODEL_URI`` definido no ambiente → usado como está (ex.:
   ``models:/lstm-btc-usdt@champion``, ``models:/lstm-btc-usdt/3`` ou
   ``runs:/<run_id>/model``).
2. ``MODEL_FILE`` apontando para um arquivo ``.h5``/``.keras`` EXISTENTE
   no disco → carregamento por arquivo (legado: quem tem um backup local
   do modelo antigo continua podendo usá-lo; o arquivo NÃO é mais
   versionado no Git).
3. Padrão: ``models:/lstm-btc-usdt@champion`` no registro local.

O ``mlflow`` é importado de forma preguiçosa (dentro das funções): quem
só usa a estratégia ou os utilitários não paga o custo de importar o
MLflow, e os testes de resolução rodam só com a biblioteca padrão
(ver ``tests/test_model_registry.py``, que injeta um ``mlflow`` falso).
"""

from __future__ import annotations

import logging
import os
from typing import Any

from utils import get_env_str

logger = logging.getLogger("trading_bot.model_registry")

DEFAULT_MODEL_NAME = "lstm-btc-usdt"
DEFAULT_EXPERIMENT_NAME = "lstm-btc-usdt"
DEFAULT_CHAMPION_ALIAS = "champion"


def get_model_name() -> str:
    """Nome do modelo registrado (env ``MLFLOW_MODEL_NAME``)."""
    return get_env_str("MLFLOW_MODEL_NAME", DEFAULT_MODEL_NAME)


def get_experiment_name() -> str:
    """Nome do experimento de tracking (env ``MLFLOW_EXPERIMENT_NAME``)."""
    return get_env_str("MLFLOW_EXPERIMENT_NAME", DEFAULT_EXPERIMENT_NAME)


def get_tracking_uri() -> str:
    """URI de tracking (env ``MLFLOW_TRACKING_URI``).

    Padrão: ``sqlite:///mlflow.db`` — tracking local em SQLite no
    diretório de execução (o file store ``./mlruns`` está em modo de
    manutenção no MLflow 3.x). Para um servidor remoto, defina ex.:
    ``MLFLOW_TRACKING_URI=http://localhost:5000``.
    """
    return os.getenv("MLFLOW_TRACKING_URI") or "sqlite:///mlflow.db"


def default_model_uri() -> str:
    """URI do campeão atual: ``models:/<nome>@champion``."""
    return f"models:/{get_model_name()}@{DEFAULT_CHAMPION_ALIAS}"


def is_mlflow_uri(source: str) -> bool:
    """True se a origem é um URI do MLflow (``models:/`` ou ``runs:/``)."""
    return source.startswith(("models:/", "runs:/"))


def resolve_model_source() -> str:
    """Resolve de onde o bot carrega o modelo (ver docstring do módulo)."""
    explicit_uri = os.getenv("MODEL_URI")
    if explicit_uri:
        logger.info("MODEL_URI definido: carregando o modelo de %s.", explicit_uri)
        return explicit_uri

    model_file = os.getenv("MODEL_FILE")
    if model_file and os.path.exists(model_file):
        logger.warning(
            "Carregando o modelo do arquivo local %s (legado — o .h5 não é "
            "mais versionado; prefira o registro do MLflow, ver README).",
            model_file,
        )
        return model_file

    uri = default_model_uri()
    logger.info("Carregando o modelo do registro do MLflow: %s.", uri)
    return uri


def _require_mlflow():  # type: ignore[no-untyped-def]
    """Importa o mlflow sob demanda, com erro claro se não estiver instalado."""
    try:
        import mlflow
    except ImportError as exc:
        raise ImportError(
            "MLflow não está instalado. Instale as dependências com "
            "`pip install -r requirements.txt`."
        ) from exc
    tracking_uri = get_tracking_uri()
    mlflow.set_tracking_uri(tracking_uri)
    return mlflow


def _find_keras_file(caminho: str):
    """Localiza o artefato .keras dentro de um caminho baixado do MLflow.

    O ``log_model`` do MLflow salva o modelo como um único ``.keras``
    dentro do diretório do artefato. Devolve o caminho ou None (outro
    layout, ex.: SavedModel — aí não há config para inspecionar).
    """
    if os.path.isfile(caminho) and caminho.endswith(".keras"):
        return caminho
    if os.path.isdir(caminho):
        for raiz, _dirs, arquivos in os.walk(caminho):
            for nome in sorted(arquivos):
                if nome.endswith(".keras"):
                    return os.path.join(raiz, nome)
    return None


def _verificar_camadas_carregadas(modelo) -> None:
    """Checagem pós-load (defesa em profundidade, layout sem .keras).

    Rejeita modelo carregado com camada Lambda ou camada fora do
    ecossistema Keras/TensorFlow (objeto customizado). Não substitui a
    inspeção pré-load — é o que resta quando o artefato não é .keras.
    """
    camadas = getattr(modelo, "layers", None) or []
    for camada in camadas:
        nome = type(camada).__name__
        modulo = type(camada).__module__ or ""
        if nome == "Lambda":
            raise ValueError(
                "Modelo carregado contém camada Lambda — rejeitado."
            )
        if not (modulo.startswith("keras") or modulo.startswith("tensorflow")):
            raise ValueError(
                f"Modelo carregado contém camada fora do Keras: {nome} "
                f"({modulo}) — objeto customizado, rejeitado."
            )


def load_registered_model(model_uri: str):
    """Carrega um modelo do registro/tracking do MLflow e valida o shape.

    Levanta FileNotFoundError com orientação se o modelo/alias não existir
    (caso típico: primeiro uso após o clone — rode ``python train.py``),
    e ValueError se a arquitetura divergir da esperada.

    Segurança (A21, passada 4): o artefato do registro local pode ser
    adulterado. Quando ele é um ``.keras``, o arquivo é baixado, o config
    é inspecionado ANTES de qualquer desserialização (Lambda e objetos
    customizados são rejeitados sem carregar nada) e o load usa
    ``safe_mode=True``. Sem ``.keras`` (ex.: SavedModel), carrega pelo
    MLflow e verifica as camadas do modelo carregado.
    """
    mlflow = _require_mlflow()
    # Inspeciona o artefato antes de desserializar, quando possível.
    try:
        from mlflow.artifacts import download_artifacts

        caminho = download_artifacts(model_uri)
    except Exception as exc:  # noqa: BLE001 - inspeção é best-effort aqui
        logger.warning(
            "Não foi possível baixar o artefato para inspeção pré-load "
            "(%s); o load segue pelo MLflow com verificação pós-load.",
            exc,
        )
        caminho = None
    if caminho is not None:
        keras_file = _find_keras_file(caminho)
        if keras_file is not None:
            from model import load_model as load_model_file
            from model import validate_model_shapes

            # Sem try/except aqui de propósito: a rejeição por inspeção
            # (ValueError — Lambda/objeto customizado) NÃO pode ser
            # mascarada como "modelo não encontrado"; ela tem que chegar
            # ao operador como rejeição de segurança.
            model = load_model_file(keras_file)
            validate_model_shapes(model)
            logger.info("Modelo carregado do MLflow: %s.", model_uri)
            return model
    try:
        model = mlflow.tensorflow.load_model(model_uri)
    except Exception as exc:
        raise FileNotFoundError(
            f"Modelo não encontrado no MLflow: {model_uri}. "
            "Treine e registre um modelo com `python train.py` (ele publica "
            "a versão no registro local e aponta o alias 'champion' para "
            "ela) ou defina MODEL_URI / MODEL_FILE no .env. "
            f"Detalhe: {exc}"
        ) from exc
    # Reutiliza a mesma validação do carregamento por arquivo.
    from model import validate_model_shapes

    _verificar_camadas_carregadas(model)
    validate_model_shapes(model)
    logger.info("Modelo carregado do MLflow: %s.", model_uri)
    return model


def load_model(source: str):
    """Carrega o modelo de um URI do MLflow ou de um arquivo local."""
    if is_mlflow_uri(source):
        return load_registered_model(source)
    from model import load_model as load_model_file

    return load_model_file(source)


def register_trained_model(
    model,
    run_id: str,
    params: dict[str, Any],
    metrics: dict[str, float],
) -> str:
    """Publica um modelo treinado no registro do MLflow.

    Registra params/métricas na run, salva o modelo (flavor TensorFlow),
    cria a versão ``<nome>`` no registro e aponta o alias ``champion``
    para ela. Retorna a versão criada (ex.: ``"3"``).

    Pré-condição: chamado DENTRO de uma run ativa do MLflow
    (``mlflow.start_run``) — é ``train.py`` quem abre a run.
    """
    mlflow = _require_mlflow()
    model_name = get_model_name()

    if params:
        mlflow.log_params({str(k): v for k, v in params.items()})
    if metrics:
        mlflow.log_metrics(metrics)

    # Flavor TensorFlow: o artefato carrega com mlflow.tensorflow.load_model
    # e devolve o modelo Keras pronto para model.predict().
    mlflow.tensorflow.log_model(model, name="model")
    registered = mlflow.register_model(f"runs:/{run_id}/model", model_name)
    version = str(registered.version)

    client = mlflow.MlflowClient()
    client.set_registered_model_alias(model_name, DEFAULT_CHAMPION_ALIAS, version)
    logger.info(
        "Modelo registrado: %s versão %s (alias '%s').",
        model_name,
        version,
        DEFAULT_CHAMPION_ALIAS,
    )
    return version
