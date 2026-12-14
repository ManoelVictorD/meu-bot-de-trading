"""Testes A69 (auditoria 14/12): posição persistida + reconciliação
fail-closed + newClientOrderId idempotente.

Nenhum teste toca em rede, credencial ou dinheiro real: a exchange é
mockada por callbacks e o SQLite é um arquivo temporário. O módulo
``position_store`` é só biblioteca padrão de propósito.
"""

import os
import re
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import position_store as ps  # noqa: E402

SYMBOL = "BTC/USDT"
MODE = "mainnet"


def make_conn(path=":memory:"):
    conn = sqlite3.connect(path)
    ps.ensure_schema(conn)
    return conn


class FakeExchange:
    """Exchange falsa com falha injetável em cada consulta/envio."""

    def __init__(self):
        self.open_orders = []
        self.by_client_id = {}
        self.by_id = {}
        self.fail_open = None
        self.fail_query = None
        self.execute_result = {"id": "100", "status": "open"}
        self.execute_calls = []

    def fetch_open(self):
        if self.fail_open is not None:
            raise self.fail_open
        return list(self.open_orders)

    def fetch_by_client_id(self, cid):
        if self.fail_query is not None:
            raise self.fail_query
        return self.by_client_id.get(cid)

    def fetch_by_id(self, oid):
        if self.fail_query is not None:
            raise self.fail_query
        return self.by_id.get(oid)

    def execute(self, cid):
        self.execute_calls.append(cid)
        return self.execute_result


def submit(conn, fake, side="buy", cycle="1700000000000", before_send=None):
    return ps.submit_order_idempotent(
        conn,
        symbol=SYMBOL, mode=MODE, side=side,
        quantity=0.001, price=100000.0, cycle_key=cycle,
        fetch_open_orders_fn=fake.fetch_open,
        fetch_by_client_id_fn=fake.fetch_by_client_id,
        execute_fn=fake.execute,
        before_send_fn=before_send,
    )


def reconcile(conn, fake, position):
    return ps.reconcile_startup(
        conn,
        symbol=SYMBOL, mode=MODE, position=position,
        fetch_open_orders_fn=fake.fetch_open,
        fetch_by_client_id_fn=fake.fetch_by_client_id,
        fetch_by_id_fn=fake.fetch_by_id,
    )


