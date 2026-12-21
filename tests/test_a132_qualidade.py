"""A132 (20/12/2026): qualidade executavel gerada da superficie real.

Injecao de falha de rede (simula latencia, corte e timeout), inventario
de endpoints reconciliado contra API sombra e contrato de dados que
falha alto quando a fonte muda. Somente biblioteca padrao.
"""

import csv
import io
import json
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
INVENTARIO_API = []
CONTRATO_DADOS = {
    "scripts/frescor-dados.json": {
        "bytes_min": 172,
        "tipo": "objeto",
        "chaves": ["itens"],
    }
}
CLASSES = ["piso-contrato-dados"]
_PULAR = {
    "node_modules",
    ".git",
    "dist",
    "build",
    "coverage",
    ".venv",
    "venv",
    "vendor",
    "target",
    "__pycache__",
}
_TESTE = re.compile(
    r"(^|/)(tests?|__tests__|spec|fixtures?)(/|_)|test_[^/]*\.py$|\.(test|spec)\.[jt]sx?$",
    re.I,
)
_CODIGO = re.compile(r"\.(py|js|mjs|cjs|ts|tsx|jsx)$", re.I)


def _arquivos():
    for caminho in sorted(RAIZ.rglob("*")):
        if any(parte in _PULAR for parte in caminho.parts):
            continue
        if caminho.is_file():
            yield caminho.relative_to(RAIZ).as_posix()


def _endpoints_do_codigo():
    eps = set()
    for rel in _arquivos():
        if (
            re.search(r"(^|/)(api|routes?|endpoints?|controllers?)/", rel)
            and _CODIGO.search(rel)
            and not _TESTE.search(rel)
        ):
            eps.add("arquivo:" + rel)
        if not _CODIGO.search(rel) or _TESTE.search(rel):
            continue
        t = (RAIZ / rel).read_text(errors="ignore")
        for m in re.finditer(
            r"\b(?:app|router|server|fastify)\.(get|post|put|patch|delete|all)\s*\(\s*['\"`]([^'\"`]+)['\"`]",
            t,
        ):
            eps.add(f"{m.group(1).upper()} {m.group(2)}")
        for m in re.finditer(
            r"@(?:app|router)\.(get|post|put|patch|delete)\s*\(\s*['\"]([^'\"]+)['\"]",
            t,
        ):
            eps.add(f"{m.group(1).upper()} {m.group(2)}")
        for m in re.finditer(r"@app\.route\s*\(\s*['\"]([^'\"]+)['\"]", t):
            eps.add(f"ROUTE {m.group(1)}")
        for m in re.finditer(
            r"\bfetch\s*\(\s*['\"`]([^'\"`]*?(?:/api|https?://)[^'\"`]*)['\"`]", t
        ):
            eps.add("FETCH " + re.sub(r"\$\{[^}]+\}", ":param", m.group(1))[:120])
        for m in re.finditer(r"pathname\s*===?\s*['\"](/[^'\"]*)['\"]", t):
            eps.add(f"PATH {m.group(1)}")
        for m in re.finditer(
            r"\b(?:rota|path|caminho|route)\s*===?\s*['\"](/[^'\"]*)['\"]", t
        ):
            eps.add(f"PATH {m.group(1)}")
        for m in re.finditer(r"\.match\(\s*/(\^\\/[^/]+(?:\\/[^/]+)*)/", t):
            eps.add("PATH-REGEX /" + m.group(1).replace("\\/", "/").lstrip("^/"))
        for m in re.finditer(r"Tool\(name\s*=\s*['\"]([^'\"]+)['\"]", t):
            eps.add(f"MCP-TOOL {m.group(1)}")
    return sorted(eps)


class _Manipulador(BaseHTTPRequestHandler):
    cortes = 0

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/lento":
            time.sleep(0.6)
            corpo = b'{"ok": true}'
        elif self.path == "/corte":
            type(self).cortes += 1
            if type(self).cortes < 3:
                self.connection.close()
                return
            corpo = b'{"ok": true, "apos_corte": true}'
        else:
            corpo = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


def _buscar_com_retry(url, tentativas=3, timeout=0.12):
    ultimo = None
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("injecao de falha so contra servidor local do teste")
    for _ in range(tentativas):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resposta:  # noqa: S310 # nosec B310 - URL local validada acima
                return json.loads(resposta.read())
        except Exception as exc:  # timeout, corte e HTTP viram retry limitado
            ultimo = exc
    raise RuntimeError(
        f"degradacao visivel apos {tentativas} tentativas: {type(ultimo).__name__}"
    )


@pytest.mark.skipif("piso-falha-rede" not in CLASSES, reason="sem dependencia de rede")
def test_injecao_de_falha_simula_latencia_corte_e_timeout():
    _Manipulador.cortes = 0
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), _Manipulador)
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    base = f"http://127.0.0.1:{servidor.server_address[1]}"
    try:
        with pytest.raises(RuntimeError, match="degradacao visivel"):
            _buscar_com_retry(base + "/lento", tentativas=2, timeout=0.1)
        assert (
            _buscar_com_retry(base + "/corte", tentativas=3, timeout=1.0)["apos_corte"]
            is True
        )
        assert _buscar_com_retry(base + "/ok", tentativas=1, timeout=1.0)["ok"] is True
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.skipif("piso-api-sombra" not in CLASSES, reason="sem superficie de API")
def test_inventario_de_endpoints_sem_api_sombra():
    assert _endpoints_do_codigo() == INVENTARIO_API


@pytest.mark.skipif(
    "piso-contrato-dados" not in CLASSES, reason="sem arquivos de dados"
)
def test_contrato_de_dados_forma_volume_e_dominio():
    for rel, esperado in CONTRATO_DADOS.items():
        caminho = RAIZ / rel
        assert caminho.exists(), rel
        bruto = caminho.read_text(errors="ignore")
        assert len(bruto) >= esperado["bytes_min"], rel
        if esperado["tipo"] == "objeto":
            assert sorted(json.loads(bruto).keys())[:60] == esperado["chaves"], rel
        elif esperado["tipo"] == "lista":
            valor = json.loads(bruto)
            assert isinstance(valor, list), rel
            assert len(valor) >= esperado["itens_min"], rel
            if esperado.get("chaves_item") and valor:
                assert sorted(valor[0].keys())[:60] == esperado["chaves_item"], rel
        elif esperado["tipo"] == "tabela":
            delim = "\t" if rel.endswith(".tsv") else ","
            linhas = list(csv.reader(io.StringIO(bruto), delimiter=delim))
            assert linhas[0][:40] == esperado["colunas"], rel
            assert len(linhas) - 1 >= esperado["linhas_min"], rel
