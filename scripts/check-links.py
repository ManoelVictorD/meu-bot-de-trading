"""Integridade de links da vitrine (baseline A174).

Valida, sem dependência externa e sem custo, os links e imagens de
README, documentação Markdown e páginas HTML do repositório:

* destino interno inexistente reprova;
* âncora interna sem título ou identificador correspondente reprova;
* imagem interna inexistente reprova;
* URL externa com resposta definitiva de ausência (404 ou 410),
  após novas tentativas registradas, reprova;
* URL externa fora do ar ou com bloqueio de robô, após novas
  tentativas registradas, vira aviso explícito e nunca mascara
  link interno morto;
* URL de canário nunca é acessada, apenas reconhecida e ignorada
  com registro, porque acessá-la dispararia o alerta plantado.

Uso:
    python3 scripts/check-links.py [--offline] [--root CAMINHO]
    python3 scripts/check-links.py --self-test

O modo --self-test cria uma fixture temporária com link interno
quebrado, âncora quebrada e imagem ausente, e só passa se o
detector reprovar os três casos e aprovar os links íntegros.
"""

from __future__ import annotations

import argparse
import html as html_mod
import http.client
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

IGNORAR_DIRETORIOS = {
    ".git",
    "node_modules",
    "dist",
    "build",
    "coverage",
    "vendor",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    "out",
    "target",
}
EXTENSOES = {".md", ".markdown", ".html", ".htm"}
RE_MD_LINK = re.compile(r"!?\[[^\]]*\]\(\s*(<[^>]+>|[^\s)]+)(?:\s+\"[^\"]*\")?\s*\)")
RE_MD_REF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]+>|\S+)", re.MULTILINE)
RE_HTML = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
RE_TITULO = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)
RE_ID = re.compile(r"""(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
RE_CODIGO = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]*`", re.DOTALL)
RE_URL_SOLTA = re.compile(r"https?://[^\s)\]<>\"'`]+")


def slug(titulo: str, sem_acento: bool = False) -> str:
    """Âncora no padrão do GitHub: minúsculas, acento mantido, sem sinal.

    A variante sem acento também é aceita porque geradores de página
    (e links já publicados) usam as duas formas para o mesmo título.
    """
    texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", titulo)
    texto = re.sub(r"<[^>]+>", "", texto)
    if sem_acento:
        texto = unicodedata.normalize("NFKD", texto)
        texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.lower().strip()
    texto = re.sub(r"[^\w\s-]", "", texto, flags=re.UNICODE)
    return re.sub(r"\s", "-", texto).strip("-")


def ancoras_de(caminho: Path, cache: dict) -> set:
    if caminho in cache:
        return cache[caminho]
    try:
        texto = caminho.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        cache[caminho] = set()
        return cache[caminho]
    achadas = {slug(t) for t in RE_TITULO.findall(texto)}
    achadas |= {slug(t, sem_acento=True) for t in RE_TITULO.findall(texto)}
    achadas |= {a.lower() for a in RE_ID.findall(texto)}
    # Títulos repetidos ganham sufixo numérico no GitHub.
    contagem: dict = {}
    for titulo in RE_TITULO.findall(texto):
        base = slug(titulo)
        contagem[base] = contagem.get(base, 0) + 1
        if contagem[base] > 1:
            achadas.add(f"{base}-{contagem[base] - 1}")
    cache[caminho] = achadas
    return achadas


def extrair_links(texto: str) -> list:
    limpo = RE_CODIGO.sub(" ", texto)
    links = [m.strip("<>") for m in RE_MD_LINK.findall(limpo)]
    links += [m.strip("<>") for m in RE_MD_REF.findall(limpo)]
    links += RE_HTML.findall(limpo)
    links += [u.rstrip(".,;:*_") for u in RE_URL_SOLTA.findall(limpo)]
    vistos = []
    for link in links:
        limpo_link = html_mod.unescape(link.strip())
        if limpo_link and limpo_link not in vistos:
            vistos.append(limpo_link)
    return vistos


def ids_renderizados(raiz: Path, cache: dict) -> set:
    """Identificadores que a interface renderiza a partir do código."""
    if "ids" in cache:
        return cache["ids"]
    achados = set()
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames[:] = [d for d in dirnames if d not in IGNORAR_DIRETORIOS]
        for nome in filenames:
            if Path(nome).suffix.lower() in (
                ".js",
                ".jsx",
                ".ts",
                ".tsx",
                ".vue",
                ".svelte",
                ".mjs",
            ):
                try:
                    texto = (Path(dirpath) / nome).read_text(
                        encoding="utf-8", errors="ignore"
                    )
                except OSError:
                    continue  # arquivo ilegivel pulado na coleta de ids, declarado aqui
                achados |= {a.lower() for a in RE_ID.findall(texto)}
                achados |= {
                    a.lower()
                    for a in re.findall(r"""\bid\s*:\s*["']([^"']+)["']""", texto)
                }
                # Rotas por hash (location.hash): #verificar é tela,
                # não âncora; o nome comparado à rota é o destino.
                achados |= {
                    a.lower()
                    for a in re.findall(
                        r"""\b(?:rota|route|hash)\s*===?\s*["']#?([\w/-]+)["']""", texto
                    )
                }
    cache["ids"] = achados
    return achados


