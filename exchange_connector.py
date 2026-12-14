"""Conexão com a Binance via CCXT e execução de ordens.

Segurança (não negociável neste módulo):
- As chaves de API são lidas SOMENTE de variáveis de ambiente
  (``BINANCE_API_KEY`` / ``BINANCE_API_SECRET``, carregadas de ``.env`` via
  python-dotenv). Nunca há chave escrita no código.
- ``BINANCE_TESTNET`` tem padrão ``true``: sem configuração explícita o bot
  opera no ambiente de testes da Binance (sandbox). Dinheiro real só é usado
  quando o usuário define ``BINANCE_TESTNET=false`` de forma consciente.
- Quantidades e preços são formatados com a precisão exigida pela exchange
  (``amount_to_precision`` / ``price_to_precision``) e validados contra os
  limites mínimos do par antes de qualquer ordem ser enviada.
- Nenhuma mensagem de erro/log inclui valores de chaves.
"""

from __future__ import annotations

import logging
import math
import os
from typing import Any, Optional

import ccxt
from dotenv import load_dotenv

from utils import get_env_bool

load_dotenv()

logger = logging.getLogger("trading_bot.exchange")


class ExchangeQueryError(RuntimeError):
    """Consulta à exchange falhou — erro NUNCA é lista vazia/inexistência.

    Quem reconcilia (``position_store``) trata isto como fail-closed:
    nenhuma ordem nova é enviada no ciclo em que a consulta falhou.
    """


def get_binance_conn(*, require_keys: bool = True) -> ccxt.binance:
    """Cria a conexão autenticada com a Binance.

    Args:
        require_keys: quando True (padrão), falha rápido com erro claro se as
            chaves não estiverem definidas. Em modo DRY_RUN o bot pode operar
            sem chaves (apenas dados públicos), por isso o chamador pode
            passar ``require_keys=False``.

    Por padrão a conexão usa o ambiente de testes (testnet/sandbox). Para
    operar com dinheiro real, defina explicitamente ``BINANCE_TESTNET=false``.
    """
    api_key = os.getenv("BINANCE_API_KEY")
    api_secret = os.getenv("BINANCE_API_SECRET")

    if require_keys and (not api_key or not api_secret):
        raise ValueError(
            "BINANCE_API_KEY e BINANCE_API_SECRET não estão definidas. "
            "Copie .env.example para .env e preencha suas chaves da Binance "
            "(crie-as em https://www.binance.com/pt-BR/my/settings/api-management, "
            "sem permissão de saque). O arquivo .env nunca deve ser commitado."
        )

    testnet = get_env_bool("BINANCE_TESTNET", True)
    exchange = ccxt.binance(
        {
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            # Timeout explícito de 10 s (camada adicional 2026-12-06):
            # é o padrão do CCXT, mas agora está declarado — nenhuma
            # chamada à exchange pode ficar pendurada indefinidamente.
            "timeout": 10000,
        }
    )
    if testnet:
        exchange.set_sandbox_mode(True)
        logger.info("Conectado à Binance em modo TESTNET (sandbox, sem dinheiro real).")
    else:
        logger.warning(
            "Conectado à Binance em modo MAINNET (dinheiro real). "
            "Confirme que DRY_RUN=false é intencional."
        )
    return exchange


def get_usdt_brl_rate(exchange: ccxt.binance) -> Optional[float]:
    """Retorna a cotação USDT/BRL (último preço) ou None em caso de falha."""
    try:
        ticker = exchange.fetch_ticker("USDT/BRL")
        return float(ticker["last"])
    except (ccxt.NetworkError, ccxt.ExchangeError, KeyError, TypeError, ValueError) as exc:
        logger.error("Falha ao obter taxa USDT/BRL: %s", exc)
        return None


def get_market_limits(exchange: ccxt.binance, symbol: str) -> dict[str, Any]:
    """Carrega os limites do par (quantidade mínima, valor mínimo da ordem).

    Retorna dict vazio se os limites não puderem ser carregados — nesse
    caso ``validate_order`` REJEITA a ordem (fail-closed, passada 4):
    sem os limites não há como provar que a ordem respeita o mínimo do
    par, e enviar "no escuro" validaria só quantidade/preço > 0.
    """
    try:
        exchange.load_markets()
        market = exchange.market(symbol)
        limits = market.get("limits", {}) or {}
        return {
            "min_amount": (limits.get("amount") or {}).get("min"),
            "min_cost": (limits.get("cost") or {}).get("min"),
            "precision_amount": market.get("precision", {}).get("amount"),
        }
    except (ccxt.NetworkError, ccxt.ExchangeError, KeyError) as exc:
        logger.warning("Não foi possível carregar limites do par %s: %s", symbol, exc)
        return {}


