"""ESP-11, ESP-14 de 29/12/2026: corrida na intencao de ordem e caso de uso.

A intencao de ordem e o limite de uso unico do bot: o mesmo ciclo nao
pode gerar duas ordens. A linha de base sequencial registra uma vez e
repete devolvendo a mesma intencao; a prova em paralelo dispara 12
registros sincronizados do mesmo client_order_id, cada um com a sua
conexao SQLite sobre o mesmo arquivo, e exige uma unica linha no fim.
Sem rede, sem credencial e sem dinheiro: so SQLite temporario e as
funcoes puras da estrategia.
"""
import math
import os
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import position_store as ps  # noqa: E402
import strategy as st  # noqa: E402


def _registrar(caminho, client_id, resultados, barreira):
    conn = sqlite3.connect(caminho)
    try:
        ps.ensure_schema(conn)
        barreira.wait(timeout=10)
        intent = ps.record_order_intent(
            conn, client_order_id=client_id, symbol="BTC/USDT",
            mode="dry_run", side="buy", cycle_key="ciclo-1",
            quantity=0.001, price=100000.0,
        )
        resultados.append(("ok", intent["client_order_id"]))
    except Exception as exc:  # noqa: BLE001, o teste nomeia o erro
        resultados.append(("erro", repr(exc)))
    finally:
        conn.close()


class CorridaIntencaoDeOrdem(unittest.TestCase):
    def test_sequencial_e_paralelo_uma_unica_intencao(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = os.path.join(tmp, "posicoes.db")
            conn = sqlite3.connect(caminho)
            ps.ensure_schema(conn)
            client_id = ps.make_client_order_id("dry_run", "BTC/USDT", "buy", "ciclo-1")
            primeira = ps.record_order_intent(
                conn, client_order_id=client_id, symbol="BTC/USDT",
                mode="dry_run", side="buy", cycle_key="ciclo-1",
                quantity=0.001, price=100000.0,
            )
            repetida = ps.record_order_intent(
                conn, client_order_id=client_id, symbol="BTC/USDT",
                mode="dry_run", side="buy", cycle_key="ciclo-1",
                quantity=0.001, price=100000.0,
            )
            self.assertEqual(primeira["client_order_id"], repetida["client_order_id"])
            conn.close()

            outro = ps.make_client_order_id("dry_run", "BTC/USDT", "buy", "ciclo-2")
            resultados = []
            barreira = threading.Barrier(12)
            fios = [
                threading.Thread(
                    target=_registrar, args=(caminho, outro, resultados, barreira)
                )
                for _ in range(12)
            ]
            for fio in fios:
                fio.start()
            for fio in fios:
                fio.join(timeout=30)
            self.assertEqual(len(resultados), 12)
            self.assertEqual([x for x in resultados if x[0] == "erro"], [])
            self.assertEqual({x[1] for x in resultados}, {outro})
            conn = sqlite3.connect(caminho)
            total = conn.execute(
                "SELECT COUNT(*) FROM trading_order_intents WHERE client_order_id = ?",
                (outro,),
            ).fetchone()[0]
            conn.close()
            self.assertEqual(total, 1)


class CasoDeUsoEstrategia(unittest.TestCase):
    """Ator: o ciclo de 60 segundos. Objetivo: sinal e saida coerentes."""

    def test_fluxo_principal_compra_e_alvo(self):
        self.assertEqual(st.get_signal(101000.0, 100000.0, 99000.0), st.BUY)
        self.assertEqual(
            st.check_exit(102000.0, 100000.0, 0.015, 0.02), "TAKE_PROFIT"
        )

    def test_fluxo_alternativo_venda_e_espera(self):
        self.assertEqual(st.get_signal(99000.0, 100000.0, 101000.0), st.SELL)
        self.assertEqual(st.get_signal(101000.0, 100000.0, 102000.0), st.HOLD)
        self.assertIsNone(st.check_exit(100500.0, 100000.0, 0.015, 0.02))

    def test_fluxo_de_excecao_stop_e_preco_corrompido(self):
        self.assertEqual(
            st.check_exit(98000.0, 100000.0, 0.015, 0.02), "STOP_LOSS"
        )
        self.assertIsNone(st.check_exit(math.nan, 100000.0, 0.015, 0.02))


class AdivinhacaoDeErroEstrategia(unittest.TestCase):
    def test_entrada_previsao_infinita_nao_compra(self):
        self.assertEqual(st.get_signal(math.inf, 100000.0, 99000.0), st.HOLD)
        self.assertEqual(st.get_signal(math.nan, 100000.0, 99000.0), st.HOLD)

    def test_calculo_fronteiras_do_stop(self):
        with self.assertRaises(ValueError):
            st.stop_loss_price(100000.0, 0.0)
        with self.assertRaises(ValueError):
            st.stop_loss_price(100000.0, 1.0)
        with self.assertRaises(ValueError):
            st.calculate_quantity(1000.0, 0.01, math.inf)

    def test_dado_id_muda_com_o_ciclo_e_repete_no_mesmo(self):
        a = ps.make_client_order_id("dry_run", "BTC/USDT", "buy", "c1")
        b = ps.make_client_order_id("dry_run", "BTC/USDT", "buy", "c1")
        c = ps.make_client_order_id("dry_run", "BTC/USDT", "buy", "c2")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(len(a), 36)


if __name__ == "__main__":
    unittest.main()