def arquivos_vitrine(raiz: Path) -> list:
    achados = []
    for dirpath, dirnames, filenames in os.walk(raiz):
        dirnames[:] = [d for d in dirnames if d not in IGNORAR_DIRETORIOS]
        for nome in sorted(filenames):
            caminho = Path(dirpath) / nome
            if caminho.suffix.lower() in EXTENSOES:
                achados.append(caminho)
    return sorted(achados)


def _host_privado(host: str) -> bool:
    """Guarda SSRF: IP privado, loopback ou link-local nunca é alvo."""
    host = (host or "").lower().strip("[]")
    if host in ("localhost", "::1") or host.endswith((".local", ".internal")):
        return True
    partes = host.split(".")
    if len(partes) == 4 and all(parte.isdigit() for parte in partes):
        a, b = int(partes[0]), int(partes[1])
        return (
            a in (0, 10, 127)
            or (a == 172 and 16 <= b <= 31)
            or (a == 192 and b == 168)
            or (a == 169 and b == 254)  # link-local / metadados de nuvem
        )
    return False


def conferir_externo(url: str, timeout: float, tentativas: int):
    """Retorna (estado, detalhe): ok, morto ou aviso, com tentativas.

    Allowlist de esquema (só http/https) e guarda SSRF contra host
    privado/loopback/link-local antes de qualquer requisição: o
    verificador confere link público da vitrine, nunca a rede interna.
    """
    ultimo = "sem resposta"
    partes_iniciais = urllib.parse.urlsplit(url)
    if partes_iniciais.scheme not in ("http", "https") or _host_privado(
        partes_iniciais.hostname or ""
    ):
        return "aviso", "fora da allowlist http/https pública (guarda SSRF)"
    partes_url = urllib.parse.urlsplit(url)
    url = urllib.parse.urlunsplit(
        (
            partes_url.scheme,
            partes_url.netloc.encode("idna").decode("ascii"),
            urllib.parse.quote(partes_url.path),
            urllib.parse.quote(partes_url.query, safe="=&%+"),
            "",
        )
    )
    for numero in range(1, tentativas + 1):
        for metodo in ("HEAD", "GET"):
            pedido = urllib.request.Request(
                url,
                method=metodo,
                headers={
                    "User-Agent": "check-links/1.0 (integridade de links)",
                    "Range": "bytes=0-0",
                }
                if metodo == "GET"
                else {"User-Agent": "check-links/1.0 (integridade de links)"},
            )
            # Abridor restrito: só handlers HTTP/HTTPS existem, então
            # file:// e qualquer outro esquema são impossíveis por
            # construção, além da allowlist e da guarda SSRF acima.
            abridor = urllib.request.OpenerDirector()
            abridor.add_handler(urllib.request.HTTPHandler())
            abridor.add_handler(urllib.request.HTTPSHandler())
            abridor.add_handler(urllib.request.HTTPRedirectHandler())
            abridor.add_handler(urllib.request.HTTPDefaultErrorHandler())
            abridor.add_handler(urllib.request.HTTPErrorProcessor())
            try:
                with abridor.open(pedido, timeout=timeout) as resp:
                    return "ok", f"HTTP {resp.status} na tentativa {numero}"
            except urllib.error.HTTPError as erro:
                ultimo = f"HTTP {erro.code} na tentativa {numero}"
                if erro.code in (404, 410):
                    if metodo == "GET":
                        return "morto", ultimo
                    continue
                if erro.code in (401, 403, 405, 429) and metodo == "HEAD":
                    continue
                break
            except (OSError, ValueError, http.client.HTTPException) as erro:
                ultimo = f"{type(erro).__name__}: {erro} na tentativa {numero}"
                break
        if numero < tentativas:
            time.sleep(min(2**numero, 8))
    return "aviso", f"sem confirmação após {tentativas} tentativas ({ultimo})"


