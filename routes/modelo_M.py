from flask import Blueprint, jsonify

from api import ApiError, body, integer, money, text
from database import execute_query, fetch_all, fetch_one
from routes.admin import administrador_obrigatorio
from routes.jwt_auth import jwt_obrigatorio

modelo_motocicleta_bp = Blueprint("modelo_motocicleta", __name__, url_prefix="/modelos")


@modelo_motocicleta_bp.get("")
@jwt_obrigatorio
def listar_modelos():
    return jsonify(
        fetch_all(
            "SELECT * FROM modelo_motocicleta WHERE status='ATIVO' ORDER BY id_modelo LIMIT 500"
        )
    )


@modelo_motocicleta_bp.get("/<int:id>")
@jwt_obrigatorio
def buscar_modelo(id):
    row = fetch_one("SELECT * FROM modelo_motocicleta WHERE id_modelo=%s", (id,))
    if not row:
        raise ApiError("Modelo não encontrado.", 404)
    return jsonify(row)


@modelo_motocicleta_bp.post("")
@administrador_obrigatorio
def criar_modelo():
    data = body()
    values = (
        text(data.get("marca"), "marca", 50),
        text(data.get("modelo"), "modelo", 100),
        text(data.get("categoria"), "categoria", 80),
        text(str(data.get("cilindrada", "")), "cilindrada", 40),
        integer(data.get("ano_modelo"), "ano_modelo", 1900, 2200),
        money(data.get("valor_diaria"), "valor_diaria"),
    )
    id = execute_query(
        "INSERT INTO modelo_motocicleta (marca,modelo,categoria,cilindrada,ano_modelo,valor_diaria) VALUES (%s,%s,%s,%s,%s,%s)",
        values,
    )
    return jsonify(id_modelo=id, message="Modelo cadastrado"), 201