class TestPersistencia(unittest.TestCase):
    def test_restart_com_posicao_aberta_retoma_stop_take(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pipeline.sqlite3")
            conn = make_conn(path)
            ps.save_position(conn, SYMBOL, MODE, {
                "state": "open", "entry_price": 100000.0, "quantity": 0.001,
                "order_id": None, "client_order_id": None,
            })
            conn.close()
            # "Restart": nova conexão, mesma base; exchange sem ordens
            # abertas (a compra já preencheu) => posição retomada.
            conn2 = make_conn(path)
            loaded = ps.load_position(conn2, SYMBOL, MODE)
            fake = FakeExchange()
            reconciled = reconcile(conn2, fake, loaded)
            self.assertEqual(reconciled["state"], "open")
            self.assertEqual(reconciled["entry_price"], 100000.0)
            self.assertEqual(reconciled["quantity"], 0.001)
            conn2.close()

    def test_modos_isolados_dry_run_nao_vira_mainnet(self):
        conn = make_conn()
        ps.save_position(conn, SYMBOL, "dry_run", {
            "state": "open", "entry_price": 1.0, "quantity": 1.0,
            "order_id": None, "client_order_id": None,
        })
        self.assertIsNone(ps.load_position(conn, SYMBOL, "mainnet"))
        self.assertIsNone(ps.load_position(conn, SYMBOL, "testnet"))
        self.assertIsNotNone(ps.load_position(conn, SYMBOL, "dry_run"))

    def test_posicao_corrompida_falha_fechado(self):
        conn = make_conn()
        conn.execute(
            "INSERT INTO trading_position VALUES (?,?,?,?,?,?,?,?)",
            (SYMBOL, MODE, "open", -5.0, 0.001, None, None, 0),
        )
        conn.commit()
        with self.assertRaises(ps.PositionStoreError):
            ps.load_position(conn, SYMBOL, MODE)

    def test_limpar_posicao(self):
        conn = make_conn()
        ps.save_position(conn, SYMBOL, MODE, {
            "state": "open", "entry_price": 10.0, "quantity": 1.0,
            "order_id": None, "client_order_id": None,
        })
        ps.save_position(conn, SYMBOL, MODE, None)
        self.assertIsNone(ps.load_position(conn, SYMBOL, MODE))


class TestClientOrderId(unittest.TestCase):
    def test_deterministico_por_ciclo_sinal(self):
        a = ps.make_client_order_id(MODE, SYMBOL, "buy", "123")
        b = ps.make_client_order_id(MODE, SYMBOL, "buy", "123")
        self.assertEqual(a, b)
        self.assertNotEqual(a, ps.make_client_order_id(MODE, SYMBOL, "buy", "124"))
        self.assertNotEqual(a, ps.make_client_order_id(MODE, SYMBOL, "sell", "123"))
        self.assertNotEqual(a, ps.make_client_order_id("testnet", SYMBOL, "buy", "123"))
        self.assertNotEqual(a, ps.make_client_order_id(MODE, SYMBOL, "buy", "123", 1))

    def test_formato_binance(self):
        cid = ps.make_client_order_id(MODE, SYMBOL, "buy", "123")
        self.assertLessEqual(len(cid), 36)
        self.assertRegex(cid, re.compile(r"^[.A-Z:/a-z0-9_-]{1,36}$"))


class TestSubmitFailClosed(unittest.TestCase):
    def test_erro_consulta_abertas_nao_envia(self):
        conn, fake = make_conn(), FakeExchange()
        fake.fail_open = ConnectionError("timeout")
        result = submit(conn, fake)
        self.assertEqual(result["action"], "blocked")
        self.assertEqual(fake.execute_calls, [])

    def test_ordem_aberta_existente_adotada_sem_enviar(self):
        conn, fake = make_conn(), FakeExchange()
        fake.open_orders = [{
            "id": "7", "side": "buy", "amount": 0.001, "price": 99000.0,
            "status": "open", "clientOrderId": "mbt-existente",
        }]
        result = submit(conn, fake)
        self.assertEqual(result["action"], "adopted_open")
        self.assertEqual(result["order"]["id"], "7")
        self.assertEqual(fake.execute_calls, [])

    def test_envio_registra_intencao_e_posicao_antes(self):
        conn, fake = make_conn(), FakeExchange()
        seen = {}

        def before_send(cid):
            seen["intent"] = ps.get_order_intent(conn, cid)
            ps.save_position(conn, SYMBOL, MODE, {
                "state": "pending_buy", "entry_price": 100000.0,
                "quantity": 0.001, "order_id": None, "client_order_id": cid,
            })

        def execute(cid):
            seen["position_at_send"] = ps.load_position(conn, SYMBOL, MODE)
            return {"id": "100", "status": "open"}

        fake.execute = execute
        result = submit(conn, fake, before_send=before_send)
        self.assertEqual(result["action"], "sent")
        self.assertIsNotNone(seen["intent"])
        self.assertEqual(seen["intent"]["status"], "intent")
        self.assertEqual(seen["position_at_send"]["state"], "pending_buy")
        intent = ps.get_order_intent(conn, result["client_order_id"])
        self.assertEqual(intent["order_id"], "100")

    def test_envio_ambiguo_consulta_antes_de_reenviar(self):
        conn, fake = make_conn(), FakeExchange()
        fake.execute_result = None  # exchange pode ter aceitado
        first = submit(conn, fake)
        self.assertEqual(first["action"], "blocked")
        cid = first["client_order_id"]
        self.assertEqual(fake.execute_calls, [cid])

        # Próximo ciclo: a ordem existia e preencheu — adota, não reenvia.
        fake.by_client_id[cid] = {
            "id": "100", "side": "buy", "status": "closed",
            "amount": 0.001, "filled": 0.001, "average": 100100.0,
            "clientOrderId": cid,
        }
        second = submit(conn, fake, cycle="1700000900000")
        self.assertEqual(second["action"], "adopted_closed")
        self.assertEqual(fake.execute_calls, [cid])

    def test_consulta_da_intencao_falhando_bloqueia(self):
        conn, fake = make_conn(), FakeExchange()
        fake.execute_result = None
        submit(conn, fake)
        fake.fail_query = ConnectionError("timeout")
        result = submit(conn, fake, cycle="1700000900000")
        self.assertEqual(result["action"], "blocked")
        self.assertEqual(len(fake.execute_calls), 1)  # nenhum reenvio

    def test_intencao_inexistente_definitiva_permite_nova_tentativa(self):
        conn, fake = make_conn(), FakeExchange()
        fake.execute_result = None
        first = submit(conn, fake)
        # Consulta devolve None (inexistência definitiva): pode enviar,
        # com id de nova tentativa (não colide com o anterior).
        fake.execute_result = {"id": "101", "status": "open"}
        second = submit(conn, fake)
        self.assertEqual(second["action"], "sent")
        self.assertNotEqual(second["client_order_id"], first["client_order_id"])
        old = ps.get_order_intent(conn, first["client_order_id"])
        self.assertEqual(old["status"], "not_sent")


class TestReconcileStartup(unittest.TestCase):
    def test_erro_na_consulta_inicial_e_fail_closed(self):
        conn, fake = make_conn(), FakeExchange()
        fake.fail_open = ConnectionError("timeout")
        with self.assertRaises(ps.ReconciliationError):
            reconcile(conn, fake, None)

    def test_pendente_compra_preenchida_vira_aberta(self):
        conn, fake = make_conn(), FakeExchange()
        cid = ps.make_client_order_id(MODE, SYMBOL, "buy", "1")
        fake.by_client_id[cid] = {
            "id": "9", "side": "buy", "status": "closed", "amount": 0.002,
            "filled": 0.002, "average": 101000.0, "clientOrderId": cid,
        }
        pos = {"state": "pending_buy", "entry_price": 100000.0,
               "quantity": 0.002, "order_id": "9", "client_order_id": cid}
        ps.save_position(conn, SYMBOL, MODE, pos)
        result = reconcile(conn, fake, pos)
        self.assertEqual(result["state"], "open")
        self.assertEqual(result["entry_price"], 101000.0)

    def test_pendente_venda_cancelada_volta_aberta(self):
        conn, fake = make_conn(), FakeExchange()
        cid = ps.make_client_order_id(MODE, SYMBOL, "sell", "1")
        fake.by_client_id[cid] = {
            "id": "9", "side": "sell", "status": "canceled",
            "amount": 0.001, "price": 103000.0, "clientOrderId": cid,
        }
        pos = {"state": "pending_sell", "entry_price": 100000.0,
               "quantity": 0.001, "order_id": "9", "client_order_id": cid}
        result = reconcile(conn, fake, pos)
        self.assertEqual(result["state"], "open")

    def test_erro_consulta_pendente_e_fail_closed(self):
        conn, fake = make_conn(), FakeExchange()
        fake.fail_query = ConnectionError("timeout")
        pos = {"state": "pending_buy", "entry_price": 100000.0,
               "quantity": 0.001, "order_id": None,
               "client_order_id": "mbt-x"}
        with self.assertRaises(ps.ReconciliationError):
            reconcile(conn, fake, pos)

    def test_sem_posicao_adota_orfa_aberta(self):
        conn, fake = make_conn(), FakeExchange()
        fake.open_orders = [{
            "id": "5", "side": "buy", "amount": 0.001, "price": 99000.0,
            "status": "open", "clientOrderId": "mbt-orfa",
        }]
        result = reconcile(conn, fake, None)
        self.assertEqual(result["state"], "pending_buy")
        self.assertEqual(result["order_id"], "5")

    def test_aberta_com_compra_aberta_e_fail_closed(self):
        conn, fake = make_conn(), FakeExchange()
        fake.open_orders = [{
            "id": "5", "side": "buy", "amount": 0.001, "price": 99000.0,
            "status": "open",
        }]
        pos = {"state": "open", "entry_price": 100000.0, "quantity": 0.001,
               "order_id": None, "client_order_id": None}
        with self.assertRaises(ps.ReconciliationError):
            reconcile(conn, fake, pos)

    def test_intencao_sem_posicao_preenchida_vira_aberta(self):
        # Crash entre registrar a intenção/enviar e gravar a posição.
        conn, fake = make_conn(), FakeExchange()
        cid = ps.make_client_order_id(MODE, SYMBOL, "buy", "1")
        ps.record_order_intent(
            conn, client_order_id=cid, symbol=SYMBOL, mode=MODE,
            side="buy", cycle_key="1", quantity=0.001, price=100000.0,
        )
        fake.by_client_id[cid] = {
            "id": "9", "side": "buy", "status": "closed", "amount": 0.001,
            "filled": 0.001, "average": 100050.0, "clientOrderId": cid,
        }
        result = reconcile(conn, fake, None)
        self.assertEqual(result["state"], "open")
        self.assertEqual(result["entry_price"], 100050.0)


if __name__ == "__main__":
    unittest.main()