def conferir(raiz: Path, offline: bool, timeout: float, tentativas: int):
    erros, avisos, externos_vistos = [], [], {}
    cache_ancoras: dict = {}
    total = internos = externos = ignorados = 0
    for arquivo in arquivos_vitrine(raiz):
        texto = arquivo.read_text(encoding="utf-8", errors="ignore")
        relativo = arquivo.relative_to(raiz)
        for link in extrair_links(texto):
            total += 1
            if link.startswith(("mailto:", "tel:", "data:", "javascript:", "#!")):
                ignorados += 1
                continue
            if any(marca in link for marca in ("%BASE_URL%", "{{", "}}", "${", "<%")):
                # Marcador substituído pelo build ou pelo motor de
                # template: não é destino de arquivo da vitrine.
                ignorados += 1
                avisos.append(
                    f"{relativo}: marcador de template reconhecido: {link[:60]}"
                )
                continue
            if re.match(r"^/(api|v\d+)(/|$)", link):
                # Rota servida pelo backend em execução, não arquivo.
                ignorados += 1
                avisos.append(
                    f"{relativo}: rota de API em execução reconhecida: {link}"
                )
                continue
            partes = urllib.parse.urlsplit(link)
            if partes.scheme in ("http", "https"):
                externos += 1
                if "canarytokens" in partes.netloc:
                    ignorados += 1
                    avisos.append(
                        f"{relativo}: canário reconhecido e nunca acessado: {link}"
                    )
                    continue
                if (partes.hostname or "").startswith(
                    ("sua-empresa.", "seu-", "sua-", "exemplo.")
                ):
                    # Exemplo de documentação (sua-empresa...): não é
                    # destino real da vitrine.
                    ignorados += 1
                    avisos.append(f"{relativo}: host de exemplo reconhecido: {link}")
                    continue
                if partes.hostname in (
                    "localhost",
                    "127.0.0.1",
                    "example.com",
                    "example.org",
                    "example.net",
                ) or (partes.hostname or "").endswith(".invalid"):
                    ignorados += 1
                    continue
                if offline:
                    continue
                if link not in externos_vistos:
                    externos_vistos[link] = conferir_externo(link, timeout, tentativas)
                estado, detalhe = externos_vistos[link]
                if estado == "morto":
                    erros.append(f"{relativo}: link externo morto ({detalhe}): {link}")
                elif estado == "aviso":
                    avisos.append(f"{relativo}: externo {detalhe}: {link}")
                continue
            if partes.scheme:
                ignorados += 1
                continue
            internos += 1
            if partes.fragment.startswith("/") and not partes.path:
                ignorados += 1
                avisos.append(
                    f"{relativo}: rota interna da aplicação reconhecida: {link}"
                )
                continue
            caminho_bruto = urllib.parse.unquote(partes.path)
            if not caminho_bruto:
                destino = arquivo
            elif caminho_bruto.startswith("/"):
                resto = caminho_bruto.lstrip("/")
                if resto == raiz.name or resto.startswith(raiz.name + "/"):
                    resto = resto[len(raiz.name) :].lstrip("/")
                destino = raiz / resto if resto else raiz
            else:
                destino = arquivo.parent / caminho_bruto
            try:
                destino_resolvido = destino.resolve()
            except OSError:
                destino_resolvido = destino
            if not destino_resolvido.exists():
                # Resolução igual à do build e à do GitHub: ativo
                # servido a partir de public/, caminho absoluto a
                # partir da pasta da página e página gerada a
                # partir de Markdown contam quando a fonte existe.
                resto = caminho_bruto.lstrip("./").lstrip("/")
                if resto.startswith(raiz.name + "/"):
                    resto = resto[len(raiz.name) + 1 :]
                candidatos = [
                    Path(str(destino_resolvido) + ".md"),
                    arquivo.parent / "public" / resto,
                    raiz / "public" / resto,
                    arquivo.parent / resto,
                    raiz / resto,
                    raiz / "web" / "public" / resto,
                    raiz / "web" / resto,
                    raiz / "src" / resto,
                ]
                achado = next((c for c in candidatos if c.exists()), None)
                if achado is not None:
                    destino_resolvido = achado.resolve()
                else:
                    erros.append(f"{relativo}: destino interno inexistente: {link}")
                    continue
            if (
                partes.fragment
                and destino_resolvido.is_file()
                and destino_resolvido.suffix.lower() in EXTENSOES
            ):
                ancora = urllib.parse.unquote(partes.fragment).lower()
                if ancora not in ancoras_de(
                    destino_resolvido, cache_ancoras
                ) and ancora not in ids_renderizados(raiz, cache_ancoras):
                    erros.append(f"{relativo}: âncora inexistente: {link}")
    return erros, avisos, (total, internos, externos, ignorados)


