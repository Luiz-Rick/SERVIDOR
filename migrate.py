"""Migração aditiva; não abre conexões nem aplica DDL durante import da API."""

import argparse
import hashlib
import json
from pathlib import Path

import pymysql
import sqlparse

from config import ConfigurationError, get_db_config
from production_schema import migration_plan, preflight, prepare, validate_ready

BASE = Path(__file__).parent / "database"


def statements(cursor, script):
    for statement in sqlparse.split(script):
        if statement.strip():
            cursor.execute(statement)


def migrate(connection, initialize=False):
    with connection.cursor() as cur:
        cur.execute("SELECT GET_LOCK('locaja_schema_migration',30) AS acquired")
        if cur.fetchone()["acquired"] != 1:
            raise RuntimeError("Outra migração está em execução.")
        try:
            cur.execute("SHOW TABLES LIKE 'cliente'")
            existing = cur.fetchone()
            if initialize:
                if existing:
                    raise RuntimeError(
                        "--init requer banco vazio; use apenas migrate.py em banco existente."
                    )
                statements(cur, (BASE / "loca_ja.sql").read_text(encoding="utf-8"))
            elif not existing:
                raise RuntimeError("Banco vazio: utilize --init explicitamente.")
            # Falhar em esquema legado evita inferir ou descartar dados históricos.
            cur.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='cliente'"
            )
            if "nome_cliente" not in {row["COLUMN_NAME"] for row in cur.fetchall()}:
                raise RuntimeError(
                    "Esquema legado não consolidado: exige mapeamento e backup antes da migração."
                )
            preflight(cur)
            cur.execute(
                "CREATE TABLE IF NOT EXISTS schema_migration (version VARCHAR(100) PRIMARY KEY, checksum CHAR(64) NOT NULL, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            script = (BASE / "migrations/001_operacional.sql").read_text(
                encoding="utf-8"
            )
            # A etapa de colunas é reentrante porque DDL faz commit implícito no MySQL.
            columns = {
                "cliente": [
                    ("versao_token", "INT NOT NULL DEFAULT 0"),
                    ("documentos_enviados", "TINYINT(1) NOT NULL DEFAULT 0"),
                    ("cnh_categoria", "VARCHAR(4) NULL"),
                ],
                "funcionario": [("versao_token", "INT NOT NULL DEFAULT 0")],
                "motocicleta": [("id_modelo", "INT NULL")],
                "anuncio_moto": [
                    ("id_modelo", "INT NULL"),
                    ("fotos_json", "JSON NULL"),
                ],
                "locacao": [("id_anuncio", "VARCHAR(80) NULL")],
                "token_recuperacao": [("tentativas", "INT NOT NULL DEFAULT 0")],
            }
            checksum = hashlib.sha256((script + repr(columns)).encode()).hexdigest()
            cur.execute(
                "SELECT checksum FROM schema_migration WHERE version='001_operacional'"
            )
            applied = cur.fetchone()
            if applied and applied["checksum"] != checksum:
                raise RuntimeError(
                    "Checksum divergente: migração já aplicada foi modificada."
                )
            # A produção fornecida não contém anúncio/campos de análise. A ponte
            # precisa preceder as FKs da 001, cujo checksum permanece intacto.
            prepare(cur, statements)
            connection.commit()
            if not applied:
                statements(cur, script)
                for table, additions in columns.items():
                    for name, definition in additions:
                        cur.execute(
                            "SELECT 1 FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME=%s",
                            (table, name),
                        )
                        if not cur.fetchone():
                            cur.execute(
                                f"ALTER TABLE `{table}` ADD COLUMN `{name}` {definition}"
                            )
                for table, name, definition in [
                    (
                        "motocicleta",
                        "fk_moto_modelo",
                        "FOREIGN KEY (id_modelo) REFERENCES modelo_motocicleta(id_modelo) ON DELETE RESTRICT",
                    ),
                    (
                        "anuncio_moto",
                        "fk_anuncio_modelo",
                        "FOREIGN KEY (id_modelo) REFERENCES modelo_motocicleta(id_modelo) ON DELETE RESTRICT",
                    ),
                    (
                        "locacao",
                        "fk_locacao_anuncio",
                        "FOREIGN KEY (id_anuncio) REFERENCES anuncio_moto(id_anuncio) ON DELETE RESTRICT",
                    ),
                    (
                        "cliente",
                        "fk_cliente_analista",
                        "FOREIGN KEY (id_funcionario_analise) REFERENCES funcionario(id_funcionario) ON DELETE RESTRICT",
                    ),
                ]:
                    cur.execute(
                        "SELECT 1 FROM information_schema.TABLE_CONSTRAINTS WHERE CONSTRAINT_SCHEMA=DATABASE() AND TABLE_NAME=%s AND CONSTRAINT_NAME=%s",
                        (table, name),
                    )
                    if not cur.fetchone():
                        cur.execute(
                            f"ALTER TABLE `{table}` ADD CONSTRAINT `{name}` {definition}"
                        )
                cur.execute(
                    "SHOW INDEX FROM locacao WHERE Key_name='idx_locacao_disponibilidade'"
                )
                if not cur.fetchone():
                    cur.execute(
                        "CREATE INDEX idx_locacao_disponibilidade ON locacao (id_motocicleta,status_locacao,data_hora_inicio,data_hora_devolucao_prevista)"
                    )
                # Triggers antigos atualizam disponibilidade sem verificar contratos/manutenções.
                # A sincronização passa a ocorrer sob bloqueio no serviço transacional.
                cur.execute("DROP TRIGGER IF EXISTS trg_locacao_after_update")
                cur.execute("DROP TRIGGER IF EXISTS trg_manutencao_after_update")
                cur.execute(
                    "INSERT INTO schema_migration (version,checksum) VALUES ('001_operacional',%s)",
                    (checksum,),
                )
                connection.commit()
            for version in (
                "002_contratos_assinados",
                "003_motivo_rejeicao",
                "004_pagamentos_financeiro",
                "005_extras_locacao",
            ):
                extra_script = (BASE / "migrations" / f"{version}.sql").read_text(
                    encoding="utf-8"
                )
                extra_checksum = hashlib.sha256(extra_script.encode()).hexdigest()
                cur.execute(
                    "SELECT checksum FROM schema_migration WHERE version=%s", (version,)
                )
                previous = cur.fetchone()
                if previous and previous["checksum"] != extra_checksum:
                    raise RuntimeError(f"Checksum divergente na migração {version}.")
                if not previous:
                    if version == "003_motivo_rejeicao":
                        # MySQL 8 não aceita ADD COLUMN IF NOT EXISTS. O SQL
                        # histórico permanece com o checksum original, e a
                        # aplicação condicional fica no migrador reentrante.
                        cur.execute(
                            "SELECT 1 FROM information_schema.COLUMNS "
                            "WHERE TABLE_SCHEMA=DATABASE() "
                            "AND TABLE_NAME='cliente' AND COLUMN_NAME='motivo_rejeicao'"
                        )
                        if not cur.fetchone():
                            cur.execute(
                                "ALTER TABLE cliente ADD COLUMN `motivo_rejeicao` "
                                "VARCHAR(500) NULL AFTER id_funcionario_analise"
                            )
                    elif version == "004_pagamentos_financeiro":
                        additions = [
                            ("ambiente", "VARCHAR(10) NOT NULL DEFAULT 'test'"),
                            ("status_externo", "VARCHAR(20) NULL"),
                            ("valor_aprovado", "DECIMAL(12,2) NULL"),
                            ("moeda", "VARCHAR(3) NULL"),
                            ("taxa", "DECIMAL(10,2) NULL"),
                            (
                                "data_criacao",
                                "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP",
                            ),
                            (
                                "data_atualizacao",
                                "TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP "
                                "ON UPDATE CURRENT_TIMESTAMP",
                            ),
                        ]
                        for name, definition in additions:
                            cur.execute(
                                "SELECT 1 FROM information_schema.COLUMNS "
                                "WHERE TABLE_SCHEMA=DATABASE() "
                                "AND TABLE_NAME='pagamento' AND COLUMN_NAME=%s",
                                (name,),
                            )
                            if not cur.fetchone():
                                cur.execute(
                                    f"ALTER TABLE pagamento "
                                    f"ADD COLUMN `{name}` {definition}"
                                )
                    if version not in {"003_motivo_rejeicao", "004_pagamentos_financeiro"}:
                        statements(cur, extra_script)
                    cur.execute(
                        "INSERT INTO schema_migration (version,checksum) VALUES (%s,%s)",
                        (version, extra_checksum),
                    )
                    connection.commit()
            validate_ready(cur)
        finally:
            cur.execute("SELECT RELEASE_LOCK('locaja_schema_migration')")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--init",
        action="store_true",
        help="Instala schema apenas em banco vazio, sem seeds.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--plan", action="store_true", help="Inspeção somente leitura; não aplica DDL."
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="Valida compatibilidade sem alterar dados ou schema.",
    )
    args = parser.parse_args()
    if args.init and (args.plan or args.check):
        parser.error("--init não pode ser combinado com --plan/--check.")
    conn = None
    try:
        conn = pymysql.connect(
            **get_db_config(), cursorclass=pymysql.cursors.DictCursor
        )
        if args.plan:
            with conn.cursor() as cursor:
                plan = migration_plan(cursor)
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        elif args.check:
            with conn.cursor() as cursor:
                validate_ready(cursor)
            print("Schema compatível com o backend; nenhuma alteração aplicada.")
        else:
            migrate(conn, args.init)
            print("Schema validado; migrações de produção aplicadas ou já presentes.")
    except (ConfigurationError, RuntimeError, pymysql.MySQLError) as error:
        if isinstance(error, pymysql.MySQLError):
            raise SystemExit(
                f"Migração interrompida por erro MySQL (código {error.args[0]}). Revise a cópia de homologação; não ignore falhas."
            ) from None
        raise SystemExit(str(error)) from None
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
