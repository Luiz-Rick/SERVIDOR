from flask import Blueprint, jsonify

from api import body, owner
from database import fetch_one
from routes.jwt_auth import jwt_obrigatorio, jwt_permitido
from services.locacao import COLUNAS, create, listing, transition

locacoes_bp = Blueprint("locacoes", __name__, url_prefix="/locacoes")


@locacoes_bp.get("")
@jwt_obrigatorio
def listar_locacoes():
    return jsonify(locacoes=listing())


@locacoes_bp.get("/<int:id>")
@jwt_obrigatorio
def buscar_locacao(id):
    return jsonify(
        locacao=owner(
            fetch_one(f"SELECT {COLUNAS} FROM locacao WHERE id_locacao=%s", (id,))
        )
    )


@locacoes_bp.post("")
@jwt_permitido("funcionario")
def criar_locacao():
    data = body()
    if "id_reserva" in data:
        return jsonify(
            locacao=transition(data["id_reserva"], "RESERVA_CONFIRMADA")
        ), 200
    return jsonify(locacao=create(data)), 201


@locacoes_bp.put("/<int:id>/status")
@jwt_permitido("funcionario")
def atualizar_status(id):
    data = body()
    return jsonify(locacao=transition(id, data.get("status"), data))
