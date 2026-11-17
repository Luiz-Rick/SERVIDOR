from flask import Blueprint, jsonify

from api import body, owner
from database import fetch_one
from routes.jwt_auth import jwt_obrigatorio, jwt_permitido
from services.locacao import COLUNAS, create, listing, transition

reservas_bp = Blueprint("reservas", __name__, url_prefix="/reservas")


@reservas_bp.get("")
@jwt_obrigatorio
def listar_reservas():
    return jsonify(reservas=listing(True))


@reservas_bp.get("/<int:id>")
@jwt_obrigatorio
def buscar_reserva(id):
    return jsonify(
        reserva=owner(
            fetch_one(f"SELECT {COLUNAS} FROM locacao WHERE id_locacao=%s", (id,))
        )
    )


@reservas_bp.post("")
@jwt_obrigatorio
def criar_reserva():
    record = create(body())
    return jsonify(
        id_reserva=record["id_locacao"], reserva=record, message="Reserva criada"
    ), 201


@reservas_bp.put("/<int:id>/aprovar")
@jwt_permitido("funcionario")
def aprovar_reserva(id):
    return jsonify(reserva=transition(id, "RESERVA_CONFIRMADA"))


@reservas_bp.put("/<int:id>/cancelar")
@jwt_obrigatorio
def cancelar_reserva(id):
    return jsonify(reserva=transition(id, "CANCELADA"))
