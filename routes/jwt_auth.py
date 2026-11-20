import os
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import current_app, g, jsonify, request

from api import ApiError
from database import fetch_one


class JWTConfiguracaoError(RuntimeError):
    pass


ACCESS_TOKEN_SECONDS = 8 * 60 * 60


def _chave_jwt():
    chave = current_app.config.get("JWT_SECRET_KEY") or os.getenv("JWT_SECRET_KEY")
    if not isinstance(chave, str) or len(chave.encode()) < 32:
        raise JWTConfiguracaoError("JWT_SECRET_KEY deve possuir pelo menos 32 bytes.")
    return chave


def _token(usuario_id, tipo, finalidade, versao=0):
    agora = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(usuario_id),
            "tipo_usuario": tipo,
            "finalidade": finalidade,
            "jti": secrets.token_urlsafe(24),
            "versao": versao,
            "iat": agora,
            "exp": agora
            + timedelta(seconds=900 if finalidade == "cadastro_fotos" else ACCESS_TOKEN_SECONDS),
        },
        _chave_jwt(),
        algorithm="HS256",
    )


def criar_token_acesso(usuario_id, tipo_usuario, versao=0):
    return _token(usuario_id, tipo_usuario, "acesso", versao)


def criar_token_upload_cadastro(usuario_id, versao=0):
    return _token(usuario_id, "cliente", "cadastro_fotos", versao)


def _proteger(funcao, finalidade):
    @wraps(funcao)
    def decorada(*args, **kwargs):
        try:
            chave = _chave_jwt()
        except JWTConfiguracaoError:
            return jsonify(error="Autenticação indisponível."), 503
        esquema, _, token = request.headers.get("Authorization", "").partition(" ")
        if esquema.lower() != "bearer" or not token:
            raise ApiError("Token Bearer obrigatório.", 401)
        try:
            claim = jwt.decode(
                token,
                chave,
                algorithms=["HS256"],
                options={
                    "require": [
                        "exp",
                        "iat",
                        "sub",
                        "tipo_usuario",
                        "finalidade",
                        "jti",
                        "versao",
                    ]
                },
            )
        except jwt.ExpiredSignatureError:
            raise ApiError("Token expirado.", 401) from None
        except jwt.InvalidTokenError:
            raise ApiError("Token inválido.", 401) from None
        if (
            not isinstance(claim["sub"], str)
            or not claim["sub"].isdigit()
            or int(claim["sub"]) <= 0
            or claim["tipo_usuario"] not in ("cliente", "funcionario")
            or not isinstance(claim["jti"], str)
            or not claim["jti"]
            or type(claim["versao"]) is not int
        ):
            raise ApiError("Token inválido.", 401)
        if claim["finalidade"] != finalidade:
            raise ApiError("Token não autorizado para esta finalidade.", 403)
        tipo = claim["tipo_usuario"]
        if finalidade == "cadastro_fotos" and tipo != "cliente":
            raise ApiError("Token de envio inválido.", 403)
        tabela = "cliente" if tipo == "cliente" else "funcionario"
        idcol = "id_cliente" if tipo == "cliente" else "id_funcionario"
        statuscol = "status_cliente" if tipo == "cliente" else "status_funcionario"
        extra = ",perfil,cargo" if tipo == "funcionario" else ""
        row = fetch_one(
            f"SELECT {idcol} AS id,{statuscol} AS status,versao_token{extra} FROM {tabela} WHERE {idcol}=%s AND NOT EXISTS (SELECT 1 FROM sessao_revogada WHERE jti=%s)",
            (int(claim["sub"]), claim["jti"]),
        )
        allowed = (
            ("PENDENTE",)
            if finalidade == "cadastro_fotos"
            else ("ATIVO", "APROVADO")
            if tipo == "cliente"
            else ("ATIVO",)
        )
        if (
            not row
            or row["status"] not in allowed
            or row["versao_token"] != claim["versao"]
        ):
            raise ApiError("Sessão revogada ou usuário indisponível.", 401)
        if tipo == "funcionario" and (row.get("cargo") or "").strip().casefold() == "vendedor":
            consultas = {
                ("GET", "/funcionarios/frota"),
                ("GET", "/funcionarios/reservas"),
                ("GET", "/auth/sessao"),
                ("GET", "/auth/me"),
                ("GET", "/auth/sessoes"),
                ("POST", "/auth/logout"),
                ("POST", "/auth/senha"),
            }
            if (request.method, request.path.rstrip("/")) not in consultas:
                raise ApiError("Acesso restrito ao vendedor.", 403)
        g.identidade_jwt = {
            "id": int(claim["sub"]),
            "tipo_usuario": tipo,
            **{k: claim[k] for k in ("finalidade", "jti", "iat", "exp", "versao")},
            "perfil": row.get("perfil"),
            "cargo": row.get("cargo"),
        }
        return funcao(*args, **kwargs)

    return decorada


def jwt_obrigatorio(funcao):
    return _proteger(funcao, "acesso")


def jwt_upload_cadastro_obrigatorio(funcao):
    return _proteger(funcao, "cadastro_fotos")


def jwt_permitido(*tipos):
    def decorador(funcao):
        @wraps(funcao)
        @jwt_obrigatorio
        def decorada(*args, **kwargs):
            if g.identidade_jwt["tipo_usuario"] not in tipos:
                raise ApiError("Acesso não autorizado.", 403)
            return funcao(*args, **kwargs)

        return decorada

    return decorador
