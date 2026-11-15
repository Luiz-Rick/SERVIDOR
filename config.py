import os
from pathlib import Path

from dotenv import load_dotenv

# Variáveis definidas vazias pelo terminal Windows não devem impedir que o .env
# local forneça a configuração. Valores efetivos do ambiente continuam tendo
# prioridade sobre o arquivo.
for _nome in ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"):
    if os.getenv(_nome) == "":
        os.environ.pop(_nome)

load_dotenv(Path(__file__).with_name(".env"), encoding="utf-8-sig")


class ConfigurationError(RuntimeError):
    pass


def _variavel(nome, *aliases):
    for candidato in (nome, *aliases):
        if not candidato:
            continue
        valor = os.getenv(candidato)
        if valor is not None:
            return valor
    return None


_VARIAVEIS_BANCO_OBRIGATORIAS = (
    "DB_HOST",
    "DB_PORT",
    "DB_USER",
    "DB_PASSWORD",
    "DB_NAME",
)


def _inteiro(nome, valor):
    try:
        return int(valor)
    except ValueError as erro:
        raise ConfigurationError(f"{nome} deve ser um número inteiro") from erro


def get_db_config():
    ausentes = [
        nome
        for nome in _VARIAVEIS_BANCO_OBRIGATORIAS
        if not _variavel(
            nome,
            "NOME_DO_BANCO_DE_DADOS" if nome == "DB_NAME" else None,
        )
    ]
    if ausentes:
        raise ConfigurationError(
            "Variáveis obrigatórias do banco ausentes: " + ", ".join(ausentes)
        )

    config = {
        "host": os.environ["DB_HOST"],
        "port": _inteiro("DB_PORT", os.environ["DB_PORT"]),
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "database": _variavel("DB_NAME", "NOME_DO_BANCO_DE_DADOS"),
        "charset": os.getenv("DB_CHARSET", "utf8mb4"),
    }
    if os.getenv("DB_SSL_CA"):
        config.update(
            ssl_ca=os.environ["DB_SSL_CA"],
            ssl_verify_cert=True,
            ssl_verify_identity=True,
        )
    return config


def validate_auth_config():
    missing = [
        name
        for name in ("JWT_SECRET_KEY", "FLASK_SECRET_KEY")
        if len((os.getenv(name) or "").encode()) < 32
    ]
    if missing:
        raise ConfigurationError(
            "Configure chaves com pelo menos 32 bytes: " + ", ".join(missing)
        )