def validate_order(exchange: ccxt.binance, symbol: str, quantity: float, price: float) -> tuple[bool, str]:
    """Valida quantidade/preço contra os limites mínimos da exchange.

    Retorna (True, "") se a ordem é válida, ou (False, motivo) caso contrário.
    """
    # Teste adversário (A21, 2026-12-07): NaN passa por TODAS as
    # comparações (``nan <= 0`` é False, ``nan < mínimo`` é False) —
    # sem este check, uma quantidade NaN (ex.: preço corrompido no
    # cálculo) seria considerada válida e a ordem seria enviada.
    if not (math.isfinite(quantity) and math.isfinite(price)):
        return False, (
            f"Quantidade/preço deve ser um número finito "
            f"(recebido qty={quantity}, price={price})."
        )
    if quantity <= 0:
        return False, f"Quantidade inválida: {quantity} (deve ser > 0)."
    if price <= 0:
        return False, f"Preço inválido: {price} (deve ser > 0)."

    limits = get_market_limits(exchange, symbol)
    if not limits:
        # Fail-closed (passada 4): sem os limites não há como provar que a
        # ordem respeita o mínimo do par. A versão anterior registrava um
        # erro e SEGUIA validando só quantidade/preço > 0 — a camada de
        # validação era derrotada justo quando a exchange estava instável.
        # A exchange rejeitaria a ordem abaixo do mínimo de qualquer jeito,
        # mas a decisão de não enviar é do bot, não da exchange: a ordem
        # nem sai, e o operador vê o motivo no log em vez de um erro
        # genérico de envio. O ciclo do bot tenta de novo no próximo
        # candle, quando os limites voltarem.
        logger.error(
            "Limites do par %s não puderam ser carregados: ordem REJEITADA "
            "(fail-closed). Verifique a conexão com a exchange.",
            symbol,
        )
        return (
            False,
            f"Limites do par {symbol} indisponíveis — ordem rejeitada "
            "por segurança (fail-closed).",
        )
    min_amount = limits.get("min_amount")
    if min_amount is not None and quantity < float(min_amount):
        return (
            False,
            f"Quantidade {quantity} abaixo do mínimo do par {symbol} "
            f"({min_amount}). Aumente o capital ou o risco por operação.",
        )
    min_cost = limits.get("min_cost")
    if min_cost is not None and quantity * price < float(min_cost):
        return (
            False,
            f"Valor da ordem ${quantity * price:.2f} abaixo do mínimo do par "
            f"{symbol} (${float(min_cost):.2f}). Aumente o capital ou o risco.",
        )
    return True, ""


