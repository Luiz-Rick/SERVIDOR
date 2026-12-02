"""Migração aditiva; não abre conexões nem aplica DDL durante import da API."""

import argparse
import hashlib
import json
import re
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


def _column_exists(cursor, table, column):
    cursor.execute(
        "SELECT 1 FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME=%s",
        (table, column),
    )
    return cursor.fetchone() is not None


def _index_exists(cursor, table, columns):
    cursor.execute(
        "SELECT INDEX_NAME,NON_UNIQUE,GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS columns_list "
        "FROM information_schema.STATISTICS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s "
        "GROUP BY INDEX_NAME,NON_UNIQUE",
        (table,),
    )
    expected = ",".join(columns)
    return any(
        not row["NON_UNIQUE"] and row["columns_list"] == expected
        for row in cursor.fetchall()
    )


def repair_checkout_schema(cursor):
    """Completa o pagamento legado sem armazenar dados sensiveis de cartao."""
    if not _column_exists(cursor, "pagamento", "chave_idempotencia"):
        cursor.execute(
            "ALTER TABLE pagamento ADD COLUMN chave_idempotencia VARCHAR(80) NULL"
        )
    cursor.execute(
        "UPDATE pagamento SET chave_idempotencia=CONCAT('legacy-',id_pagamento) "
        "WHERE chave_idempotencia IS NULL OR chave_idempotencia=''"
    )
    cursor.execute(
        "SELECT 1 FROM pagamento GROUP BY id_locacao,chave_idempotencia "
        "HAVING COUNT(*)>1 LIMIT 1"
    )
    if cursor.fetchone():
        raise RuntimeError(
            "Pagamentos legados possuem chaves de idempotencia duplicadas."
        )
    cursor.execute(
        "ALTER TABLE pagamento MODIFY COLUMN chave_idempotencia VARCHAR(80) NOT NULL"
    )

    if not _column_exists(cursor, "pagamento", "confirmado_em"):
        cursor.execute("ALTER TABLE pagamento ADD COLUMN confirmado_em DATETIME NULL")
    if not _column_exists(cursor, "pagamento", "criado_em"):
        cursor.execute("ALTER TABLE pagamento ADD COLUMN criado_em DATETIME NULL")
    payment_origin = (
        "data_hora"
        if _column_exists(cursor, "pagamento", "data_hora")
        else "CURRENT_TIMESTAMP"
    )
    cursor.execute(
        f"UPDATE pagamento SET criado_em=COALESCE(criado_em,{payment_origin})"
    )
    cursor.execute(
        "ALTER TABLE pagamento MODIFY COLUMN criado_em DATETIME NOT NULL "
        "DEFAULT CURRENT_TIMESTAMP"
    )

    if not _column_exists(cursor, "sinistro", "criado_em"):
        cursor.execute("ALTER TABLE sinistro ADD COLUMN criado_em DATETIME NULL")
    incident_origin = (
        "data_hora"
        if _column_exists(cursor, "sinistro", "data_hora")
        else "CURRENT_TIMESTAMP"
    )
    cursor.execute(
        f"UPDATE sinistro SET criado_em=COALESCE(criado_em,{incident_origin})"
    )
    cursor.execute(
        "ALTER TABLE sinistro MODIFY COLUMN criado_em DATETIME NOT NULL "
        "DEFAULT CURRENT_TIMESTAMP"
    )

    cursor.execute(
        "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='pagamento' AND COLUMN_NAME='status'"
    )
    status_column = cursor.fetchone()
    if not status_column:
        raise RuntimeError("Coluna pagamento.status ausente.")
    known_statuses = {
        "PENDENTE",
        "PROCESSANDO",
        "APROVADO",
        "RECUSADO",
        "CONFIRMADO",
        "CANCELADO",
        "ESTORNADO",
    }
    configured_statuses = set(
        re.findall(r"'([^']+)'", status_column["COLUMN_TYPE"])
    )
    if configured_statuses - known_statuses:
        raise RuntimeError("Estados de pagamento legados nao reconhecidos.")
    cursor.execute(
        "ALTER TABLE pagamento MODIFY COLUMN status "
        "ENUM('PENDENTE','PROCESSANDO','APROVADO','RECUSADO','CONFIRMADO','CANCELADO','ESTORNADO') "
        "NOT NULL DEFAULT 'PENDENTE'"
    )
    cursor.execute("UPDATE pagamento SET status='CONFIRMADO' WHERE status='APROVADO'")
    cursor.execute("UPDATE pagamento SET status='PENDENTE' WHERE status='PROCESSANDO'")
    cursor.execute("UPDATE pagamento SET status='CANCELADO' WHERE status='RECUSADO'")
    cursor.execute(
        "ALTER TABLE pagamento MODIFY COLUMN status "
        "ENUM('PENDENTE','CONFIRMADO','CANCELADO','ESTORNADO') "
        "NOT NULL DEFAULT 'PENDENTE'"
    )
    cursor.execute(
        "ALTER TABLE pagamento MODIFY COLUMN codigo_transacao VARCHAR(150) NULL"
    )

    if not _index_exists(
        cursor, "pagamento", ("id_locacao", "chave_idempotencia")
    ):
        cursor.execute(
            "CREATE UNIQUE INDEX uk_pagamento_idempotencia "
            "ON pagamento (id_locacao,chave_idempotencia)"
        )
    cursor.execute(
        "SELECT 1 FROM pagamento WHERE codigo_transacao IS NOT NULL "
        "GROUP BY codigo_transacao HAVING COUNT(*)>1 LIMIT 1"
    )
    if cursor.fetchone():
        raise RuntimeError("Pagamentos possuem codigos de transacao duplicados.")
    if not _index_exists(cursor, "pagamento", ("codigo_transacao",)):
        cursor.execute(
            "CREATE UNIQUE INDEX uk_pagamento_transacao "
            "ON pagamento (codigo_transacao)"
        )


def add_payment_preference_id(cursor):
    if not _column_exists(cursor, "pagamento", "preferencia_id"):
        cursor.execute(
            "ALTER TABLE pagamento ADD COLUMN preferencia_id VARCHAR(150) NULL"
        )
    if not _index_exists(cursor, "pagamento", ("preferencia_id",)):
        cursor.execute(
            "CREATE UNIQUE INDEX uk_pagamento_preferencia "
            "ON pagamento (preferencia_id)"
        )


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
                "006_reparo_pagamentos_checkout",
                "007_preferencia_pagamento",
                "008_fotos_equipamentos",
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
                # A coluna de fotos foi adicionada depois da criação inicial da
                # tabela. Revalide-a em toda inicialização para reparar bancos
                # em que a migração 008 já estava registrada antes da coluna.
                if version == "008_fotos_equipamentos" and not _column_exists(
                    cur, "equipamento_extra", "fotos_json"
                ):
                    cur.execute(
                        "ALTER TABLE equipamento_extra ADD COLUMN fotos_json JSON NULL"
                    )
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
                    elif version == "006_reparo_pagamentos_checkout":
                        repair_checkout_schema(cur)
                    elif version == "007_preferencia_pagamento":
                        add_payment_preference_id(cur)
                    if version not in {
                        "003_motivo_rejeicao",
                        "004_pagamentos_financeiro",
                        "006_reparo_pagamentos_checkout",
                        "007_preferencia_pagamento",
                        "008_fotos_equipamentos",
                    }:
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
