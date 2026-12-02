import base64
import json
from functools import wraps
from io import BytesIO

from flask import Blueprint, g, jsonify
from PIL import Image, UnidentifiedImageError

from api import ApiError, body, integer, money, text
from database import fetch_all, fetch_one, transaction
from routes.jwt_auth import jwt_permitido

extras_bp = Blueprint("extras", __name__, url_prefix="/extras")

_ATIVOS = (
    "RESERVA_PENDENTE",
    "RESERVA_CONFIRMADA",
    "EM_ANDAMENTO",
    "DEVOLVIDA_EM_ANALISE",
)


def _validar_fotos(data):
    fotos = data.get("fotos", [])
    if not isinstance(fotos, list) or len(fotos) > 10:
        raise ApiError("Máximo de 10 fotos por equipamento.")
    for foto in fotos:
        try:
            if not isinstance(foto, str) or len(foto) > 2_800_000:
                raise ValueError()
            raw = base64.b64decode(foto, validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.width * image.height > 16_000_000:
                    raise ValueError()
                image.verify()
        except (
            ValueError,
            OSError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
        ):
            raise ApiError("Foto inválida ou maior que 2 MB.") from None
    return fotos


def _admin_obrigatorio(funcao):
    @wraps(funcao)
    @jwt_permitido("funcionario")
    def decorada(*args, **kwargs):
        if g.identidade_jwt.get("perfil") != "ADMINISTRADOR":
            raise ApiError("Acesso restrito a administradores.", 403)
        return funcao(*args, **kwargs)

    return decorada


def _consulta_extras(where="", params=()):
    fotos_coluna = "e.fotos_json" if _tem_coluna_fotos() else "NULL"
    extras = fetch_all(
        f"""
        SELECT e.id_extra,e.codigo,e.nome,e.descricao,e.valor_diaria,
               e.quantidade_total,e.ativo,e.criado_em,e.atualizado_em,
               {fotos_coluna} AS fotos_json,
               (SELECT COALESCE(SUM(le.quantidade),0)
                  FROM locacao_extra le
                  JOIN locacao l ON l.id_locacao=le.id_locacao
                 WHERE le.id_extra=e.id_extra
                   AND l.status_locacao IN (%s,%s,%s,%s)
               ) AS quantidade_reservada,
               e.quantidade_total-(SELECT COALESCE(SUM(le2.quantidade),0)
                  FROM locacao_extra le2
                  JOIN locacao l2 ON l2.id_locacao=le2.id_locacao
                 WHERE le2.id_extra=e.id_extra
                   AND l2.status_locacao IN (%s,%s,%s,%s)
               ) AS quantidade_disponivel
        FROM equipamento_extra e
        {where}
        """,
        (*_ATIVOS, *_ATIVOS, *params),
    )
    # Evita o sort buffer do MySQL de produção (erro 1038); o catálogo é
    # limitado e pode ser ordenado com segurança depois da leitura.
    extras.sort(
        key=lambda item: (
            -int(item.get("ativo") or 0),
            str(item.get("nome") or "").casefold(),
        )
    )
    return extras


def _tem_coluna_fotos():
    row = fetch_one(
        "SELECT 1 AS existe FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='equipamento_extra' "
        "AND COLUMN_NAME='fotos_json' LIMIT 1"
    )
    return bool(row)


@extras_bp.get("")
def listar_extras():
    extras = _consulta_extras("WHERE e.ativo=1")
    for extra in extras:
        extra["fotos"] = json.loads(extra.pop("fotos_json") or "[]")
    return jsonify(extras=extras)


@extras_bp.get("/admin")
@_admin_obrigatorio
def listar_extras_admin():
    extras = _consulta_extras()
    for extra in extras:
        extra["fotos"] = json.loads(extra.pop("fotos_json") or "[]")
    return jsonify(extras=extras)


@extras_bp.post("/admin")
@_admin_obrigatorio
def criar_extra():
    data = body()
    fotos = _validar_fotos(data)
    codigo = text(data.get("codigo"), "codigo", 40).strip().lower()
    nome = text(data.get("nome"), "nome", 100)
    descricao = text(data.get("descricao"), "descricao", 255, True)
    valor = money(data.get("valor_diaria"), "valor_diaria", minimum=money("0"))
    quantidade = integer(data.get("quantidade_total", 0), "quantidade_total", 0)
    with transaction() as cur:
        if _tem_coluna_fotos():
            cur.execute(
                "INSERT INTO equipamento_extra "
                "(codigo,nome,descricao,valor_diaria,quantidade_total,fotos_json) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (codigo, nome, descricao, valor, quantidade, json.dumps(fotos)),
            )
        else:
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
    permitidos = {
        "nome",
        "descricao",
        "valor_diaria",
        "quantidade_total",
        "ativo",
        "fotos",
    }
    if not data or set(data) - permitidos:
        raise ApiError("Informe somente os campos editáveis do equipamento.")
    alteracoes = {}
    if "fotos" in data:
        if not _tem_coluna_fotos():
            raise ApiError("Fotos indisponíveis até a atualização do banco.", 503)
        alteracoes["fotos_json"] = json.dumps(_validar_fotos(data))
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


@extras_bp.delete("/admin/<int:id_extra>")
@_admin_obrigatorio
def excluir_extra(id_extra):
    """Remove um extra somente quando ele nunca foi usado em uma locação.

    Extras já vinculados a contratos não podem ser apagados sem quebrar o
    histórico; nesse caso o administrador deve desativá-los pela edição.
    """
    with transaction() as cur:
        cur.execute(
            "SELECT id_extra FROM equipamento_extra WHERE id_extra=%s FOR UPDATE",
            (id_extra,),
        )
        if not cur.fetchone():
            raise ApiError("Equipamento extra não encontrado.", 404)
        cur.execute(
            "SELECT 1 FROM locacao_extra WHERE id_extra=%s LIMIT 1", (id_extra,)
        )
        if cur.fetchone():
            raise ApiError(
                "Este extra já foi usado em uma locação. Desative-o para preservar o histórico.",
                409,
            )
        cur.execute("DELETE FROM equipamento_extra WHERE id_extra=%s", (id_extra,))
    return jsonify(message="Equipamento extra excluído.")
