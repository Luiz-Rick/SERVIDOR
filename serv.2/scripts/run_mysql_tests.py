"""Executa MySQL descartável, migra e roda a suíte com queries reais.

python scripts/run_mysql_tests.py --mysqld "C:/Program Files/MySQL/MySQL Server 8.0/bin/mysqld.exe"
CI pode usar --existing com TEST_DB_* apontando exclusivamente a banco *_test.
"""

import argparse
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mysqld")
    parser.add_argument("--existing", action="store_true")
    parser.add_argument(
        "--production-schema",
        action="store_true",
        help="Instala a estrutura anonimizada enviada para produção antes de migrar.",
    )
    args = parser.parse_args()
    process = None
    temp = None
    connection = None
    try:
        if args.existing:
            config = {
                name: os.environ["TEST_DB_" + name.upper()]
                for name in ("host", "port", "user", "password", "name")
            }
            config["port"] = int(config["port"])
            config["database"] = config.pop("name")
            if not config["database"].endswith("_test"):
                raise RuntimeError("Integração exige nome de banco terminado em _test.")
            connection = pymysql.connect(
                **config, cursorclass=pymysql.cursors.DictCursor
            )
            # Recusa banco com tabelas: não reaproveitar dados de aplicação.
            with connection.cursor() as cursor:
                cursor.execute("SHOW TABLES")
                if cursor.fetchone():
                    raise RuntimeError("--existing requer banco de testes vazio.")
        else:
            if not args.mysqld:
                parser.error("Informe --mysqld ou --existing.")
            exe = Path(args.mysqld).resolve()
            temp = tempfile.TemporaryDirectory(prefix="locaja-mysql-")
            data = Path(temp.name) / "data"
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            subprocess.run(
                [
                    str(exe),
                    "--no-defaults",
                    "--initialize-insecure",
                    "--basedir=" + str(exe.parent.parent),
                    "--datadir=" + str(data),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            logfile = open(Path(temp.name) / "server.log", "w")
            process = subprocess.Popen(
                [
                    str(exe),
                    "--no-defaults",
                    "--basedir=" + str(exe.parent.parent),
                    "--datadir=" + str(data),
                    "--port=" + str(port),
                    "--bind-address=127.0.0.1",
                    "--mysqlx=OFF",
                    "--console",
                ],
                stdout=logfile,
                stderr=logfile,
                creationflags=flags,
            )
            deadline = time.monotonic() + 45
            while True:
                try:
                    connection = pymysql.connect(
                        host="127.0.0.1",
                        port=port,
                        user="root",
                        cursorclass=pymysql.cursors.DictCursor,
                    )
                    break
                except pymysql.OperationalError:
                    if time.monotonic() > deadline or process.poll() is not None:
                        raise RuntimeError("MySQL isolado não iniciou.")
                    time.sleep(0.2)
            password = secrets.token_urlsafe(32)
            with connection.cursor() as cursor:
                cursor.execute(
                    "CREATE DATABASE locaja_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                cursor.execute(
                    "ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (password,)
                )
            connection.select_db("locaja_test")
            config = {
                "host": "127.0.0.1",
                "port": port,
                "user": "root",
                "password": password,
                "database": "locaja_test",
            }
        for key, value in config.items():
            os.environ["TEST_DB_" + ("NAME" if key == "database" else key.upper())] = (
                str(value)
            )
        from migrate import migrate, statements

        if args.production_schema:
            with connection.cursor() as cursor:
                statements(
                    cursor,
                    (ROOT / "tests/fixtures/producao_20261115.sql").read_text(
                        encoding="utf-8"
                    ),
                )
            migrate(connection)
        else:
            migrate(connection, initialize=True)
        migrate(connection)
        print(
            "MySQL real isolado: schema instalado e migração reexecutada.", flush=True
        )
        connection.close()
        connection = None
        env = dict(os.environ, LOCAJA_MYSQL_TESTS="1")
        return subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
            cwd=ROOT,
            env=env,
        ).returncode
    finally:
        if connection:
            connection.close()
        if process:
            # O executável Windows pode supervisionar outro mysqld. SHUTDOWN SQL
            # encerra o servidor e seus filhos antes de remover a pasta temporária.
            try:
                shutdown = pymysql.connect(**config)
                shutdown.cursor().execute("SHUTDOWN")
                shutdown.close()
            except (pymysql.MySQLError, UnboundLocalError):
                process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            logfile.close()
        if temp:
            temp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
