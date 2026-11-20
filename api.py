"""Validação e contratos HTTP compartilhados (sem acesso a credenciais)."""

import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import g, request
from flask.json.provider import DefaultJSONProvider


class ApiError(Exception):
    def __init__(self, message, status=400):
        self.message, self.status = message, status


class JSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, Decimal):
            return format(value, "f")
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return DefaultJSONProvider.default(value)


def body():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ApiError("O corpo deve ser um objeto JSON.")
    return value


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def password(value, name="senha", minimum=8, strong=False, personal_values=()):
    if not isinstance(value, str) or not minimum <= len(value) <= 256:
        raise ApiError(f"{name} deve possuir entre {minimum} e 256 caracteres.")
    if strong:
        lowered = value.casefold()
        forbidden = {
            "12345678",
            "123456789",
            "123456",
            "password123",
            "admin123",
            "senha1234",
        }
        predictable = (
            value.isdigit()
            or "123456" in value
            or "qwerty" in lowered
            or "abcdef" in lowered
        )
        personal = [
            str(item).casefold()
            for item in personal_values
            if isinstance(item, str) and len(item.strip()) >= 3
        ]
        if (
            len(value) < 12
            or not re.search(r"[A-Z]", value)
            or not re.search(r"[a-z]", value)
            or not re.search(r"\d", value)
            or not re.search(r"[^A-Za-z0-9]", value)
            or lowered in forbidden
            or predictable
            or any(item in lowered for item in personal)
        ):
            raise ApiError(
                f"{name} deve ter ao menos 12 caracteres, maiúscula, minúscula, número e símbolo; não use sequências, senhas comuns ou dados pessoais."
            )
    return value


def text(value, name, maximum=150, optional=False):
    if optional and value in (None, ""):
        return None
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ApiError(f"{name} inválido (máximo {maximum} caracteres).")
    return value.strip()


def integer(value, name, minimum=1, maximum=2147483647):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not minimum <= value <= maximum
    ):
        raise ApiError(f"{name} deve ser um inteiro entre {minimum} e {maximum}.")
    return value


def money(value, name="valor", minimum=Decimal("0"), scale=2):
    try:
        if isinstance(value, bool) or value is None:
            raise ValueError()
        result = Decimal(str(value))
        if (
            not result.is_finite()
            or result < minimum
            or result > Decimal("99999999.99")
        ):
            raise ValueError()
        if result != result.quantize(Decimal(10) ** -scale):
            raise ValueError()
        return result.quantize(Decimal(10) ** -scale)
    except (ValueError, InvalidOperation):
        raise ApiError(
            f"{name} inválido; use valor decimal não negativo com até {scale} casas."
        ) from None


def day(value, name):
    try:
        result = date.fromisoformat(value)
        if result.isoformat() != value:
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise ApiError(f"{name}: use AAAA-MM-DD.") from None


def instant(value, name):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo:
            result = result.astimezone(timezone.utc).replace(tzinfo=None)
        # O schema usa DATETIME sem frações; normalizar antes de comparar/gravar.
        return result.replace(microsecond=0)
    except (ValueError, TypeError, AttributeError):
        raise ApiError(f"{name}: use data/hora ISO 8601 (UTC).") from None


def email(value):
    value = text(value, "email", 150).lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ApiError("E-mail inválido.")
    return value


def boolean(value, name):
    if not isinstance(value, bool):
        raise ApiError(f"{name} deve ser booleano.")
    return value


def documento(value, kind):
    number = re.sub(r"[^0-9]", "", text(value, kind, 20))
    if len(number) != 11 or len(set(number)) == 1:
        raise ApiError(f"{kind} inválido.")
    base = [int(n) for n in number[:9]]
    if kind == "CPF":
        d1 = (sum(n * (10 - i) for i, n in enumerate(base)) * 10) % 11 % 10
        d2 = (sum(n * (11 - i) for i, n in enumerate(base + [d1])) * 10) % 11 % 10
    else:
        d1 = sum(n * (9 - i) for i, n in enumerate(base)) % 11
        discount = 2 if d1 == 10 else 0
        d1 = 0 if d1 == 10 else d1
        d2 = (sum(n * (i + 1) for i, n in enumerate(base)) % 11 - discount) % 11
        d2 = 0 if d2 == 10 else d2
    if number[-2:] != f"{d1}{d2}":
        raise ApiError(f"{kind} inválido; confira os dígitos.")
    return number


def owner(record):
    if not record or (
        g.identidade_jwt["tipo_usuario"] == "cliente"
        and record["id_cliente"] != g.identidade_jwt["id"]
    ):
        raise ApiError("Recurso não encontrado.", 404)
    return record


def audit(cursor, action, table, record_id):
    identity = g.identidade_jwt
    cursor.execute(
        "INSERT INTO log_auditoria (id_funcionario, acao_realizada, tabela_afetada, "
        "id_registro_afetado, endereco_ip) VALUES (%s,%s,%s,%s,%s)",
        (
            identity["id"] if identity["tipo_usuario"] == "funcionario" else None,
            action,
            table,
            record_id,
            request.remote_addr,
        ),
    )
