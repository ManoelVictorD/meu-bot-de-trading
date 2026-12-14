"""Testes da reconciliação de ordens abertas (fail-closed, 14/12/2026).

Cobre ``fetch_open_orders``/``fetch_order_by_client_id``
(``exchange_connector``) e ``_ordem_aberta_existente`` (``bot_trading``):
antes de enviar uma ordem nova, o bot verifica se já existe uma ordem
aberta do mesmo par e lado na exchange — se o envio anterior falhou por
rede DEPOIS de aceito, a ordem existente é adotada em vez de duplicar a
posição. Erro de consulta LEVANTA ``ExchangeQueryError`` (nunca vira
lista vazia): quem chama não envia ordem neste ciclo. A persistência/
idempotência em si é coberta em ``tests/test_position_store.py``.

Nenhum teste toca em rede nem em dinheiro real: a exchange é falsa.

Roda com:  python -m pytest tests/test_exchange_connector.py -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ccxt  # noqa: E402

import bot_trading  # noqa: E402
import exchange_connector  # noqa: E402


class FakeExchange:
    """Exchange falsa: ordens abertas controladas pelo teste."""

    def __init__(self, open_orders=None, raise_on_open_orders=None):
        self._open_orders = list(open_orders or [])
        self._raise = raise_on_open_orders
        self.fetch_order_calls = []
        self.fetch_order_result = {"id": "1", "status": "open"}
        self.raise_on_fetch_order = None
        self.create_calls = []

    def fetch_open_orders(self, symbol):
        if self._raise is not None:
            raise self._raise
        return list(self._open_orders)

    def fetch_order(self, order_id, symbol, params=None):
        self.fetch_order_calls.append((order_id, symbol, params))
        if self.raise_on_fetch_order is not None:
            raise self.raise_on_fetch_order
        return self.fetch_order_result

    def load_markets(self):
        return {}

    def market(self, symbol):
        return {"limits": {"amount": {"min": 0.00001},
                           "cost": {"min": 10.0}},
                "precision": {"amount": 6}}

    def amount_to_precision(self, symbol, amount):
        return str(amount)

    def price_to_precision(self, symbol, price):
        return str(price)

    def create_limit_buy_order(self, symbol, amount, price, params=None):
        self.create_calls.append(("buy", symbol, amount, price, params))
        return {"id": "100", "status": "open"}

    def create_limit_sell_order(self, symbol, amount, price, params=None):
        self.create_calls.append(("sell", symbol, amount, price, params))
        return {"id": "101", "status": "open"}


class TestFetchOpenOrders(unittest.TestCase):
    def test_devolve_ordens_abertas(self):
        exchange = FakeExchange(
            open_orders=[
                {"id": "1", "symbol": "BTC/USDT", "side": "buy",
                 "amount": 0.001, "price": 100000.0, "status": "open"},
                {"id": "2", "symbol": "BTC/USDT", "side": "sell",
                 "amount": 0.001, "price": 103000.0, "status": "open"},
            ]
        )
        orders = exchange_connector.fetch_open_orders(exchange, "BTC/USDT")
        self.assertEqual([o["id"] for o in orders], ["1", "2"])

    def test_erro_de_rede_levanta_fail_closed(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.NetworkError("timeout")
        )
        with self.assertRaises(exchange_connector.ExchangeQueryError):
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT")

    def test_erro_da_exchange_levanta_fail_closed(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.ExchangeError("bad symbol")
        )
        with self.assertRaises(exchange_connector.ExchangeQueryError):
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT")

    def test_entrada_malformada_levanta_fail_closed(self):
        # Filtrar em silêncio poderia esconder justamente a nossa ordem.
        exchange = FakeExchange(open_orders=["lixo", None, {"id": "9", "side": "buy"}])
        with self.assertRaises(exchange_connector.ExchangeQueryError):
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT")

    def test_vazio_definitivo_devolve_lista_vazia(self):
        exchange = FakeExchange(open_orders=[])
        self.assertEqual(
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT"), []
        )


class TestOrdemAbertaExistente(unittest.TestCase):
    def test_encontra_compra_aberta(self):
        exchange = FakeExchange(
            open_orders=[
                {"id": "7", "symbol": "BTC/USDT", "side": "buy",
                 "amount": 0.001, "price": 100000.0, "status": "open"},
            ]
        )
        ordem = bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "buy")
        self.assertIsNotNone(ordem)
        self.assertEqual(ordem["id"], "7")

    def test_ignora_lado_diferente(self):
        exchange = FakeExchange(
            open_orders=[
                {"id": "7", "symbol": "BTC/USDT", "side": "sell",
                 "amount": 0.001, "price": 103000.0, "status": "open"},
            ]
        )
        self.assertIsNone(
            bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "buy")
        )

    def test_sem_ordens_abertas_devolve_none(self):
        exchange = FakeExchange(open_orders=[])
        self.assertIsNone(
            bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "sell")
        )

    def test_falha_na_consulta_propaga_fail_closed(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.NetworkError("timeout")
        )
        with self.assertRaises(exchange_connector.ExchangeQueryError):
            bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "buy")

    def test_lado_insensivel_a_maiusculas(self):
        exchange = FakeExchange(
            open_orders=[
                {"id": "8", "symbol": "BTC/USDT", "side": "BUY",
                 "amount": 0.001, "price": 100000.0, "status": "open"},
            ]
        )
        ordem = bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "buy")
        self.assertIsNotNone(ordem)
        self.assertEqual(ordem["id"], "8")


class TestClientOrderIdEConsulta(unittest.TestCase):
    def test_execute_envia_new_client_order_id(self):
        exchange = FakeExchange()
        order = exchange_connector.execute_limit_order(
            exchange, "BTC/USDT", "buy", 0.001, 100000.0,
            client_order_id="mbt-abc",
        )
        self.assertEqual(order["id"], "100")
        self.assertEqual(
            exchange.create_calls[0][4], {"newClientOrderId": "mbt-abc"}
        )

    def test_fetch_by_client_id_usa_orig_client_order_id(self):
        exchange = FakeExchange()
        order = exchange_connector.fetch_order_by_client_id(
            exchange, "mbt-abc", "BTC/USDT"
        )
        self.assertEqual(order["id"], "1")
        self.assertEqual(
            exchange.fetch_order_calls[0][2],
            {"origClientOrderId": "mbt-abc"},
        )

    def test_fetch_by_client_id_inexistente_definitivo_none(self):
        exchange = FakeExchange()
        exchange.raise_on_fetch_order = ccxt.OrderNotFound("não existe")
        self.assertIsNone(
            exchange_connector.fetch_order_by_client_id(
                exchange, "mbt-abc", "BTC/USDT"
            )
        )

    def test_fetch_by_client_id_erro_de_rede_levanta(self):
        exchange = FakeExchange()
        exchange.raise_on_fetch_order = ccxt.NetworkError("timeout")
        with self.assertRaises(exchange_connector.ExchangeQueryError):
            exchange_connector.fetch_order_by_client_id(
                exchange, "mbt-abc", "BTC/USDT"
            )


if __name__ == "__main__":
    unittest.main()
