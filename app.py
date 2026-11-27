import json
import os
import time
import uuid

import pymysql
from flask import Flask, g, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from api import ApiError, JSONProvider
from config import ConfigurationError, get_db_config, validate_auth_config
from database import fetch_one
from firebase_service import db as firebase_db
from production_schema import REQUIRED_VERSIONS
from routes.admin import admin_bp
from routes.anuncios_motos import anuncios_motos_bp
from routes.autenticacao import aut_bp
from routes.fotos_cadastro import aut_fotos_bp
from routes.clientes import clientes_bp
from routes.contratos import contratos_bp
from routes.devolucao import devolucao_bp
from routes.extras import extras_bp
from routes.funcionarios import funcionarios_bp
from routes.jwt_auth import JWTConfiguracaoError
from routes.locacoes import locacoes_bp
from routes.manutencao import manutencao_bp
from routes.ia import ia_bp
from routes.modelos_motocicletas import modelo_motocicleta_bp
from routes.motocicleta import motocicleta_bp
from routes.pagamentos import pagamentos_bp
from routes.pagamentos_mercado import pagamentos_mp_bp
from routes.reservas import reservas_bp
from routes.sinistros import sinistros_bp

app = Flask(__name__)
app.json = JSONProvider(app)
proxy_hops = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))
if proxy_hops < 0 or proxy_hops > 5:
    raise RuntimeError("TRUSTED_PROXY_HOPS deve estar entre 0 e 5.")
if proxy_hops:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_hops, x_proto=proxy_hops)


@app.errorhandler(ApiError)
def api_error(error):
    return jsonify(error=error.message), error.status


@app.errorhandler(JWTConfiguracaoError)
@app.errorhandler(ConfigurationError)
def jwt_configuration_error(error):
    app.logger.error("Configuração obrigatória ausente ou inválida.")
    return jsonify(
        error="Serviço temporariamente indisponível; configuração pendente."
    ), 503


@app.errorhandler(pymysql.MySQLError)
def database_error(error):
    code = error.args[0] if error.args else None
    app.logger.error(
        "Falha MySQL: code=%s request_id=%s", code, getattr(g, "request_id", None)
    )
    if code in (1062, 1451, 1452, 3819):
        return jsonify(
            error="Operação viola integridade ou registro já existente."
        ), 409
    if code in (1205, 1213):
        return jsonify(error="Operação concorrente; tente novamente."), 409
    return jsonify(error="Serviço de dados temporariamente indisponível."), 503


@app.errorhandler(Exception)
def unexpected_error(error):
    if isinstance(error, HTTPException):
        return jsonify(error=error.description), error.code
    # Preserve the request id while logging the traceback. Registrar apenas
    # o tipo (por exemplo, ``TypeError``) impossibilita corrigir falhas reais
    # no ambiente publicado, especialmente durante a emissão contratual.
    app.logger.exception(
        "Falha interna: type=%s request_id=%s",
        type(error).__name__,
        getattr(g, "request_id", None),
    )
    return jsonify(error="Não foi possível concluir a operação."), 500


app.extensions["firebase_db"] = firebase_db
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY") or os.getenv(
    "CHAVE_SECRETA_DO_FLASK"
)
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY")
app.config["MAX_CONTENT_LENGTH"] = int(
    os.getenv("MAX_UPLOAD_BYTES", str(30 * 1024 * 1024))
)
app.config["UPLOAD_FOLDER"] = os.getenv("UPLOAD_FOLDER") or None

if os.getenv("APP_ENV", "development").lower() == "production":
    configuracoes_ausentes = [
        nome
        for nome, valor in (
            ("FLASK_SECRET_KEY", app.config["SECRET_KEY"]),
            ("JWT_SECRET_KEY", os.getenv("JWT_SECRET_KEY")),
            ("CORS_ORIGINS", os.getenv("CORS_ORIGINS")),
        )
        if not valor
    ]
    if configuracoes_ausentes:
        raise RuntimeError(
            "Configurações obrigatórias de produção ausentes: "
            + ", ".join(configuracoes_ausentes)
        )
    get_db_config()
    validate_auth_config()

origins_configurados = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:54321,http://localhost:5000",
)
origins = [
    origin.strip().rstrip("/")
    for origin in origins_configurados.split(",")
    if origin.strip()
]
if os.getenv("APP_ENV", "development").lower() != "production":
    origins.extend([r"^http://localhost(?::\d+)?$", r"^http://127\.0\.0\.1(?::\d+)?$"])
elif any(not origin.startswith("https://") or "*" in origin for origin in origins):
    raise RuntimeError(
        "CORS_ORIGINS de produção deve listar somente origens HTTPS explícitas."
    )

CORS(
    app,
    resources={
        r"/*": {
            "origins": origins,
            "methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            "allow_headers": [
                "content-type",
                "authorization",
                "idempotency-key",
                "x-payment-signature",
            ],
        }
    },
)
app.register_blueprint(aut_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(anuncios_motos_bp)
app.register_blueprint(aut_fotos_bp)
app.register_blueprint(clientes_bp)
app.register_blueprint(contratos_bp)
app.register_blueprint(funcionarios_bp)
app.register_blueprint(modelo_motocicleta_bp)
app.register_blueprint(motocicleta_bp)
app.register_blueprint(reservas_bp)
app.register_blueprint(locacoes_bp)
app.register_blueprint(pagamentos_bp)
app.register_blueprint(pagamentos_mp_bp)
app.register_blueprint(devolucao_bp)
app.register_blueprint(extras_bp)
app.register_blueprint(sinistros_bp)
app.register_blueprint(manutencao_bp)
app.register_blueprint(ia_bp)


@app.before_request
def iniciar_rastreamento_requisicao():
    g.request_id = str(uuid.uuid4())
    g.request_started_at = time.perf_counter()


@app.after_request
def registrar_requisicao(resposta):
    inicio = getattr(g, "request_started_at", time.perf_counter())
    request_id = getattr(g, "request_id", "unknown")
    duracao_ms = round((time.perf_counter() - inicio) * 1000, 2)
    app.logger.info(
        "Requisição recebida: %s %s %s",
        request.method,
        request.path,
        json.dumps(
            {
                "request_id": request_id,
                "method": request.method,
                "route": request.path,
                "status_code": resposta.status_code,
                "duration_ms": duracao_ms,
            },
            ensure_ascii=False,
        ),
    )
    resposta.headers["X-Request-ID"] = request_id
    return resposta


@app.route("/", methods=["GET"])
def home():
    return jsonify({"status": "ok", "message": "API funcionando"})


@app.route("/api/status", methods=["GET"])
def status():
    try:
        resultado = fetch_one("SELECT 1 AS health")
        schema = fetch_one(
            "SELECT COUNT(*) AS total FROM schema_migration WHERE version IN ("
            + ",".join(["%s"] * len(REQUIRED_VERSIONS))
            + ")",
            REQUIRED_VERSIONS,
        )
    except Exception:
        app.logger.exception("Health check do banco falhou")
        return jsonify({"status": "degraded", "database": "unavailable"}), 503

    if (
        not resultado
        or resultado.get("health") != 1
        or not schema
        or schema.get("total") != len(REQUIRED_VERSIONS)
    ):
        return jsonify({"status": "degraded", "database": "unavailable"}), 503
    return jsonify({"status": "ok", "database": "ok"}), 200


@app.route("/api/exemplo", methods=["GET"])
def exemplo():
    return jsonify({"status": "sucesso", "mensagem": "Conectado ao backend!"})


if __name__ == "__main__":
    get_db_config()
    validate_auth_config()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
