"""Inspeção de segurança de artefatos de modelo ANTES do carregamento.

Um arquivo ``.keras``/``.h5`` é um zip/HDF5 com um ``config.json`` que
descreve a arquitetura — e, no formato legado, o ``safe_mode`` do Keras
não protege nada. Uma camada ``Lambda`` no config executa Python
arbitrário no ``load_model`` (desserialização), e um ``custom object``
desconhecido pode puxar código de onde o atacante quiser. Por isso o
carregamento passa por aqui primeiro:

1. Lê só o ``config.json`` (zip ou atributo HDF5) — sem executar nada.
2. Exige topo ``Sequential``/``Functional`` e percorre TODAS as camadas
   (inclusive aninhadas, ex.: ``TimeDistributed(Lambda)``).
3. Nega ``Lambda`` explicitamente e exige que cada camada seja uma
   camada padrão do Keras (allowlist) — objeto customizado é rejeitado.

Só depois disso o chamador roda ``tf.keras.models.load_model(...,
safe_mode=True)``. Fail-closed: config ausente, formato desconhecido
ou camada fora da allowlist = ``ValueError``, nada é carregado.

Este módulo usa só a biblioteca padrão (+ ``h5py`` sob demanda, que já
é dependência do TensorFlow) para que os testes rodem sem o TF.
"""

from __future__ import annotations

import json
import os
import zipfile

# Topos de modelo aceitos: o modelo registrado é Sequential; Functional é
# o outro topo padrão do Keras (mesma garantia — só camadas da allowlist).
_TOPOS_PERMITIDOS = frozenset({"Sequential", "Functional"})

# Camadas padrão do Keras aceitas no artefato. O modelo registrado usa
# só InputLayer/LSTM/Dense; a lista cobre as camadas padrão usuais para
# não travar evoluções legítimas — qualquer coisa fora dela (Lambda,
# objeto customizado) é rejeitada. Camada nova legítima entra aqui com
# justificativa e retreinamento, nunca por exceção silenciosa.
_CAMADAS_PERMITIDAS = frozenset({
    "InputLayer", "LSTM", "GRU", "SimpleRNN", "RNN", "Dense", "Dropout",
    "BatchNormalization", "LayerNormalization", "UnitNormalization",
    "Activation", "Flatten", "Reshape", "Concatenate", "Add", "Multiply",
    "Subtract", "Average", "Maximum", "Minimum", "Embedding", "Conv1D",
    "Conv2D", "Conv3D", "MaxPooling1D", "MaxPooling2D", "AveragePooling1D",
    "AveragePooling2D", "GlobalAveragePooling1D", "GlobalMaxPooling1D",
    "GlobalAveragePooling2D", "GlobalMaxPooling2D", "Attention",
    "MultiHeadAttention", "TimeDistributed", "Bidirectional", "RepeatVector",
    "Permute", "Cropping1D", "ZeroPadding1D", "UpSampling1D", "GaussianNoise",
    "GaussianDropout", "AlphaDropout", "SpatialDropout1D",
    "ActivityRegularization", "Masking", "ConvLSTM1D", "ConvLSTM2D",
    "SeparableConv1D", "DepthwiseConv2D", "Dot", "PReLU", "LeakyReLU",
    "ELU", "ReLU", "Softmax", "ThresholdedReLU",
})

# Negado explicitamente, mesmo que um dia entre numa allowlist por engano.
_CAMADAS_NEGADAS = frozenset({"Lambda"})


# Tetos anti-DoS da inspeção (A20): config legítimo é pequeno e raso.
_MAX_PROFUNDIDADE = 100
_MAX_NOS = 100_000
_MAX_CONFIG_BYTES = 1_048_576  # 1 MiB

# Objetos padrão do Keras que NÃO são camadas (initializers, regularizers,
# constraints, activations serializadas): aparecem com class_name no config
# de uma camada legítima e não executam código arbitrário no load com
# safe_mode. Sem esta lista, um Dense comum com GlorotUniform era rejeitado.
_OBJETOS_PADRAO = frozenset({
    "GlorotUniform", "GlorotNormal", "HeNormal", "HeUniform", "Zeros",
    "Ones", "Constant", "RandomNormal", "RandomUniform", "TruncatedNormal",
    "Orthogonal", "Identity", "VarianceScaling", "LecunNormal",
    "LecunUniform", "L1", "L2", "L1L2", "MaxNorm", "NonNeg", "UnitNorm",
    "MinMaxNorm", "RadialConstraint", "relu", "sigmoid", "tanh", "softmax",
    "softplus", "softsign", "selu", "elu", "exponential", "gelu", "swish",
    "silu", "hard_sigmoid", "linear", "mish", "leaky_relu",
})