def auto_teste() -> int:
    with tempfile.TemporaryDirectory(prefix="check-links-fixture-") as tmp:
        raiz = Path(tmp)
        (raiz / "docs").mkdir()
        (raiz / "docs" / "guia.md").write_text(
            "# Guia de uso\n\n## Instalação rápida\n\nTexto.\n", encoding="utf-8"
        )
        (raiz / "README.md").write_text(
            "# Fixture\n\n"
            "[guia íntegro](docs/guia.md#instalacao-rapida)\n\n"
            "[quebrado](docs/nao-existe.md)\n\n"
            "[âncora quebrada](docs/guia.md#secao-ausente)\n\n"
            "![imagem ausente](assets/ausente.png)\n",
            encoding="utf-8",
        )
        erros, _avisos, _totais = conferir(raiz, offline=True, timeout=5, tentativas=1)
        esperado = ("nao-existe.md", "secao-ausente", "ausente.png")
        faltou = [item for item in esperado if not any(item in erro for erro in erros)]
        if faltou or len(erros) != 3:
            print("AUTO-TESTE REPROVADO: detector não pegou a fixture.")
            for erro in erros:
                print("  " + erro)
            if faltou:
                print("  não detectado: " + ", ".join(faltou))
            return 1
        print(
            "AUTO-TESTE APROVADO: link quebrado, âncora quebrada e "
            "imagem ausente reprovados; link íntegro aprovado."
        )
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Integridade de links (A174).")
    parser.add_argument("--root", default=".", help="raiz do repositório")
    parser.add_argument(
        "--offline", action="store_true", help="confere só destinos internos e âncoras"
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="tentativas por URL externa antes do veredito",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="prova o detector com fixture de link quebrado",
    )
    args = parser.parse_args()
    if args.self_test:
        return auto_teste()
    raiz = Path(args.root).resolve()
    erros, avisos, (total, internos, externos, ignorados) = conferir(
        raiz,
        offline=args.offline,
        timeout=args.timeout,
        tentativas=max(1, args.retries),
    )
    for aviso in avisos:
        print("AVISO: " + aviso)
    for erro in erros:
        print("ERRO: " + erro)
    print(
        f"Links conferidos: {total} no total, {internos} internos, "
        f"{externos} externos, {ignorados} ignorados com registro; "
        f"{len(erros)} erro(s), {len(avisos)} aviso(s)."
    )
    if erros:
        print("REPROVADO: corrija o link morto na mesma passada.")
        return 1
    print(
        "APROVADO: nenhum link interno morto e nenhum externo definitivamente ausente."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
