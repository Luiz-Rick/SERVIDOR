import os
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from dotenv import load_dotenv

import jwt
from flask import current_app, g, jsonify, request
load_dotenv()

_TEMPO_EXPIRACAO_TOKEN = timedelta(hours=1)


class JWTConfiguracaoError(RuntimeError):
    pass


def _chave_jwt():
    chave = (
        current_app.config.get("JWT_SECRET_KEY")
        or current_app.config.get("SECRET_KEY")
        or os.getenv("JWT_SECRET_KEY")
        or os.getenv("FLASK_SECRET_KEY")
        or os.getenv("CHAVE_SECRETA_DO_FLASK")
    )
    if not isinstance(chave, str) or not chave:
        raise JWTConfiguracaoError(
            "Configure JWT_SECRET_KEY ou FLASK_SECRET_KEY para habilitar JWT"
        )
    return chave


def criar_token_acesso(usuario_id, tipo_usuario):
    agora = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(usuario_id),
            "tipo_usuario": tipo_usuario,
            "jti": secrets.token_urlsafe(24),
            "iat": agora,
            "exp": agora + _TEMPO_EXPIRACAO_TOKEN,
        },
        _chave_jwt(),
        algorithm="HS256",
    )


def criar_token_upload_cadastro(usuario_id):
    agora = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(usuario_id),
            "tipo_usuario": "cliente",
            "finalidade": "cadastro_fotos",
            "jti": secrets.token_urlsafe(24),
            "iat": agora,
            "exp": agora + timedelta(minutes=15),
        },
        _chave_jwt(),
        algorithm="HS256",
    )


def jwt_obrigatorio(funcao):
    @wraps(funcao)
    def decorada(*args, **kwargs):
        try:
            chave = _chave_jwt()
        except JWTConfiguracaoError:
            current_app.logger.error("JWT não configurado no servidor")
            return jsonify({"error": "Autenticação indisponível"}), 503

        esquema, separador, token = request.headers.get(
            "Authorization", ""
        ).partition(" ")
        if esquema.lower() != "bearer" or not separador or not token.strip():
            return jsonify({"error": "Token Bearer obrigatório"}), 401

        try:
            identidade = jwt.decode(
                token.strip(),
                chave,
                algorithms=["HS256"],
                options={"require": ["exp", "iat", "sub", "tipo_usuario"]},
            )
        except jwt.InvalidTokenError:
            return jsonify({"error": "Token inválido ou expirado"}), 401

        usuario_id = identidade["sub"]
        tipo_usuario = identidade["tipo_usuario"]
        if (
            not isinstance(usuario_id, str)
            or not usuario_id.isdigit()
            or tipo_usuario not in {"cliente", "funcionario"}
        ):
            return jsonify({"error": "Token inválido ou expirado"}), 401

        g.identidade_jwt = {
            "id": int(usuario_id),
            "tipo_usuario": tipo_usuario,
            "finalidade": identidade.get("finalidade"),
            "jti": identidade["jti"],
            "iat": identidade["iat"],
            "exp": identidade["exp"],
        }
        return funcao(*args, **kwargs)

    return decorada


def jwt_permitido(*tipos):
    def decorador(funcao):
        @wraps(funcao)
        def decorada(*args, **kwargs):
            resposta = jwt_obrigatorio(_verificar_tipo)(*args, **kwargs)
            return resposta

        def _verificar_tipo(*args, **kwargs):
            identidade = getattr(g, "identidade_jwt", None)
            if identidade is None or identidade["tipo_usuario"] not in tipos:
                return jsonify({"error": "Acesso não autorizado"}), 403
            return funcao(*args, **kwargs)

        return decorada

    return decorador


def jwt_upload_cadastro_obrigatorio(funcao):
    @wraps(funcao)
    def decorada(*args, **kwargs):
        def verificar_finalidade(*args, **kwargs):
            identidade = getattr(g, "identidade_jwt", None)
            if (
                identidade is None
                or identidade["tipo_usuario"] != "cliente"
                or identidade.get("finalidade") != "cadastro_fotos"
            ):
                return jsonify({"error": "Token de envio de cadastro inválido"}), 403
            return funcao(*args, **kwargs)

        return jwt_obrigatorio(verificar_finalidade)(*args, **kwargs)

    return decorada
