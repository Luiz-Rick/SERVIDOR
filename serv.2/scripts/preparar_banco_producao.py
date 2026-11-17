"""Cria railway ou migra o existente; cópia opcional nunca sobrescreve destino."""

import argparse
import base64
import hashlib
import json
import re
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pymysql

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import ConfigurationError, get_db_config
from migrate import migrate
from production_schema import preflight, required_columns


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", value):
        raise ValueError("Nome de banco inválido.")
    return value


def encode(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return {"bytes_base64": base64.b64encode(value).decode()}
    raise TypeError("Tipo de dado não suportado na conferência.")


def digest_row(digest, row):
    digest.update(
        json.dumps(
            row, default=encode, ensure_ascii=False, separators=(",", ":")
        ).encode()
    )
    digest.update(b"\n")


def clone(config, source_name, destination_name):
    """Snapshot InnoDB, fluxo limitado em memória e comparação de cada registro."""
    source_name, destination_name = name(source_name), name(destination_name)
    if source_name == destination_name:
        raise ValueError(
            "Para preservar railway existente, execute sem --origem. A cópia exige outro nome."
        )
    server_config = {key: value for key, value in config.items() if key != "database"}
    source = pymysql.connect(
        **server_config, database=source_name, cursorclass=pymysql.cursors.DictCursor
    )
    destination = pymysql.connect(
        **server_config, cursorclass=pymysql.cursors.DictCursor
    )
    try:
        with source.cursor() as cur:
            preflight(cur)
            cur.execute(
                "SELECT TABLE_NAME AS name,ENGINE AS engine,AUTO_INCREMENT AS next_id FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_TYPE='BASE TABLE'"
            )
            tables = cur.fetchall()
            unknown = {row["name"] for row in tables} - set(required_columns())
            if unknown or any(row["engine"] != "InnoDB" for row in tables):
                raise ValueError(
                    "Origem contém tabelas/engine fora do schema suportado; exige mapeamento antes da cópia."
                )
            cur.execute(
                "SELECT TABLE_NAME AS name FROM information_schema.VIEWS WHERE TABLE_SCHEMA=DATABASE()"
            )
            if {row["name"] for row in cur.fetchall()} - {"vw_central_loca_ja"}:
                raise ValueError("Views adicionais exigem mapeamento antes da cópia.")
            cur.execute(
                "SELECT TABLE_NAME AS name,COLUMN_NAME AS column_name,EXTRA AS extra,COLUMN_KEY AS column_key FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() ORDER BY TABLE_NAME,ORDINAL_POSITION"
            )
            metadata = {}
            for row in cur.fetchall():
                metadata.setdefault(row["name"], []).append(row)
            cur.execute(
                "SELECT TABLE_NAME AS name,REFERENCED_TABLE_NAME AS parent FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_NAME IS NOT NULL"
            )
            relations = cur.fetchall()
        with destination.cursor() as cur:
            cur.execute(
                "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
                (destination_name,),
            )
            if cur.fetchone():
                raise ValueError(
                    "O destino da cópia já existe. Nenhum dado foi sobrescrito."
                )
            cur.execute(
                f"CREATE DATABASE `{destination_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        destination.select_db(destination_name)
        migrate(destination, initialize=True)
        with destination.cursor() as cur:
            for table in tables:
                if table["next_id"] is not None:
                    cur.execute(
                        f"ALTER TABLE `{table['name']}` AUTO_INCREMENT={int(table['next_id'])}"
                    )
        pending = {row["name"] for row in tables} - {"schema_migration"}
        order = []
        while pending:
            available = sorted(
                table
                for table in pending
                if not any(
                    row["name"] == table and row["parent"] in pending
                    for row in relations
                )
            )
            if not available:
                raise ValueError(
                    "Referências cíclicas exigem mapeamento antes da cópia."
                )
            order.extend(available)
            pending -= set(available)
        source.rollback()
        with source.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        destination.begin()
        report = {}
        for table in order:
            source_columns = metadata[table]
            all_names = [row["column_name"] for row in source_columns]
            writable = [
                row["column_name"]
                for row in source_columns
                if not any(
                    kind in row["extra"]
                    for kind in ("STORED GENERATED", "VIRTUAL GENERATED")
                )
            ]
            primary = [
                row["column_name"]
                for row in source_columns
                if row["column_key"] == "PRI"
            ]
            if not primary:
                raise ValueError(f"Tabela {table} sem chave primária para conferência.")
            with destination.cursor() as cur:
                cur.execute(
                    "SELECT COLUMN_NAME AS name FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s",
                    (table,),
                )
                if set(all_names) - {row["name"] for row in cur.fetchall()}:
                    raise ValueError(
                        f"Colunas adicionais em {table} exigem mapeamento. Origem preservada."
                    )
            projection = ",".join(f"`{column}`" for column in all_names)
            ordering = ",".join(f"`{column}`" for column in primary)
            query = f"SELECT {projection} FROM `{table}` ORDER BY {ordering}"
            insert = (
                f"INSERT INTO `{table}` ("
                + ",".join(f"`{column}`" for column in writable)
                + ") VALUES ("
                + ",".join(["%s"] * len(writable))
                + ")"
            )
            original_hash, copied_hash = hashlib.sha256(), hashlib.sha256()
            original_count = copied_count = 0
            positions = [all_names.index(column) for column in writable]
            with (
                source.cursor(pymysql.cursors.SSCursor) as reader,
                destination.cursor() as writer,
            ):
                reader.execute(query)
                while batch := reader.fetchmany(20):
                    for row in batch:
                        digest_row(original_hash, row)
                    writer.executemany(
                        insert,
                        [tuple(row[index] for index in positions) for row in batch],
                    )
                    original_count += len(batch)
            with destination.cursor(pymysql.cursors.SSCursor) as reader:
                reader.execute(query)
                while batch := reader.fetchmany(20):
                    for row in batch:
                        digest_row(copied_hash, row)
                    copied_count += len(batch)
            if (
                original_count != copied_count
                or original_hash.digest() != copied_hash.digest()
            ):
                raise ValueError(
                    f"A conferência falhou em {table}. Origem preservada; cópia não confirmada."
                )
            report[table] = original_count
        destination.commit()
        return report
    except Exception:
        destination.rollback()
        raise
    finally:
        source.rollback()
        source.close()
        destination.close()


def prepare(config, destination_name="railway"):
    destination_name = name(destination_name)
    server_config = {key: value for key, value in config.items() if key != "database"}
    with pymysql.connect(
        **server_config, cursorclass=pymysql.cursors.DictCursor
    ) as connection:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s",
                (destination_name,),
            )
            if not cur.fetchone():
                cur.execute(
                    f"CREATE DATABASE `{destination_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
        connection.select_db(destination_name)
        with connection.cursor() as cur:
            cur.execute("SHOW TABLES")
            empty = not cur.fetchone()
        migrate(connection, initialize=empty)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--nome", default="railway")
    parser.add_argument(
        "--origem",
        help="Opcional: copiar de outro banco do mesmo servidor para um destino ainda inexistente.",
    )
    args = parser.parse_args()
    try:
        config = get_db_config()
        if args.origem:
            report = clone(config, args.origem, args.nome)
            print(
                json.dumps(
                    {"destino": args.nome, "registros_conferidos": report}, indent=2
                )
            )
        else:
            prepare(config, args.nome)
            print(f"Banco {args.nome} preparado; dados existentes preservados.")
    except (ConfigurationError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except pymysql.MySQLError as error:
        raise SystemExit(
            f"Operação interrompida por erro MySQL {error.args[0]}; origem preservada. Verifique o destino antes de retomar."
        ) from None


if __name__ == "__main__":
    main()
