from flask import Blueprint, jsonify

from api import ApiError, body, integer, money, text
from database import fetch_all, fetch_one, transaction
from routes.admin import administrador_obrigatorio
from routes.jwt_auth import jwt_permitido

motocicleta_bp = Blueprint("motocicleta", __name__, url_prefix="/motocicletas")


@motocicleta_bp.get("")
@jwt_permitido("funcionario")
def listar_motocicletas():
    return jsonify(
        fetch_all("SELECT * FROM motocicleta ORDER BY id_motocicleta DESC LIMIT 500")
    )


@motocicleta_bp.get("/<int:id>")
@jwt_permitido("funcionario")
def buscar_motocicleta(id):
    row = fetch_one("SELECT * FROM motocicleta WHERE id_motocicleta=%s", (id,))
    if not row:
        raise ApiError("Motocicleta não encontrada.", 404)
    return jsonify(row)


@motocicleta_bp.post("")
@administrador_obrigatorio
def criar_motocicleta():
    data = body()
    modelo = integer(data.get("id_modelo"), "id_modelo")
    with transaction() as cur:
        cur.execute(
            "SELECT * FROM modelo_motocicleta WHERE id_modelo=%s AND status='ATIVO'",
            (modelo,),
        )
        m = cur.fetchone()
        if not m:
            raise ApiError("Modelo não encontrado.", 404)
        cur.execute(
            """INSERT INTO motocicleta (id_modelo,placa,chassi,renavam,marca,modelo,ano_fabricacao,
          cor,quilometragem_atual,valor_diaria_padrao,valor_franquia_padrao)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                modelo,
                text(data.get("placa"), "placa", 10).upper(),
                text(data.get("chassi"), "chassi", 20, True),
                text(data.get("renavam"), "renavam", 15, True),
                m["marca"],
                m["modelo"],
                integer(data.get("ano_fabricacao"), "ano_fabricacao", 1900, 2200),
                text(data.get("cor"), "cor", 30, True),
                money(
                    data.get("quilometragem_atual", 0), "quilometragem_atual", scale=1
                ),
                money(
                    data.get("valor_diaria_padrao", m["valor_diaria"]),
                    "valor_diaria_padrao",
                ),
                money(data.get("valor_franquia_padrao", 0), "valor_franquia_padrao"),
            ),
        )
        id = cur.lastrowid
    return jsonify(id_motocicleta=id, message="Motocicleta cadastrada"), 201


@motocicleta_bp.put("/<int:id>/modelo")
@administrador_obrigatorio
def vincular_modelo(id):
    model_id = integer(body().get("id_modelo"), "id_modelo")
    with transaction() as cur:
        cur.execute(
            "SELECT * FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE", (id,)
        )
        moto = cur.fetchone()
        if not moto:
            raise ApiError("Motocicleta não encontrada.", 404)
        cur.execute(
            "SELECT marca,modelo FROM modelo_motocicleta WHERE id_modelo=%s",
            (model_id,),
        )
        modelo = cur.fetchone()
        if not modelo:
            raise ApiError("Modelo não encontrado.", 404)
        if (
            moto["marca"].casefold() != modelo["marca"].casefold()
            or moto["modelo"].casefold() != modelo["modelo"].casefold()
        ):
            raise ApiError(
                "Modelo não corresponde à identificação física; reconcilie os dados explicitamente.",
                409,
            )
        cur.execute(
            "UPDATE motocicleta SET id_modelo=%s WHERE id_motocicleta=%s",
            (model_id, id),
        )
    return jsonify(message="Modelo vinculado")
