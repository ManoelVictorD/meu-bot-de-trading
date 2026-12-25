"""Injeção de falha de rede repetível (baseline A132).

Equivalente gratuito e sem dependência externa ao toxiproxy para a
superfície deste repositório: sobe um servidor HTTP local descartável
e simula latência, corte de conexão e timeout, provando o
comportamento esperado do cliente de referência:

* latência dentro do limite ainda entrega a resposta;
* corte de conexão é repetido com retry limitado e depois entrega;
* timeout estoura no limite declarado, sem travar para sempre;
* esgotadas as tentativas, a falha é visível (exceção nomeada),
  nunca sucesso silencioso nem degradação escondida.

Uso: python3 scripts/falha-rede-check.py
Sai com código 1 se qualquer comportamento divergir do esperado.
"""

from __future__ import annotations

import http.server
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

TENTATIVAS_MAX = 3


class FalhaDeRedeVisivel(RuntimeError):
    """Degradação visível: a falha chega a quem chamou, nomeada."""


class Manipulador(http.server.BaseHTTPRequestHandler):
    cortes_restantes = 2

    def log_message(self, *args):  # silêncio: saída é só o veredito
        pass

    def do_GET(self):
        alvo = self.path
        if alvo == "/latencia":
            time.sleep(0.4)  # toxic de latência simulado
            corpo = b'{"ok": true, "via": "latencia"}'
        elif alvo == "/corte":
            if Manipulador.cortes_restantes > 0:
                Manipulador.cortes_restantes -= 1
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            corpo = b'{"ok": true, "via": "apos_corte"}'
        elif alvo == "/lento":
            time.sleep(3)  # além do timeout declarado do cliente
            corpo = b'{"ok": true, "via": "tarde_demais"}'
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


def buscar_com_retry(url: str, timeout: float) -> bytes:
    """Retry com limite; esgotado o limite, falha visível nomeada."""
    # Allowlist SSRF: este verificador só fala com o servidor local
    # descartável que ele mesmo subiu em 127.0.0.1, nunca com a rede.
    if not url.startswith("http://127.0.0.1:"):
        raise FalhaDeRedeVisivel(f"URL fora da allowlist local: {url}")
    ultimo_erro: Exception | None = None
    for tentativa in range(1, TENTATIVAS_MAX + 1):
        # Abridor restrito: só o handler HTTP existe, então file://
        # e qualquer outro esquema são impossíveis por construção,
        # além da allowlist 127.0.0.1 conferida acima.
        abridor = urllib.request.OpenerDirector()
        abridor.add_handler(urllib.request.HTTPHandler())
        abridor.add_handler(urllib.request.HTTPDefaultErrorHandler())
        abridor.add_handler(urllib.request.HTTPErrorProcessor())
        try:
            with abridor.open(url, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as erro:
            ultimo_erro = erro
            if tentativa < TENTATIVAS_MAX:
                time.sleep(0.1 * tentativa)
    raise FalhaDeRedeVisivel(
        f"sem resposta após {TENTATIVAS_MAX} tentativas: {ultimo_erro}"
    )


def main() -> int:
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manipulador)
    porta = servidor.server_address[1]
    fio = threading.Thread(target=servidor.serve_forever, daemon=True)
    fio.start()
    base = f"http://127.0.0.1:{porta}"
    falhas = []
    try:
        corpo = buscar_com_retry(base + "/latencia", timeout=2)
        if b"latencia" not in corpo:
            falhas.append("latência dentro do limite não entregou a resposta")
        corpo = buscar_com_retry(base + "/corte", timeout=2)
        if b"apos_corte" not in corpo:
            falhas.append("corte de conexão não foi superado pelo retry limitado")
        inicio = time.monotonic()
        try:
            buscar_com_retry(base + "/lento", timeout=0.5)
            falhas.append("timeout não estourou: resposta lenta foi aceita")
        except FalhaDeRedeVisivel:
            decorrido = time.monotonic() - inicio
            if decorrido > 5:
                falhas.append(
                    f"timeout demorou demais para falhar visível: {decorrido:.1f}s"
                )
    finally:
        servidor.shutdown()
        servidor.server_close()
    if falhas:
        for falha in falhas:
            print("ERRO: " + falha)
        print("REPROVADO: injeção de falha de rede divergiu do esperado.")
        return 1
    print(
        "APROVADO: simula latência, corte e timeout; retry limitado, "
        "timeout no limite declarado e degradação visível provados."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
