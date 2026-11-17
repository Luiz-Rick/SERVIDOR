from flask import Blueprint, g, jsonify

from api import ApiError, audit, body, instant, integer, money, text
from database import fetch_all, transaction
from routes.jwt_auth import jwt_permitido
from services.locacao import sync_moto

manutencao_bp = Blueprint("manutencao", __name__, url_prefix="/manutencoes")


@manutencao_bp.get("")
@jwt_permitido("funcionario")
def listar_manutencoes():
    return jsonify(
        fetch_all("SELECT * FROM manutencao ORDER BY id_manutencao DESC LIMIT 500")
    )


@manutencao_bp.post("")
@jwt_permitido("funcionario")
def criar_manutencao():
    data = body()
    moto_id = integer(data.get("id_motocicleta"), "id_motocicleta")
    tipo = data.get("tipo_manutencao")
    if tipo not in ("PREVENTIVA", "CORRETIVA", "REVISAO"):
        raise ApiError("Tipo inválido.")
    descricao = text(
        data.get("descricao_servico", data.get("descricao")), "descricao_servico", 4000
    )
    inicio = instant(
        data.get("data_inicio_manutencao", data.get("data_inicio")),
        "data_inicio_manutencao",
    )
    km = money(
        data.get("quilometragem_manutencao", data.get("quilometragem")),
        "quilometragem",
        scale=1,
    )
    custo = money(
        data.get("custo_manutencao", data.get("valor", 0)), "custo_manutencao"
    )
    with transaction() as cur:
        cur.execute(
            "SELECT * FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE", (moto_id,)
        )
        moto = cur.fetchone()
        if not moto:
            raise ApiError("Motocicleta não encontrada.", 404)
        if moto["status_motocicleta"] != "DISPONIVEL":
            raise ApiError(
                "Unidade comprometida; cancele reservas ou conclua operação antes da manutenção.",
                409,
            )
        cur.execute(
            "SELECT 1 FROM locacao WHERE id_motocicleta=%s AND status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA','EM_ANDAMENTO','DEVOLVIDA_EM_ANALISE') LIMIT 1",
            (moto_id,),
        )
        if cur.fetchone():
            raise ApiError("Unidade possui contrato ativo.", 409)
        if km < moto["quilometragem_atual"]:
            raise ApiError("Quilometragem inferior à atual.", 409)
        cur.execute(
            """INSERT INTO manutencao (id_motocicleta,id_funcionario_responsavel,tipo_manutencao,
          descricao_servico,data_inicio_manutencao,quilometragem_manutencao,custo_manutencao,
          oficina_responsavel,observacoes_manutencao) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                moto_id,
                g.identidade_jwt["id"],
                tipo,
                descricao,
                inicio,
                km,
                custo,
                text(
                    data.get("oficina_responsavel", data.get("oficina")),
                    "oficina",
                    150,
                    True,
                ),
                text(
                    data.get("observacoes_manutencao", data.get("observacoes")),
                    "observacoes",
                    4000,
                    True,
                ),
            ),
        )
        id = cur.lastrowid
        sync_moto(cur, moto_id)
        audit(cur, "CRIAR_MANUTENCAO", "manutencao", id)
    return jsonify(id_manutencao=id, message="Manutenção registrada"), 201


@manutencao_bp.put("/<int:id>/status")
@jwt_permitido("funcionario")
def atualizar_status(id):
    data = body()
    status = data.get("status")
    with transaction() as cur:
        cur.execute(
            "SELECT id_motocicleta FROM manutencao WHERE id_manutencao=%s", (id,)
        )
        row = cur.fetchone()
        if not row:
            raise ApiError("Manutenção não encontrada.", 404)
        cur.execute(
            "SELECT id_motocicleta FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE",
            (row["id_motocicleta"],),
        )
        cur.execute("SELECT * FROM manutencao WHERE id_manutencao=%s FOR UPDATE", (id,))
        item = cur.fetchone()
        transitions = {
            "AGENDADA": ("EM_ANDAMENTO", "CANCELADA"),
            "EM_ANDAMENTO": ("CONCLUIDA", "CANCELADA"),
        }
        if status not in transitions.get(item["status_manutencao"], ()):
            raise ApiError("Transição inválida.", 409)
        if status == "CONCLUIDA":
            fim = instant(
                data.get("data_conclusao_manutencao"), "data_conclusao_manutencao"
            )
            if fim < item["data_inicio_manutencao"]:
                raise ApiError("Conclusão anterior ao início.")
            cur.execute(
                "UPDATE manutencao SET data_conclusao_manutencao=%s WHERE id_manutencao=%s",
                (fim, id),
            )
            cur.execute(
                "UPDATE motocicleta SET quilometragem_atual=GREATEST(quilometragem_atual,%s) WHERE id_motocicleta=%s",
                (item["quilometragem_manutencao"], item["id_motocicleta"]),
            )
        cur.execute(
            "UPDATE manutencao SET status_manutencao=%s WHERE id_manutencao=%s",
            (status, id),
        )
        sync_moto(cur, item["id_motocicleta"])
        audit(cur, status, "manutencao", id)
    return jsonify(message="Manutenção atualizada")
