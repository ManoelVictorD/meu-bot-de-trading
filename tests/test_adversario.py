"""Teste adversário — meu-bot-de-trading (A21, baseline v2.3).

Entradas hostis, malformadas e absurdas contra as funções que decidem
dinheiro: estratégia (quantidade, stop, alvo), validação e envio de
ordens, leitura de configuração (.env) e resolução do modelo. O sistema
deve REJEITAR com erro (ou devolver "sem ordem") — nunca enviar ordem
errada, nunca operar com valor absurdo e nunca vazar segredo em log.

Nenhum teste toca em rede nem em dinheiro real: a exchange é falsa
(``FakeExchange``) e o MLflow é falso. Roda com:
``python -m pytest tests/test_adversario.py -v`` (o job ``test`` do CI
instala o ``requirements.txt`` completo; localmente basta ``ccxt`` +
``python-dotenv`` para os testes de ``exchange_connector`` — estratégia,
``utils`` e ``model_registry`` só usam a biblioteca padrão).
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ccxt  # noqa: E402

import exchange_connector  # noqa: E402
import model_registry  # noqa: E402
import strategy  # noqa: E402
import utils  # noqa: E402


class FakeExchange:
    """Exchange falsa: limites e ordens controlados pelo teste."""

    def __init__(self, limits=None, raise_on_market=None):
        self._limits = limits if limits is not None else {
            "min_amount": 0.00001, "min_cost": 10.0, "precision_amount": 5,
        }
        self._raise = raise_on_market
        self.sent_orders = []

    def load_markets(self):
        if self._raise is not None:
            raise self._raise

    def market(self, symbol):
        if self._raise is not None:
            raise self._raise
        if symbol != "BTC/USDT":
            raise ccxt.BadSymbol(f"Unknown market {symbol!r}")
        return {
            "limits": {
                "amount": {"min": self._limits["min_amount"]},
                "cost": {"min": self._limits["min_cost"]},
            },
            "precision": {"amount": self._limits["precision_amount"]},
        }

    def amount_to_precision(self, symbol, amount):
        return f"{amount:.5f}"

    def price_to_precision(self, symbol, price):
        return f"{price:.2f}"

    def fetch_order(self, order_id, symbol):
        # A exchange real rejeita símbolo desconhecido e falha de rede:
        # a falsa reproduz isso — sem ela, o teste não distinguiria
        # "a validação barrou" de "a falsa aceitou qualquer coisa".
        if self._raise is not None:
            raise self._raise
        if symbol != "BTC/USDT":
            raise ccxt.BadSymbol(f"Unknown market {symbol!r}")
        raise ccxt.OrderNotFound(f"Order {order_id!r} not found")

    def cancel_order(self, order_id, symbol):
        if self._raise is not None:
            raise self._raise
        if symbol != "BTC/USDT":
            raise ccxt.BadSymbol(f"Unknown market {symbol!r}")
        raise ccxt.OrderNotFound(f"Order {order_id!r} not found")

    def create_limit_buy_order(self, symbol, quantity, price):
        if self._raise is not None:
            raise self._raise
        if symbol != "BTC/USDT":
            raise ccxt.BadSymbol(f"Unknown market {symbol!r}")
        self.sent_orders.append(("buy", symbol, quantity, price))
        return {"id": "fake-1", "status": "open"}

    def create_limit_sell_order(self, symbol, quantity, price):
        if self._raise is not None:
            raise self._raise
        if symbol != "BTC/USDT":
            raise ccxt.BadSymbol(f"Unknown market {symbol!r}")
        self.sent_orders.append(("sell", symbol, quantity, price))
        return {"id": "fake-2", "status": "open"}


class TestQuantidadeHostil(unittest.TestCase):
    """calculate_quantity: nenhum valor absurdo vira ordem."""

    def test_nan_e_inf_nao_viram_quantidade(self):
        for ruim in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                strategy.calculate_quantity(ruim, 0.01, 100000.0)
            with self.assertRaises(ValueError):
                strategy.calculate_quantity(1000.0, 0.01, ruim)
            with self.assertRaises(ValueError):
                strategy.calculate_quantity(1000.0, ruim, 100000.0)

    def test_risco_fora_da_faixa_rejeitado(self):
        for risco in (0.0, -0.01, 1.0, 1.5, float("nan")):
            with self.assertRaises(ValueError, msg=f"risco={risco}"):
                strategy.calculate_quantity(1000.0, risco, 100000.0)

    def test_stop_fora_da_faixa_rejeitado(self):
        for stop in (0.0, -0.015, 1.0, 2.0, float("nan")):
            with self.assertRaises(ValueError, msg=f"stop={stop}"):
                strategy.calculate_quantity(1000.0, 0.01, 100000.0, stop)

    def test_capital_absurdo_nao_estoura(self):
        qty = strategy.calculate_quantity(1e18, 0.01, 100000.0)
        self.assertTrue(math.isfinite(qty))
        self.assertGreater(qty, 0)

    def test_exchange_que_arredonda_para_cima_nao_aumenta_o_risco(self):
        """amount_to_precision que arredonda para cima não pode empurrar
        a perda acima do risco configurado: a quantidade é truncada."""
        class ArredondaParaCima(FakeExchange):
            def amount_to_precision(self, symbol, amount):
                return "0.00667"  # arredondado para cima a partir de 0,0066666

        qty = strategy.calculate_quantity(
            1000.0, 0.01, 100000.0, 0.015, ArredondaParaCima(), "BTC/USDT")
        self.assertLessEqual(qty, 0.00667)
        self.assertEqual(qty, 0.00666)

    def test_quantidade_menor_que_o_minimo_vira_zero(self):
        qty = strategy.calculate_quantity(0.01, 0.01, 100000.0)
        self.assertEqual(qty, 0.0)


class TestSinaisEStpsHostis(unittest.TestCase):
    def test_sinal_com_nan_e_seguro(self):
        # NaN não casa em nenhuma comparação: o resultado é HOLD (não opera).
        self.assertEqual(
            strategy.get_signal(float("nan"), 100000.0, 99000.0), "HOLD")
        self.assertEqual(
            strategy.get_signal(101000.0, float("nan"), 99000.0), "HOLD")

    def test_stop_e_alvo_rejeitam_entrada_invalida(self):
        for preco in (0.0, -100.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError, msg=f"preco={preco}"):
                strategy.stop_loss_price(preco, 0.015)
            with self.assertRaises(ValueError, msg=f"preco={preco}"):
                strategy.take_profit_price(preco, 0.03)
        for pct in (0.0, 1.0, -0.01, float("nan")):
            with self.assertRaises(ValueError, msg=f"pct={pct}"):
                strategy.stop_loss_price(100000.0, pct)

    def test_saida_com_preco_nan_nao_encerra_nem_abre(self):
        self.assertIsNone(
            strategy.check_exit(float("nan"), 100000.0, 0.015, 0.03))


class TestValidacaoEEnvioDeOrdem(unittest.TestCase):
    def test_lado_invalido_rejeitado_antes_de_qualquer_envio(self):
        ex = FakeExchange()
        for lado in ("BUY", "Buy", "buy; rm -rf /", "", "compra", None):
            with self.assertRaises((ValueError, TypeError), msg=f"lado={lado!r}"):
                exchange_connector.execute_limit_order(
                    ex, "BTC/USDT", lado, 0.001, 100000.0)
        self.assertEqual(ex.sent_orders, [])

    def test_quantidade_e_preco_invalidos_nao_enviam(self):
        ex = FakeExchange()
        for qty, price in ((0, 100000.0), (-0.001, 100000.0),
                           (float("nan"), 100000.0), (0.001, 0),
                           (0.001, -1.0), (0.001, float("nan"))):
            self.assertIsNone(
                exchange_connector.execute_limit_order(
                    ex, "BTC/USDT", "buy", qty, price),
                msg=f"qty={qty} price={price}")
        self.assertEqual(ex.sent_orders, [])

    def test_simbolo_desconhecido_ou_hostil_nao_envia_ordem(self):
        ex = FakeExchange()
        for simbolo in ("BTC/USDT'; DROP TABLE ordens; --", "ETH/USDT",
                        "BTC/USDT\x00", "", "BTC/USDT ", "btc/usdt"):
            self.assertIsNone(
                exchange_connector.execute_limit_order(
                    ex, simbolo, "buy", 0.001, 100000.0),
                msg=f"simbolo={simbolo!r}")
        self.assertEqual(ex.sent_orders, [])

    def test_limites_indisponiveis_nao_enviam_por_falha_da_exchange(self):
        """Sem os limites, a validação REJEITA a ordem (fail-closed,
        passada 4): a ordem nem é enviada. A versão anterior registrava
        um erro e seguia validando só quantidade/preço > 0 — este teste
        só passava porque a exchange falsa falhava também no envio."""
        ex = FakeExchange(raise_on_market=ccxt.NetworkError("timeout"))
        self.assertIsNone(
            exchange_connector.execute_limit_order(
                ex, "BTC/USDT", "buy", 0.001, 100000.0))
        self.assertEqual(ex.sent_orders, [])

    def test_limites_indisponiveis_rejeitam_mesmo_com_envio_ok(self):
        """O teste que distingue fail-closed de fail-open: a exchange
        falha SÓ no carregamento dos limites (load_markets), mas o envio
        funcionaria. Com fail-open a ordem sairia; com fail-closed, não."""

        class FakeExchangeSemLimites:
            def __init__(self):
                self.sent_orders = []

            def load_markets(self):
                raise ccxt.NetworkError("timeout")

            def market(self, symbol):
                raise ccxt.NetworkError("timeout")

            def amount_to_precision(self, symbol, amount):
                return f"{amount:.5f}"

            def price_to_precision(self, symbol, price):
                return f"{price:.2f}"

            def create_limit_buy_order(self, symbol, quantity, price):
                self.sent_orders.append(("buy", symbol, quantity, price))
                return {"id": "fake-1", "status": "open"}

        ex = FakeExchangeSemLimites()
        ok, motivo = exchange_connector.validate_order(
            ex, "BTC/USDT", 0.001, 100000.0)
        self.assertFalse(ok)
        self.assertIn("fail-closed", motivo)
        self.assertIsNone(
            exchange_connector.execute_limit_order(
                ex, "BTC/USDT", "buy", 0.001, 100000.0))
        self.assertEqual(ex.sent_orders, [])

    def test_quantidade_abaixo_do_minimo_bloqueada(self):
        ex = FakeExchange()
        ok, _ = exchange_connector.validate_order(ex, "BTC/USDT", 0.000001, 100000.0)
        self.assertFalse(ok)
        ok, _ = exchange_connector.validate_order(ex, "BTC/USDT", 0.00005, 100000.0)
        self.assertFalse(ok)  # 0,00005 * 100000 = US$ 5 < mínimo de US$ 10

    def test_id_de_ordem_hostil_nao_quebra_a_consulta(self):
        ex = FakeExchange()
        # fetch_order_status só repassa o id à exchange; a falsa nem o
        # implementa — o ponto é que o id hostil não é executado nem
        # interpolado em lugar nenhum (não há shell nem SQL aqui).
        self.assertIsNone(exchange_connector.fetch_order_status(
            ex, "1'; DROP TABLE ordens; --", "BTC/USDT"))
        # Ordem inexistente (ou já cancelada) é True por desenho: o
        # cancelamento é idempotente — o ponto é que o id hostil não é
        # executado nem interpolado em lugar nenhum (não há shell nem SQL).
        self.assertTrue(exchange_connector.cancel_order(
            ex, "../../etc/passwd", "BTC/USDT"))


class TestConfiguracaoHostil(unittest.TestCase):
    def test_env_float_com_lixo_falha_explicito(self):
        os.environ["TESTE_ADV_FLOAT"] = "abc"
        with self.assertRaises(ValueError):
            utils.get_env_float("TESTE_ADV_FLOAT", 0.01)
        os.environ["TESTE_ADV_FLOAT"] = ""
        self.assertEqual(utils.get_env_float("TESTE_ADV_FLOAT", 0.01), 0.01)
        del os.environ["TESTE_ADV_FLOAT"]

    def test_env_float_nan_e_inf_passam_mas_a_estrategia_barra(self):
        # float("NaN")/float("inf") são floats válidos: o get_env_float
        # não tem como saber que o valor é absurdo — a barreira é a
        # estratégia (calculate_quantity levanta ValueError, ver acima).
        os.environ["TESTE_ADV_FLOAT"] = "NaN"
        self.assertTrue(math.isnan(utils.get_env_float("TESTE_ADV_FLOAT", 0.01)))
        with self.assertRaises(ValueError):
            strategy.calculate_quantity(
                utils.get_env_float("TESTE_ADV_FLOAT", 0.01), 0.01, 100000.0)
        del os.environ["TESTE_ADV_FLOAT"]

    def test_env_bool_com_lixo_falha_explicito(self):
        os.environ["TESTE_ADV_BOOL"] = "talvez"
        with self.assertRaises(ValueError):
            utils.get_env_bool("TESTE_ADV_BOOL", True)
        os.environ["TESTE_ADV_BOOL"] = "TRUE"
        self.assertTrue(utils.get_env_bool("TESTE_ADV_BOOL", False))
        del os.environ["TESTE_ADV_BOOL"]

    def test_segredo_no_log_e_redigido(self):
        os.environ["BINANCE_API_KEY"] = "CHAVE-SECRETA-TESTE-123"
        os.environ["BINANCE_API_SECRET"] = "SEGREDO-TESTE-456"
        segredos = utils.collect_secret_values()
        texto = ("conectando com CHAVE-SECRETA-TESTE-123 e "
                 "SEGREDO-TESTE-456 no log")
        redigido = utils.redact_secrets(texto, segredos)
        self.assertNotIn("CHAVE-SECRETA-TESTE-123", redigido)
        self.assertNotIn("SEGREDO-TESTE-456", redigido)
        del os.environ["BINANCE_API_KEY"]
        del os.environ["BINANCE_API_SECRET"]


class TestResolucaoDeModeloHostil(unittest.TestCase):
    def test_model_uri_externo_nao_vira_caminho_local(self):
        self.assertTrue(model_registry.is_mlflow_uri("models:/x@champion"))
        self.assertTrue(model_registry.is_mlflow_uri("runs:/abc/model"))
        self.assertFalse(model_registry.is_mlflow_uri("http://evil/model"))
        self.assertFalse(model_registry.is_mlflow_uri("file:///etc/passwd"))
        self.assertFalse(model_registry.is_mlflow_uri("/etc/passwd"))
        self.assertFalse(model_registry.is_mlflow_uri(""))

    def test_model_file_inexistente_e_ignorado(self):
        os.environ["MODEL_FILE"] = "/nao/existe/modelo.h5"
        os.environ.pop("MODEL_URI", None)
        self.assertEqual(
            model_registry.resolve_model_source(), "models:/lstm-btc-usdt@champion")
        del os.environ["MODEL_FILE"]

    def test_model_uri_com_traversal_nao_vira_leitura_local(self):
        # "models:/../../etc/passwd" começa com "models:/" e vai para o
        # MLflow — nunca é aberto como arquivo local (load_model_file
        # só recebe o que NÃO é URI do MLflow).
        self.assertTrue(model_registry.is_mlflow_uri("models:/../../etc/passwd"))


class TestAuditoria1212(unittest.TestCase):
    def test_check_exit_preco_corrompido_nao_fecha(self):
        from strategy import check_exit
        self.assertIsNone(check_exit(float("nan"), 100.0, 0.015, 0.03))
        self.assertIsNone(check_exit(float("inf"), 100.0, 0.015, 0.03))
        self.assertIsNone(check_exit(-5.0, 100.0, 0.015, 0.03))

    def test_segredo_no_traceback_e_redigido(self):
        import io
        import logging
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.addFilter(utils.SecretRedactingFilter(
            secrets=["segredo-super-secreto"]))
        logger = logging.getLogger("teste-auditoria-1212")
        logger.handlers = [handler]
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        try:
            raise RuntimeError("chave segredo-super-secreto")
        except RuntimeError as exc:
            logger.exception("erro: %s", exc)
        self.assertNotIn("segredo-super-secreto", stream.getvalue())

    def test_config_modelo_profundo_e_rejeitado(self):
        from model_safety import inspect_model_config
        cfg = {"class_name": "Sequential", "config": {}}
        atual = cfg["config"]
        for _ in range(300):
            atual["x"] = {}
            atual = atual["x"]
        with self.assertRaises(ValueError):
            inspect_model_config(cfg)

    def test_initializer_padrao_nao_e_camada_customizada(self):
        from model_safety import inspect_model_config
        inspect_model_config({
            "class_name": "Sequential",
            "config": {"layers": [{
                "class_name": "Dense",
                "config": {"kernel_initializer": {
                    "class_name": "GlorotUniform", "config": {}}},
            }]},
        })


if __name__ == "__main__":
    unittest.main()
