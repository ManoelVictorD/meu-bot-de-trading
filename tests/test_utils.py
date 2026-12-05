"""Testes unitários dos utilitários (apenas biblioteca padrão).

Roda com:  python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils import (  # noqa: E402
    get_env_bool,
    get_env_float,
    get_env_int,
    redact_secrets,
)


class TestGetEnvBool(unittest.TestCase):
    def test_valores_verdadeiros(self):
        for raw in ("true", "True", "TRUE", "1", "yes", "on"):
            with self.subTest(raw=raw):
                os.environ["TEST_FLAG"] = raw
                self.assertTrue(get_env_bool("TEST_FLAG", False))

    def test_valores_falsos(self):
        for raw in ("false", "False", "0", "no", "off"):
            with self.subTest(raw=raw):
                os.environ["TEST_FLAG"] = raw
                self.assertFalse(get_env_bool("TEST_FLAG", True))

    def test_padrao_quando_ausente(self):
        os.environ.pop("TEST_FLAG_MISSING", None)
        self.assertTrue(get_env_bool("TEST_FLAG_MISSING", True))
        self.assertFalse(get_env_bool("TEST_FLAG_MISSING", False))

    def test_valor_invalido(self):
        os.environ["TEST_FLAG"] = "talvez"
        with self.assertRaises(ValueError):
            get_env_bool("TEST_FLAG", True)


class TestGetEnvNumbers(unittest.TestCase):
    def test_float_valido(self):
        os.environ["TEST_NUM"] = "0.015"
        self.assertAlmostEqual(get_env_float("TEST_NUM", 0.0), 0.015)

    def test_float_invalido(self):
        os.environ["TEST_NUM"] = "abc"
        with self.assertRaises(ValueError):
            get_env_float("TEST_NUM", 0.0)

    def test_int_valido(self):
        os.environ["TEST_INT"] = "90"
        self.assertEqual(get_env_int("TEST_INT", 0), 90)

    def test_padrao_quando_ausente(self):
        os.environ.pop("TEST_NUM_MISSING", None)
        self.assertEqual(get_env_float("TEST_NUM_MISSING", 1.5), 1.5)


class TestRedactSecrets(unittest.TestCase):
    def test_mascara_valor_conhecido(self):
        redacted = redact_secrets(
            "chave=abc123XYZ789 e outra coisa", secrets=["abc123XYZ789"]
        )
        self.assertNotIn("abc123XYZ789", redacted)
        self.assertIn("***REDACTED***", redacted)

    def test_nao_altera_texto_sem_segredo(self):
        self.assertEqual(redact_secrets("nada aqui", secrets=["x" * 10]), "nada aqui")

    def test_ignora_segredos_curtos(self):
        # Valores com menos de 8 caracteres não são mascarados (evita
        # falsos positivos em palavras comuns).
        self.assertEqual(redact_secrets("abc", secrets=["abc"]), "abc")


if __name__ == "__main__":
    unittest.main()
