"""Testes da reconciliação de ordens abertas (pente fino final 2026-12-06).

Cobre ``fetch_open_orders`` (``exchange_connector``) e
``_ordem_aberta_existente`` (``bot_trading``): antes de enviar uma
ordem nova, o bot verifica se já existe uma ordem aberta do mesmo
par e lado na exchange — se o envio anterior falhou por rede DEPOIS
de aceito, a ordem existente é adotada em vez de duplicar a posição.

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

    def fetch_open_orders(self, symbol):
        if self._raise is not None:
            raise self._raise
        return list(self._open_orders)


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

    def test_erro_de_rede_devolve_lista_vazia(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.NetworkError("timeout")
        )
        self.assertEqual(
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT"), []
        )

    def test_erro_da_exchange_devolve_lista_vazia(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.ExchangeError("bad symbol")
        )
        self.assertEqual(
            exchange_connector.fetch_open_orders(exchange, "BTC/USDT"), []
        )

    def test_descarta_entradas_que_nao_sao_dict(self):
        exchange = FakeExchange(open_orders=["lixo", None, {"id": "9", "side": "buy"}])
        orders = exchange_connector.fetch_open_orders(exchange, "BTC/USDT")
        self.assertEqual([o["id"] for o in orders], ["9"])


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

    def test_falha_na_consulta_devolve_none(self):
        exchange = FakeExchange(
            raise_on_open_orders=ccxt.NetworkError("timeout")
        )
        self.assertIsNone(
            bot_trading._ordem_aberta_existente(exchange, "BTC/USDT", "buy")
        )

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


if __name__ == "__main__":
    unittest.main()
