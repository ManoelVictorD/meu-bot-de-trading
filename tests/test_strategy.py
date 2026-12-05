"""Testes unitários da estratégia (funções puras, sem rede ou modelo).

Roda com:  python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy import (  # noqa: E402
    BUY,
    HOLD,
    SELL,
    calculate_quantity,
    check_exit,
    get_signal,
    stop_loss_price,
    take_profit_price,
)


class TestGetSignal(unittest.TestCase):
    def test_buy_quando_previsao_acima_e_preco_acima_da_ema(self):
        self.assertEqual(get_signal(105.0, 100.0, 95.0), BUY)

    def test_sell_quando_previsao_abaixo_e_preco_abaixo_da_ema(self):
        self.assertEqual(get_signal(95.0, 100.0, 105.0), SELL)

    def test_hold_quando_previsao_e_ema_divergem(self):
        # Previsão de alta, mas preço abaixo da EMA: sem entrada.
        self.assertEqual(get_signal(105.0, 100.0, 110.0), HOLD)
        # Previsão de baixa, mas preço acima da EMA: sem saída por sinal.
        self.assertEqual(get_signal(95.0, 100.0, 90.0), HOLD)

    def test_hold_quando_tudo_igual(self):
        self.assertEqual(get_signal(100.0, 100.0, 100.0), HOLD)


class TestStopTakeProfit(unittest.TestCase):
    def test_stop_loss_1_5_porcento(self):
        self.assertAlmostEqual(stop_loss_price(100_000.0, 0.015), 98_500.0)

    def test_take_profit_3_porcento(self):
        self.assertAlmostEqual(take_profit_price(100_000.0, 0.03), 103_000.0)

    def test_stop_loss_invalido(self):
        with self.assertRaises(ValueError):
            stop_loss_price(100.0, 1.5)
        with self.assertRaises(ValueError):
            stop_loss_price(-100.0, 0.015)

    def test_check_exit_stop_loss(self):
        self.assertEqual(check_exit(98_400.0, 100_000.0, 0.015, 0.03), "STOP_LOSS")

    def test_check_exit_take_profit(self):
        self.assertEqual(check_exit(103_100.0, 100_000.0, 0.015, 0.03), "TAKE_PROFIT")

    def test_check_exit_sem_saida(self):
        self.assertIsNone(check_exit(100_500.0, 100_000.0, 0.015, 0.03))


class TestCalculateQuantity(unittest.TestCase):
    def test_dimensionamento_pelo_risco(self):
        # Capital US$ 1.000, risco 1% = US$ 10; stop 1,5% a US$ 100.000:
        # qty = 10 / (100.000 * 0,015) = 0,006666...
        qty = calculate_quantity(1000.0, 0.01, 100_000.0, 0.015)
        self.assertAlmostEqual(qty, 0.00666, places=5)

    def test_perda_maxima_igual_ao_risco(self):
        # Se o stop for atingido, a perda deve ser o risco (com tolerância
        # de arredondamento para baixo — nunca acima do risco pretendido).
        capital, risk, price, stop = 1000.0, 0.01, 100_000.0, 0.015
        qty = calculate_quantity(capital, risk, price, stop)
        perda = qty * (price - stop_loss_price(price, stop))
        self.assertLessEqual(perda, capital * risk)
        self.assertAlmostEqual(perda, capital * risk, delta=0.05)

    def test_quantidade_zero_quando_capital_muito_pequeno(self):
        # Capital minúsculo gera quantidade abaixo da menor unidade.
        qty = calculate_quantity(0.001, 0.01, 100_000.0, 0.015)
        self.assertEqual(qty, 0.0)

    def test_entradas_invalidas(self):
        with self.assertRaises(ValueError):
            calculate_quantity(0, 0.01, 100_000.0)
        with self.assertRaises(ValueError):
            calculate_quantity(1000.0, 2.0, 100_000.0)
        with self.assertRaises(ValueError):
            calculate_quantity(1000.0, 0.01, 0.0)

    def test_precisao_da_exchange_quando_disponivel(self):
        class FakeExchange:
            def amount_to_precision(self, symbol, amount):
                return f"{amount:.5f}"

        qty = calculate_quantity(
            1000.0, 0.01, 100_000.0, 0.015,
            exchange=FakeExchange(), symbol="BTC/USDT",
        )
        # amount_to_precision arredondaria para cima (0,0066666... -> 0,00667),
        # mas calculate_quantity aplica floor para o passo de precisão: a
        # quantidade final nunca ultrapassa a quantidade bruta, então a perda
        # máxima nunca excede o risco configurado.
        self.assertAlmostEqual(qty, 0.00666, places=5)

    def test_floor_garante_perda_maxima_com_exchange_que_arredonda_para_cima(self):
        # Mesmo com uma exchange que arredonda para cima, a perda no stop
        # não pode exceder o risco (1% de US$ 1.000 = US$ 10).
        class RoundingUpExchange:
            def amount_to_precision(self, symbol, amount):
                return f"{amount:.5f}"

        capital, risk, price, stop = 1000.0, 0.01, 100_000.0, 0.015
        qty = calculate_quantity(
            capital, risk, price, stop,
            exchange=RoundingUpExchange(), symbol="BTC/USDT",
        )
        perda = qty * (price - stop_loss_price(price, stop))
        self.assertLessEqual(perda, capital * risk)
        self.assertGreater(qty, 0.0)


if __name__ == "__main__":
    unittest.main()
