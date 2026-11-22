"""Migração do DDL fornecido; só usa registros sintéticos em bancos descartáveis."""

import json
import os
import secrets
import subprocess
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pymysql
from werkzeug.security import generate_password_hash

from config import get_db_config
from migrate import migrate, statements
from production_schema import (
    CUSTOMER_STATES,
    REQUIRED_VERSIONS,
    columns,
    migration_plan,
    validate_ready,
)

ROOT = Path(__file__).resolve().parents[1]
LEGACY_TABLES = (
    "cliente",
    "funcionario",
    "motocicleta",
    "locacao",
    "manutencao",
    "log_auditoria",
)


@unittest.skipUnless(
    os.getenv("LOCAJA_MYSQL_TESTS") == "1", "Requer runner MySQL isolado"
)
class ProductionMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = generate_password_hash("SenhaSintetica123")

    @contextmanager
    def database(self, production=True):
        config = get_db_config()
        if not config.pop("database").endswith("_test"):
            raise RuntimeError("Migração de teste exige banco _test.")
        connection = pymysql.connect(**config, cursorclass=pymysql.cursors.DictCursor)
        # Identificador gerado localmente. Nunca remove bancos informados pelo usuário.
        schema = "locaja_production_" + secrets.token_hex(6) + "_test"
        created = False
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"CREATE DATABASE `{schema}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                created = True
                connection.select_db(schema)
                if production:
                    statements(
                        cursor,
                        (ROOT / "tests/fixtures/producao_20261115.sql").read_text(
                            encoding="utf-8"
                        ),
                    )
            yield connection, schema
        finally:
            if created:
                with connection.cursor() as cursor:
                    cursor.execute(f"DROP DATABASE `{schema}`")
            connection.close()

    def seed(self, cursor, states):
        for index, state in enumerate(states, 1):
            cursor.execute(
                """INSERT INTO cliente (id_cliente,nome_cliente,cpf,rg,data_nascimento,
                telefone,email,senha_hash,cep,logradouro,numero_endereco,cidade,uf,status_cliente)
                VALUES (%s,'Histórico sintético',%s,'RG','1990-01-01','11999999999',%s,%s,
                '01001000','Rua Teste','1','Cidade','SP',%s)""",
                (
                    index,
                    f"{index:011}",
                    f"historico{index}@example.test",
                    self.password_hash,
                    state,
                ),
            )
        cursor.execute(
            """INSERT INTO funcionario (id_funcionario,nome_funcionario,cpf,email,senha_hash,perfil,nivel_acesso_admin)
            VALUES (41,'Administrador sintético','99999999999','admin@example.test',%s,'ADMINISTRADOR','TOTAL')""",
            (self.password_hash,),
        )
        cursor.execute(
            """INSERT INTO motocicleta (id_motocicleta,placa,marca,modelo,ano_fabricacao,
            quilometragem_atual,valor_diaria_padrao,valor_franquia_padrao)
            VALUES (51,'TEST001','Marca','Modelo histórico',2024,1000.0,79.90,500.00)"""
        )
        cursor.execute(
            """INSERT INTO locacao (id_locacao,codigo_contrato,id_cliente,id_motocicleta,
            id_funcionario_abertura,data_hora_inicio,data_hora_devolucao_prevista,
            valor_diaria_contratada,quantidade_diarias,valor_base_locacao,status_locacao)
            VALUES (61,'HISTORICO-TESTE',1,51,41,'2024-01-01','2024-01-03',79.90,2,159.80,'FINALIZADA')"""
        )
        cursor.execute(
            """INSERT INTO manutencao (id_manutencao,id_motocicleta,id_funcionario_responsavel,
            tipo_manutencao,descricao_servico,data_inicio_manutencao,quilometragem_manutencao,
            custo_manutencao,status_manutencao)
            VALUES (71,51,41,'REVISAO','Histórico de teste','2023-12-01',900.0,123.45,'CONCLUIDA')"""
        )
        cursor.execute(
            """INSERT INTO log_auditoria (id_log,id_funcionario,acao_realizada,tabela_afetada,id_registro_afetado)
            VALUES (81,41,'REGISTRO SINTETICO','locacao',61)"""
        )

    def snapshot(self, cursor, original_columns=None):
        result = {}
        for table in LEGACY_TABLES:
            projection = (
                "*"
                if original_columns is None
                else ",".join(f"`{name}`" for name in original_columns[table])
            )
            cursor.execute(f"SELECT {projection} FROM `{table}` ORDER BY 1")
            result[table] = cursor.fetchall()
        return result

    def preserve(self, states, patched=False):
        with self.database() as (connection, _):
            with connection.cursor() as cursor:
                if patched:
                    values = ",".join(f"'{state}'" for state in CUSTOMER_STATES)
                    cursor.execute(
                        f"ALTER TABLE cliente MODIFY status_cliente ENUM({values}) NOT NULL DEFAULT 'PENDENTE'"
                    )
                self.seed(cursor, states)
                before_columns = columns(cursor)
                before = self.snapshot(cursor)
                connection.commit()
            migrate(connection)
            migrate(connection)
            with connection.cursor() as cursor:
                validate_ready(cursor)
                self.assertEqual(self.snapshot(cursor, before_columns), before)
                after_columns = columns(cursor)
                before_type = before_columns["cliente"]["status_cliente"]["column_type"]
                self.assertTrue(
                    after_columns["cliente"]["status_cliente"][
                        "column_type"
                    ].startswith(before_type[:-1])
                )
                self.assertEqual(
                    after_columns["cliente"]["status_cliente"]["column_default"],
                    "PENDENTE",
                )
                cursor.execute(
                    "SELECT id_modelo FROM motocicleta WHERE id_motocicleta=51"
                )
                self.assertIsNone(cursor.fetchone()["id_modelo"])
                cursor.execute(
                    "SELECT cnh_categoria,documentos_enviados FROM cliente WHERE id_cliente=1"
                )
                self.assertEqual(
                    cursor.fetchone(), {"cnh_categoria": None, "documentos_enviados": 0}
                )
                cursor.execute("SELECT COUNT(*) AS total FROM anuncio_moto")
                self.assertEqual(cursor.fetchone()["total"], 0)
                cursor.execute(
                    "SELECT valor_total_final FROM vw_central_loca_ja WHERE id_locacao=61"
                )
                self.assertEqual(str(cursor.fetchone()["valor_total_final"]), "159.80")
                # Usa o novo padrão em um cadastro real, sem enviar status.
                cursor.execute(
                    """INSERT INTO cliente (nome_cliente,cpf,rg,data_nascimento,telefone,email,
                    senha_hash,cep,logradouro,numero_endereco,cidade,uf)
                    VALUES ('Novo','88888888888','RG','1990-01-01','11999999999','novo@example.test',%s,
                    '01001000','Rua','1','Cidade','SP')""",
                    (self.password_hash,),
                )
                cursor.execute(
                    "SELECT status_cliente FROM cliente WHERE id_cliente=LAST_INSERT_ID()"
                )
                self.assertEqual(cursor.fetchone()["status_cliente"], "PENDENTE")

    def test_producao_original_preserva_todos_os_registros(self):
        self.preserve(("ATIVO", "INATIVO", "BLOQUEADO"))

    def test_producao_com_alteracao_manual_dos_status(self):
        self.preserve(CUSTOMER_STATES, patched=True)

    def test_base_com_001_anterior_recebe_ponte_sem_modificar_checksum(self):
        with self.database(production=False) as (connection, _):
            migrate(connection, initialize=True)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT checksum FROM schema_migration WHERE version='001_operacional'"
                )
                previous = cursor.fetchone()
                cursor.execute(
                    "DELETE FROM schema_migration WHERE version='000_compatibilidade_producao'"
                )
                connection.commit()
            migrate(connection)
            with connection.cursor() as cursor:
                validate_ready(cursor)
                cursor.execute(
                    "SELECT checksum FROM schema_migration WHERE version='001_operacional'"
                )
                self.assertEqual(cursor.fetchone(), previous)

    def test_retomada_apos_interrupcao_com_ddl_ja_aplicado(self):
        with self.database() as (connection, _):
            with connection.cursor() as cursor:
                self.seed(cursor, ("ATIVO", "INATIVO", "BLOQUEADO"))
                before_columns = columns(cursor)
                before = self.snapshot(cursor)
                connection.commit()
            execute = pymysql.cursors.Cursor.execute

            def interrupted(cursor, query, args=None):
                if query.startswith("CREATE INDEX idx_cliente_analise"):
                    raise RuntimeError("Interrupção de teste após DDL parcial")
                return execute(cursor, query, args)

            with patch.object(pymysql.cursors.Cursor, "execute", interrupted):
                with self.assertRaisesRegex(RuntimeError, "Interrupção de teste"):
                    migrate(connection)
            with connection.cursor() as cursor:
                self.assertIn("data_analise", columns(cursor)["cliente"])
                cursor.execute("SELECT COUNT(*) AS total FROM schema_migration")
                self.assertEqual(cursor.fetchone()["total"], 0)
            migrate(connection)
            with connection.cursor() as cursor:
                validate_ready(cursor)
                self.assertEqual(self.snapshot(cursor, before_columns), before)

    def cli(self, flag, schema):
        env = dict(os.environ, DB_NAME=schema, PYTHONIOENCODING="utf-8")
        return subprocess.run(
            [sys.executable, str(ROOT / "migrate.py"), flag],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )

    def test_plan_e_check_nao_executam_alteracoes(self):
        with self.database() as (connection, schema):
            with connection.cursor() as cursor:
                before = columns(cursor)
            result = self.cli("--plan", schema)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertIn("anuncio_moto", plan["tabelas_ausentes"])
            self.assertIn(
                "cliente.data_analise", plan["colunas_ausentes_em_tabelas_existentes"]
            )
            self.assertEqual(len(plan["versoes_pendentes"]), len(REQUIRED_VERSIONS))
            self.assertEqual(len(plan["triggers_a_remover"]), 2)
            self.assertNotEqual(self.cli("--check", schema).returncode, 0)
            with connection.cursor() as cursor:
                self.assertEqual(columns(cursor), before)
            migrate(connection)
            result = self.cli("--check", schema)
            self.assertEqual(result.returncode, 0, result.stderr)
            with connection.cursor() as cursor:
                plan = migration_plan(cursor)
                self.assertTrue(all(not value for value in plan.values()), plan)

    def test_esquema_nao_reconhecido_falha_antes_de_alterar(self):
        for invalid in (
            "DROP COLUMN rg",
            "MODIFY status_cliente ENUM('ATIVO','INATIVO','BLOQUEADO','DESCONHECIDO') NOT NULL DEFAULT 'ATIVO'",
        ):
            with self.subTest(invalid=invalid), self.database() as (connection, _):
                with connection.cursor() as cursor:
                    cursor.execute("ALTER TABLE cliente " + invalid)
                    before = columns(cursor)
                with self.assertRaises(RuntimeError):
                    migrate(connection)
                with connection.cursor() as cursor:
                    self.assertEqual(columns(cursor), before)
                    self.assertNotIn("schema_migration", columns(cursor))