def _camadas_do_config(no, caminho="raiz", profundidade=0, contador=None):
    """Percorre o config e devolve (class_name, caminho) de cada camada."""
    if profundidade > _MAX_PROFUNDIDADE:
        raise ValueError(
            f"Config do modelo profundo demais (>{_MAX_PROFUNDIDADE} "
            "níveis) — modelo rejeitado (fail-closed)."
        )
    if contador is None:
        contador = [0]
    contador[0] += 1
    if contador[0] > _MAX_NOS:
        raise ValueError(
            f"Config do modelo grande demais (>{_MAX_NOS} nós) — "
            "modelo rejeitado (fail-closed)."
        )
    achadas = []
    if isinstance(no, dict):
        nome = no.get("class_name")
        if isinstance(nome, str):
            achadas.append((nome, caminho))
        for chave, valor in no.items():
            achadas.extend(
                _camadas_do_config(valor, f"{caminho}.{chave}",
                                   profundidade + 1, contador)
            )
    elif isinstance(no, list):
        for i, item in enumerate(no):
            achadas.extend(
                _camadas_do_config(item, f"{caminho}[{i}]",
                                   profundidade + 1, contador)
            )
    return achadas


def inspect_model_config(config) -> None:
    """Valida o config de um modelo. Levanta ValueError se for inseguro.

    - Topo tem que ser Sequential/Functional.
    - Nenhuma camada Lambda (execução de Python arbitrário no load).
    - Toda camada tem que estar na allowlist de camadas padrão do Keras
      (objeto customizado/desconhecido é rejeitado).
    """
    if not isinstance(config, dict):
        raise ValueError("Config do modelo não é um objeto JSON.")
    topo = config.get("class_name")
    if topo not in _TOPOS_PERMITIDOS:
        raise ValueError(
            f"Topo de modelo não permitido: {topo!r} "
            f"(esperado Sequential ou Functional)."
        )
    for nome, caminho in _camadas_do_config(config.get("config")):
        if nome in _CAMADAS_NEGADAS:
            raise ValueError(
                f"Camada Lambda em {caminho}: executa Python arbitrário "
                "na desserialização — modelo rejeitado."
            )
        if nome in _OBJETOS_PADRAO:
            continue
        if nome not in _CAMADAS_PERMITIDAS:
            raise ValueError(
                f"Camada fora da allowlist em {caminho}: {nome!r} "
                "(objeto customizado/desconhecido — modelo rejeitado)."
            )


def read_model_config(model_path: str) -> dict:
    """Lê o config de um artefato .keras/.h5 SEM executar nada.

    - ``.keras``: zip — lê ``config.json``.
    - ``.h5``: HDF5 — lê o atributo ``model_config``.
    Levanta ValueError se o formato for desconhecido ou o config faltar.
    """
    if model_path.endswith(".keras"):
        try:
            with zipfile.ZipFile(model_path) as zf:
                try:
                    # Leitura com teto: config.json gigante (zip-bomb) é
                    # recusado sem ser lido inteiro para a memória (A20).
                    with zf.open("config.json") as fh:
                        bruto = fh.read(_MAX_CONFIG_BYTES + 1)
                    if len(bruto) > _MAX_CONFIG_BYTES:
                        raise ValueError(
                            "config.json do artefato .keras acima de "
                            f"{_MAX_CONFIG_BYTES} bytes — modelo rejeitado."
                        )
                except KeyError as exc:
                    raise ValueError(
                        f"Artefato .keras sem config.json: {model_path}"
                    ) from exc
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Artefato .keras inválido: {model_path}") from exc
        try:
            return json.loads(bruto.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"config.json inválido em {model_path}") from exc
    if model_path.endswith(".h5"):
        try:
            import h5py
        except ImportError as exc:
            raise ValueError(
                "h5py não instalado — não é possível inspecionar .h5 "
                "sem executá-lo; modelo rejeitado."
            ) from exc
        with h5py.File(model_path, "r") as fh:
            bruto = fh.attrs.get("model_config")
            if bruto is None:
                raise ValueError(f"Artefato .h5 sem model_config: {model_path}")
            if isinstance(bruto, bytes):
                bruto = bruto.decode("utf-8")
            try:
                return json.loads(bruto)
            except json.JSONDecodeError as exc:
                raise ValueError(f"model_config inválido em {model_path}") from exc
    raise ValueError(
        f"Formato de modelo desconhecido: {model_path} "
        "(só .keras e .h5 podem ser inspecionados antes do load)."
    )


def inspect_model_file(model_path: str) -> dict:
    """Lê e valida o config de um artefato. Devolve o config validado."""
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"Modelo não encontrado: {model_path}")
    config = read_model_config(model_path)
    inspect_model_config(config)
    return config
