import os
import secrets
import unittest

import pymysql
from werkzeug.security import generate_password_hash

from config import get_db_config
from migrate import migrate
from scripts.preparar_banco_producao import clone, prepare
from tests import test_production_migration as fixture


@unittest.skipUnless(
    os.getenv("LOCAJA_MYSQL_TESTS") == "1", "Requer runner MySQL isolado"
)
class DatabaseCopyTests(unittest.TestCase):
    database = fixture.ProductionMigrationTests.database
    seed = fixture.ProductionMigrationTests.seed
    snapshot = fixture.ProductionMigrationTests.snapshot

    @classmethod
    def setUpClass(cls):
        cls.password_hash = generate_password_hash("SenhaFixture123")

    def test_copia_confere_dados_binarios_e_preserva_origem(self):
        with self.database() as (connection, source_name):
            with connection.cursor() as cur:
                self.seed(cur, ("ATIVO", "INATIVO", "BLOQUEADO"))
                connection.commit()
            migrate(connection)
            with connection.cursor() as cur:
                cur.execute(
                    "INSERT INTO contrato_configuracao (id_configuracao,dados_cifrados,id_funcionario) VALUES (1,%s,41)",
                    (b"\x00\xff\x10exemplo-cifrado",),
                )
                cur.execute("ALTER TABLE cliente AUTO_INCREMENT=900")
                before = self.snapshot(cur)
                connection.commit()
            target = "locaja_clone_" + secrets.token_hex(6) + "_test"
            config = get_db_config()
            try:
                report = clone(config, source_name, target)
                self.assertEqual(report["cliente"], 3)
                self.assertEqual(report["locacao"], 1)
                self.assertEqual(report["contrato_configuracao"], 1)
                with connection.cursor() as cur:
                    self.assertEqual(self.snapshot(cur), before)
                with pymysql.connect(
                    **{**config, "database": target},
                    cursorclass=pymysql.cursors.DictCursor,
                ) as copied:
                    with copied.cursor() as cur:
                        self.assertEqual(self.snapshot(cur), before)
                        cur.execute("SELECT dados_cifrados FROM contrato_configuracao")
                        self.assertEqual(
                            cur.fetchone()["dados_cifrados"],
                            b"\x00\xff\x10exemplo-cifrado",
                        )
                        cur.execute(
                            "SELECT AUTO_INCREMENT AS value FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='cliente'"
                        )
                        self.assertEqual(cur.fetchone()["value"], 900)
                with self.assertRaisesRegex(ValueError, "já existe"):
                    clone(config, source_name, target)
            finally:
                # Nome de teste gerado localmente; a origem nunca é removida aqui.
                with connection.cursor() as cur:
                    cur.execute(f"DROP DATABASE IF EXISTS `{target}`")

    def test_preparacao_atualiza_banco_existente_sem_recriar(self):
        with self.database() as (connection, schema):
            with connection.cursor() as cur:
                self.seed(cur, ("ATIVO",))
                before = self.snapshot(cur)
                connection.commit()
            prepare(get_db_config(), schema)
            with connection.cursor() as cur:
                for table, rows in before.items():
                    cur.execute(f"SELECT * FROM `{table}` ORDER BY 1")
                    self.assertEqual(
                        [{key: row[key] for key in rows[0]} for row in cur.fetchall()],
                        rows,
                    )
