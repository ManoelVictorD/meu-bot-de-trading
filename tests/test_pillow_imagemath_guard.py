"""Guarda executável do CVE-2026-137940 (Pillow).

O CVE afeta Pillow até 13.0.0, que é a última versão publicada no
PyPI em 2026-12-25: não existe versão corrigida para atualizar. A
falha é um estouro de inteiro nas operações de divisão e módulo do
``ImageMath`` com operando -1 sobre imagem de modo ``I`` vinda de
TIFF forjado.

Este projeto não importa ``PIL`` em nenhum módulo: o Pillow entra só
como dependência transitiva de matplotlib e tensorboard, e o caminho
vulnerável não é alcançável pelo código do repositório. Esta guarda
reprova se qualquer módulo passar a importar ``PIL`` ou usar
``ImageMath`` enquanto o pin estiver na versão afetada, e confere que
o pin do manifesto continua idêntico ao do lock.

Quando o Pillow publicar a versão corrigida, o job pip-audit do CI
reprova pelo script ``scripts/check_pillow_patch_disponivel.py`` até
o pin subir e o ``--ignore-vuln`` sair. Ver SECURITY.md, seção
"Dependências".
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VERSAO_AFETADA = "13.0.0"
IGNORAR_DIRS = {".git", "__pycache__", ".venv", "node_modules"}


def _arquivos_python() -> list[Path]:
    return [
        p
        for p in RAIZ.rglob("*.py")
        if not IGNORAR_DIRS.intersection(p.relative_to(RAIZ).parts)
        and p.resolve() != Path(__file__).resolve()
    ]


def _pin_pillow(texto: str) -> str | None:
    m = re.search(r"(?im)^pillow==([0-9][0-9a-zA-Z.+-]*)", texto)
    return m.group(1) if m else None


def test_nenhum_modulo_importa_pil_ou_usa_imagemath() -> None:
    ofensores: list[str] = []
    for arquivo in _arquivos_python():
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                for alias in no.names:
                    if alias.name == "PIL" or alias.name.startswith("PIL."):
                        ofensores.append(f"{arquivo.relative_to(RAIZ)}:{no.lineno}")
            elif isinstance(no, ast.ImportFrom):
                modulo = no.module or ""
                if modulo == "PIL" or modulo.startswith("PIL."):
                    ofensores.append(f"{arquivo.relative_to(RAIZ)}:{no.lineno}")
            elif isinstance(no, ast.Name) and no.id == "ImageMath":
                ofensores.append(f"{arquivo.relative_to(RAIZ)}:{no.lineno}")
            elif isinstance(no, ast.Attribute) and no.attr == "ImageMath":
                ofensores.append(f"{arquivo.relative_to(RAIZ)}:{no.lineno}")
    assert not ofensores, (
        "Uso de PIL/ImageMath introduzido com Pillow "
        f"{VERSAO_AFETADA} afetado por CVE-2026-137940: {ofensores}. "
        "Atualize o Pillow para a versão corrigida antes de usar PIL."
    )


def test_pin_pillow_manifesto_igual_lock() -> None:
    manifesto = _pin_pillow((RAIZ / "requirements.txt").read_text(encoding="utf-8"))
    lock = _pin_pillow((RAIZ / "requirements.lock").read_text(encoding="utf-8"))
    assert manifesto is not None, "pin do Pillow ausente em requirements.txt"
    assert manifesto == lock, (
        f"Pillow divergente: requirements.txt={manifesto} "
        f"requirements.lock={lock}"
    )
