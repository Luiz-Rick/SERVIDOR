from flask import Blueprint, g, jsonify

from api import body
from database import fetch_all
from routes.jwt_auth import jwt_obrigatorio, jwt_permitido
from services.locacao import COLUNAS, devolver

devolucao_bp = Blueprint("devolucao", __name__, url_prefix="/devolucoes")


@devolucao_bp.get("")
@jwt_obrigatorio
def listar_devolucoes():
    clause = (
        " AND id_cliente=%s" if g.identidade_jwt["tipo_usuario"] == "cliente" else ""
    )
    params = (g.identidade_jwt["id"],) if clause else ()
    return jsonify(
        devolucoes=fetch_all(
            f"SELECT {COLUNAS} FROM locacao WHERE data_hora_devolucao_real IS NOT NULL"
            + clause
            + " ORDER BY id_locacao DESC LIMIT 500",
            params,
        )
    )


@devolucao_bp.post("")
@jwt_permitido("funcionario")
def criar_devolucao():
    record = devolver(body())
    return jsonify(
        id_devolucao=record["id_locacao"],
        devolucao=record,
        message="Devolução registrada",
    ), 201
