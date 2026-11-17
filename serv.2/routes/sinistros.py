from flask import Blueprint, g, jsonify

from api import ApiError, audit, body, integer, money, text
from database import fetch_all, transaction
from routes.jwt_auth import jwt_obrigatorio
from services.locacao import get_locked

sinistros_bp = Blueprint("sinistros", __name__, url_prefix="/sinistros")


@sinistros_bp.get("")
@jwt_obrigatorio
def listar_sinistros():
    filtro = (
        " WHERE l.id_cliente=%s"
        if g.identidade_jwt["tipo_usuario"] == "cliente"
        else ""
    )
    params = (g.identidade_jwt["id"],) if filtro else ()
    return jsonify(
        sinistros=fetch_all(
            "SELECT s.*,l.id_motocicleta FROM sinistro s JOIN locacao l ON l.id_locacao=s.id_locacao"
            + filtro
            + " ORDER BY s.id_sinistro DESC LIMIT 500",
            params,
        )
    )


@sinistros_bp.post("")
@jwt_obrigatorio
def criar_sinistro():
    data = body()
    id = integer(data.get("id_locacao"), "id_locacao")
    tipo = data.get("tipo_sinistro")
    if tipo not in ("ACIDENTE", "FURTO", "ROUBO", "AVARIA", "OUTRO"):
        raise ApiError("Tipo de sinistro inválido.")
    descricao = text(data.get("descricao"), "descricao", 4000)
    with transaction() as cur:
        contrato, moto = get_locked(cur, id)
        if data.get("id_motocicleta", moto["id_motocicleta"]) != moto["id_motocicleta"]:
            raise ApiError("Motocicleta não corresponde ao contrato.", 409)
        if contrato["status_locacao"] not in (
            "EM_ANDAMENTO",
            "DEVOLVIDA_EM_ANALISE",
            "COM_PENDENCIA_FINANCEIRA",
        ):
            raise ApiError("Contrato não permite registro de sinistro.", 409)
        cliente = g.identidade_jwt["tipo_usuario"] == "cliente"
        if cliente and ("valor_prejuizo" in data or "valor_franquia" in data):
            raise ApiError("Avaliação de valores é exclusiva da equipe.", 403)
        cur.execute(
            """INSERT INTO sinistro (id_locacao,tipo_sinistro,descricao,local_ocorrencia,
           valor_prejuizo,valor_franquia,observacoes) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (
                id,
                tipo,
                descricao,
                text(data.get("local_ocorrencia"), "local_ocorrencia", 255, True),
                money(data.get("valor_prejuizo", 0), "valor_prejuizo"),
                money(data.get("valor_franquia", 0), "valor_franquia"),
                text(data.get("observacoes"), "observacoes", 4000, True),
            ),
        )
        sinistro = cur.lastrowid
        audit(cur, "CRIAR_SINISTRO", "sinistro", sinistro)
    return jsonify(id_sinistro=sinistro, message="Sinistro registrado"), 201