def execute_limit_order(
    exchange: ccxt.binance,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    client_order_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Envia uma ordem limite e retorna o dict da ordem, ou None em caso de erro.

    Quantidade e preço são formatados com a precisão da exchange antes do
    envio (o bug anterior calculava ``price_str`` e não o utilizava).
    A ordem é apenas ENVIADA aqui — a confirmação de execução (fill) é
    responsabilidade do chamador, via :func:`fetch_order_status`.

    ``client_order_id`` vira o ``newClientOrderId`` da Binance
    (determinístico/idempotente, ver ``position_store``): repetir o
    envio do mesmo ciclo com o mesmo id não cria uma segunda ordem, e
    a ordem pode ser consultada por ele antes de qualquer reenvio.
    Retorno None é AMBÍGUO (a exchange pode ter aceitado e a resposta
    se perdido) — o chamador reconcilia por clientOrderId, nunca
    reenvia no escuro.
    """
    if side not in ("buy", "sell"):
        raise ValueError(f"Lado da ordem inválido: {side!r} (esperado 'buy' ou 'sell').")

    is_valid, reason = validate_order(exchange, symbol, quantity, price)
    if not is_valid:
        logger.error("Ordem %s %s rejeitada antes do envio: %s", side.upper(), symbol, reason)
        return None

    try:
        quantity_str = exchange.amount_to_precision(symbol, quantity)
        price_str = exchange.price_to_precision(symbol, price)
        params = (
            {"newClientOrderId": client_order_id} if client_order_id else {}
        )
        if side == "buy":
            order = exchange.create_limit_buy_order(
                symbol, float(quantity_str), float(price_str), params
            )
        else:
            order = exchange.create_limit_sell_order(
                symbol, float(quantity_str), float(price_str), params
            )
        logger.info(
            "Ordem %s enviada: %s %s a %s (id=%s).",
            side.upper(),
            quantity_str,
            symbol,
            price_str,
            order.get("id"),
        )
        return order
    except (ccxt.InsufficientFunds, ccxt.InvalidOrder, ccxt.ExchangeError, ccxt.NetworkError) as exc:
        logger.error("Erro ao enviar ordem %s %s: %s", side.upper(), symbol, exc)
        return None


def fetch_order_status(exchange: ccxt.binance, order_id: str, symbol: str) -> Optional[str]:
    """Retorna o status atual de uma ordem ('closed', 'open', 'canceled', ...)."""
    try:
        order = exchange.fetch_order(order_id, symbol)
        return str(order.get("status"))
    except (ccxt.NetworkError, ccxt.ExchangeError, KeyError) as exc:
        logger.warning("Não foi possível consultar a ordem %s: %s", order_id, exc)
        return None


def fetch_open_orders(exchange: ccxt.binance, symbol: str) -> list[dict[str, Any]]:
    """Lista as ordens ABERTAS do par. Erro levanta ExchangeQueryError.

    Fail-closed (auditoria 14/12): a versão anterior devolvia ``[]`` em
    erro de rede/API e o chamador enviava uma ordem nova — exatamente a
    duplicidade que a reconciliação deveria evitar. Lista vazia aqui
    significa, com certeza, "nenhuma ordem aberta"; "não sei" é exceção.
    Resposta malformada (não-lista ou item não-dict) também é erro:
    filtrar em silêncio poderia esconder justamente a nossa ordem.
    """
    try:
        orders = exchange.fetch_open_orders(symbol)
    except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
        raise ExchangeQueryError(
            f"Não foi possível listar ordens abertas de {symbol}: {exc}"
        ) from exc
    if orders is None:
        return []
    if not isinstance(orders, list) or any(
        not isinstance(o, dict) for o in orders
    ):
        raise ExchangeQueryError(
            f"Resposta malformada de ordens abertas de {symbol}."
        )
    return orders


def fetch_order_by_client_id(
    exchange: ccxt.binance, client_order_id: str, symbol: str
) -> Optional[dict[str, Any]]:
    """Consulta uma ordem pelo ``newClientOrderId`` enviado.

    Retorna o dict da ordem, ou None SOMENTE em inexistência definitiva
    (``OrderNotFound``). Qualquer outro erro levanta
    :class:`ExchangeQueryError` — o chamador não reenvia sem saber.
    """
    try:
        order = exchange.fetch_order(
            client_order_id, symbol, {"origClientOrderId": client_order_id}
        )
    except ccxt.OrderNotFound:
        return None
    except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
        raise ExchangeQueryError(
            f"Consulta por clientOrderId falhou em {symbol}: {exc}"
        ) from exc
    if not isinstance(order, dict):
        raise ExchangeQueryError(
            f"Resposta malformada na consulta por clientOrderId em {symbol}."
        )
    return order


def fetch_order_by_id(
    exchange: ccxt.binance, order_id: str, symbol: str
) -> Optional[dict[str, Any]]:
    """Consulta uma ordem pelo id da exchange (mesmo contrato acima)."""
    try:
        order = exchange.fetch_order(order_id, symbol)
    except ccxt.OrderNotFound:
        return None
    except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
        raise ExchangeQueryError(
            f"Consulta da ordem {order_id} falhou em {symbol}: {exc}"
        ) from exc
    if not isinstance(order, dict):
        raise ExchangeQueryError(
            f"Resposta malformada na consulta da ordem em {symbol}."
        )
    return order


def cancel_order(exchange: ccxt.binance, order_id: str, symbol: str) -> bool:
    """Cancela uma ordem aberta. Retorna True se cancelada (ou já inexistente)."""
    try:
        exchange.cancel_order(order_id, symbol)
        logger.info("Ordem %s cancelada.", order_id)
        return True
    except (ccxt.OrderNotFound, ccxt.InvalidOrder):
        logger.info("Ordem %s já não existe (preenchida ou cancelada).", order_id)
        return True
    except (ccxt.NetworkError, ccxt.ExchangeError) as exc:
        logger.error("Falha ao cancelar ordem %s: %s", order_id, exc)
        return False
