"""Expira o ignore temporário do CVE-2026-137940 no pip-audit.

Enquanto a última versão do Pillow no PyPI for a 13.0.0, afetada e
sem versão corrigida publicada em 2026-12-25, o CI ignora só esse
CVE, com a guarda de não uso em
``tests/test_pillow_imagemath_guard.py``. Assim que sair versão mais
nova, este script reprova o job pip-audit até o pin subir em
``requirements.txt`` e ``requirements.lock`` e o ``--ignore-vuln``
ser removido de ``.github/workflows/ci.yml``. Sem rede após as
tentativas, reprova alto: ignore sem verificação não passa.
"""

from __future__ import annotations

import sys
import time

import requests

VERSAO_AFETADA = (13, 0, 0)
# URL fixa, sem entrada externa: a consulta é só ao índice oficial do
# Pillow no PyPI. requests já vem no requirements-ci.txt do job.
URL_PYPI = "https://pypi.org/pypi/Pillow/json"


def parse_versao(texto: str) -> tuple[int, ...]:
    partes = []
    for trecho in texto.split("."):
        digitos = ""
        for ch in trecho:
            if ch.isdigit():
                digitos += ch
            else:
                break
        partes.append(int(digitos) if digitos else 0)
    return tuple(partes)


def ultima_versao_pypi(tentativas: int = 3) -> str:
    ultimo_erro: Exception | None = None
    for tentativa in range(tentativas):
        try:
            resp = requests.get(
                URL_PYPI,
                headers={"User-Agent": "meu-bot-de-trading-ci"},
                timeout=20,
            )
            resp.raise_for_status()
            return str(resp.json()["info"]["version"])
        except Exception as exc:  # rede do CI: tenta de novo, depois falha alto
            ultimo_erro = exc
            if tentativa < tentativas - 1:
                time.sleep(2 * (tentativa + 1))
    raise RuntimeError(f"PyPI inacessível após {tentativas} tentativas: {ultimo_erro}")


def main() -> int:
    try:
        ultima = ultima_versao_pypi()
    except RuntimeError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    if parse_versao(ultima) > VERSAO_AFETADA:
        print(
            f"Pillow {ultima} publicado: suba o pin de 13.0.0 em "
            "requirements.txt e requirements.lock, remova o "
            "--ignore-vuln CVE-2026-137940 do ci.yml e apague "
            "este script.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Pillow {ultima} continua sendo a última versão: sem correção "
        "publicada para CVE-2026-137940, ignore temporário válido."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
