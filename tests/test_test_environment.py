"""Proteções para que a suíte nunca herde um banco de produção por acidente."""

import os
import unittest
from unittest.mock import patch

from config import ConfigurationError, get_db_config


class TestEnvironmentTests(unittest.TestCase):
    def test_bootstrap_usa_apenas_banco_de_teste(self):
        self.assertEqual(os.environ["APP_ENV"], "test")
        self.assertEqual(
            get_db_config()["database"], os.getenv("TEST_DB_NAME", "locaja_test")
        )

    def test_configuracao_recusa_banco_ausente(self):
        with patch.dict(os.environ, {"DB_NAME": "", "NOME_DO_BANCO_DE_DADOS": ""}):
            with self.assertRaises(ConfigurationError):
                get_db_config()

    def test_credenciais_de_teste_nao_sao_as_de_producao_do_env(self):
        # tests/__init__.py sobrescreve DB_* antes que app/database sejam carregados.
        self.assertEqual(os.environ["DB_HOST"], os.getenv("TEST_DB_HOST", "127.0.0.1"))
        self.assertEqual(os.environ["DB_NAME"], os.getenv("TEST_DB_NAME", "locaja_test"))

