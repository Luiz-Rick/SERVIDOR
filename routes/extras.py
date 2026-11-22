from functools import wraps

from flask import Blueprint, g, jsonify

from api import ApiError, body, integer, money, text
from database import fetch_all, transaction
from routes.jwt_auth import jwt_permitido

extras_bp = Blueprint("extras", __name__, url_prefix="/extras")

_ATIVOS = (
    "RESERVA_PENDENTE",
    "RESERVA_CONFIRMADA",
    "EM_ANDAMENTO",
    "DEVOLVIDA_EM_ANALISE",
)


def _admin_obrigatorio(funcao):
    @wraps(funcao)
    @jwt_permitido("funcionario")
    def decorada(*args, **kwargs):
        if g.identidade_jwt.get("perfil") != "ADMINISTRADOR":
            raise ApiError("Acesso restrito a administradores.", 403)
        return funcao(*args, **kwargs)

    return decorada


def _consulta_extras(where="", params=()):
    return fetch_all(
        f"""
        SELECT e.id_extra,e.codigo,e.nome,e.descricao,e.valor_diaria,
               e.quantidade_total,e.ativo,e.criado_em,e.atualizado_em,
               e.quantidade_total-COALESCE(SUM(
                 CASE WHEN l.status_locacao IN (%s,%s,%s,%s)
                 THEN le.quantidade ELSE 0 END),0) AS quantidade_disponivel
        FROM equipamento_extra e
        LEFT JOIN locacao_extra le ON le.id_extra=e.id_extra
        LEFT JOIN locacao l ON l.id_locacao=le.id_locacao
        {where}
        GROUP BY e.id_extra
        ORDER BY e.ativo DESC,e.nome
        """,
        (*_ATIVOS, *params),
    )


@extras_bp.get("")
def listar_extras():
    extras = _consulta_extras("WHERE e.ativo=1")
    return jsonify(extras=extras)


@extras_bp.get("/admin")
@_admin_obrigatorio
def listar_extras_admin():
    return jsonify(extras=_consulta_extras())


@extras_bp.post("/admin")
@_admin_obrigatorio
def criar_extra():
    data = body()
    codigo = text(data.get("codigo"), "codigo", 40).strip().lower()
    nome = text(data.get("nome"), "nome", 100)
    descricao = text(data.get("descricao"), "descricao", 255, True)
    valor = money(data.get("valor_diaria"), "valor_diaria", minimum=money("0"))
    quantidade = integer(data.get("quantidade_total", 0), "quantidade_total", 0)
    with transaction() as cur:
        cur.execute(
            "INSERT INTO equipamento_extra "
            "(codigo,nome,descricao,valor_diaria,quantidade_total) "
            "VALUES (%s,%s,%s,%s,%s)",
            (codigo, nome, descricao, valor, quantidade),
        )
        extra_id = cur.lastrowid
    return jsonify(id_extra=extra_id), 201


@extras_bp.patch("/admin/<int:id_extra>")
@_admin_obrigatorio
def editar_extra(id_extra):
    data = body()
    permitidos = {"nome", "descricao", "valor_diaria", "quantidade_total", "ativo"}
    if not data or set(data) - permitidos:
        raise ApiError("Informe somente os campos editáveis do equipamento.")
    alteracoes = {}
    if "nome" in data:
        alteracoes["nome"] = text(data["nome"], "nome", 100)
    if "descricao" in data:
        alteracoes["descricao"] = text(data["descricao"], "descricao", 255, True)
    if "valor_diaria" in data:
        alteracoes["valor_diaria"] = money(
            data["valor_diaria"], "valor_diaria", minimum=money("0")
        )
    if "quantidade_total" in data:
        alteracoes["quantidade_total"] = integer(
            data["quantidade_total"], "quantidade_total", 0
        )
    if "ativo" in data:
        if not isinstance(data["ativo"], bool):
            raise ApiError("ativo deve ser booleano.")
        alteracoes["ativo"] = int(data["ativo"])
    with transaction() as cur:
        cur.execute(
            "SELECT quantidade_total FROM equipamento_extra WHERE id_extra=%s FOR UPDATE",
            (id_extra,),
        )
        atual = cur.fetchone()
        if not atual:
            raise ApiError("Equipamento extra não encontrado.", 404)
        if "quantidade_total" in alteracoes:
            cur.execute(
                "SELECT COALESCE(SUM(le.quantidade),0) AS reservado "
                "FROM locacao_extra le JOIN locacao l ON l.id_locacao=le.id_locacao "
                "WHERE le.id_extra=%s AND l.status_locacao IN (%s,%s,%s,%s)",
                (id_extra, *_ATIVOS),
            )
            reservado = int(cur.fetchone()["reservado"] or 0)
            if alteracoes["quantidade_total"] < reservado:
                raise ApiError(
                    f"A quantidade não pode ser menor que o estoque reservado ({reservado}).",
                    409,
                )
        cur.execute(
            "UPDATE equipamento_extra SET "
            + ",".join(f"{campo}=%s" for campo in alteracoes)
            + " WHERE id_extra=%s",
            (*alteracoes.values(), id_extra),
        )
    return jsonify(message="Equipamento extra atualizado.")
