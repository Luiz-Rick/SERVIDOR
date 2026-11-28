"""Reservas, contratos e devoluções compartilham o registro consolidado locacao."""

import math
import secrets
from decimal import Decimal

from flask import current_app, g

from api import ApiError, audit, boolean, instant, integer, money, owner, text, utcnow
from database import fetch_all, transaction

ATIVOS = (
    "RESERVA_PENDENTE",
    "RESERVA_CONFIRMADA",
    "EM_ANDAMENTO",
    "DEVOLVIDA_EM_ANALISE",
)
COLUNAS = (
    "id_locacao,codigo_contrato,id_cliente,id_motocicleta,id_anuncio,"
    "data_hora_inicio,data_hora_devolucao_prevista,data_hora_devolucao_real,"
    "valor_diaria_contratada,quantidade_diarias,valor_base_locacao,valor_total_final,"
    "valor_franquia_contratada,status_locacao,quilometragem_inicial,quilometragem_final,"
    "valor_avarias,valor_adicional_atraso_km,observacoes_devolucao"
)


def get_locked(cursor, id_locacao, system=False):
    # Todas as operações da frota seguem unidade -> contrato.
    cursor.execute(
        "SELECT id_motocicleta,id_cliente FROM locacao WHERE id_locacao=%s",
        (id_locacao,),
    )
    target = cursor.fetchone()
    if system:
        if not target:
            raise ApiError("Contrato não encontrado.", 404)
    else:
        owner(target)
    cursor.execute(
        "SELECT * FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE",
        (target["id_motocicleta"],),
    )
    moto = cursor.fetchone()
    cursor.execute(
        "SELECT * FROM locacao WHERE id_locacao=%s FOR UPDATE", (id_locacao,)
    )
    row = cursor.fetchone()
    return (row if system else owner(row)), moto


def conflict(cursor, moto_id, inicio, fim):
    cursor.execute(
        """SELECT id_locacao FROM locacao WHERE id_motocicleta=%s
        AND (status_locacao IN ('EM_ANDAMENTO','DEVOLVIDA_EM_ANALISE')
          OR (status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA')
            AND data_hora_inicio < %s AND data_hora_devolucao_prevista > %s))
        LIMIT 1 FOR UPDATE""",
        (moto_id, fim, inicio),
    )
    return cursor.fetchone() is not None


def sync_moto(cursor, moto_id):
    cursor.execute(
        "SELECT status_motocicleta FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE",
        (moto_id,),
    )
    if cursor.fetchone()["status_motocicleta"] == "INATIVA":
        return
    cursor.execute(
        """SELECT 1 FROM manutencao
           WHERE id_motocicleta=%s
             AND (status_manutencao='EM_ANDAMENTO'
                  OR (status_manutencao='AGENDADA'
                      AND data_inicio_manutencao <= UTC_TIMESTAMP()))
           LIMIT 1""",
        (moto_id,),
    )
    status = "MANUTENCAO" if cursor.fetchone() else "DISPONIVEL"
    cursor.execute(
        "SELECT 1 FROM locacao WHERE id_motocicleta=%s AND status_locacao IN ('EM_ANDAMENTO','DEVOLVIDA_EM_ANALISE') LIMIT 1",
        (moto_id,),
    )
    if cursor.fetchone():
        status = "LOCADA"
    elif status != "MANUTENCAO":
        cursor.execute(
            "SELECT 1 FROM locacao WHERE id_motocicleta=%s AND status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA') LIMIT 1",
            (moto_id,),
        )
        if cursor.fetchone():
            status = "RESERVADA"
    cursor.execute(
        "UPDATE motocicleta SET status_motocicleta=%s WHERE id_motocicleta=%s",
        (status, moto_id),
    )


def period(data):
    inicio = instant(
        data.get("data_hora_inicio", data.get("data_hora_retirada_prevista")),
        "data_hora_inicio",
    )
    fim = instant(
        data.get("data_hora_devolucao_prevista"), "data_hora_devolucao_prevista"
    )
    if (
        inicio < utcnow()
        or fim <= inicio
        or (fim - inicio).total_seconds() > 90 * 86400
    ):
        raise ApiError(
            "Período inválido: retirada futura e devolução posterior, até 90 dias."
        )
    return inicio, fim


def create(data):
    inicio, fim = period(data)
    forma_garantia = data.get("forma_garantia_caucao", "CARTAO_CREDITO")
    if forma_garantia not in ("PIX", "CARTAO_CREDITO"):
        raise ApiError("Forma de pagamento inválida.")
    identidade = g.identidade_jwt
    cliente_id = (
        identidade["id"]
        if identidade["tipo_usuario"] == "cliente"
        else integer(data.get("id_cliente"), "id_cliente")
    )
    if (
        identidade["tipo_usuario"] == "cliente"
        and data.get("id_cliente", cliente_id) != cliente_id
    ):
        raise ApiError("Cliente não autorizado.", 403)
    unidade = data.get("id_motocicleta")
    anuncio_id = data.get("id_anuncio")
    if unidade is not None:
        integer(unidade, "id_motocicleta")
    if anuncio_id is not None:
        text(anuncio_id, "id_anuncio", 80)
    if unidade is None and anuncio_id is None:
        raise ApiError("Informe id_anuncio ou id_motocicleta.")
    extras_solicitados = data.get("extras", [])
    if extras_solicitados is None:
        extras_solicitados = []
    if not isinstance(extras_solicitados, list):
        raise ApiError("extras deve ser uma lista.")
    extras_quantidades = {}
    for item in extras_solicitados:
        if not isinstance(item, dict):
            raise ApiError("Cada extra deve informar id_extra e quantidade.")
        extra_id = integer(item.get("id_extra"), "id_extra")
        quantidade = integer(item.get("quantidade", 1), "quantidade", 1, 50)
        extras_quantidades[extra_id] = extras_quantidades.get(extra_id, 0) + quantidade
    with transaction() as cur:
        # Cliente primeiro também serializa reservas do mesmo usuário.
        cur.execute(
            "SELECT * FROM cliente WHERE id_cliente=%s FOR UPDATE", (cliente_id,)
        )
        cliente = cur.fetchone()
        if not cliente or cliente["status_cliente"] not in ("ATIVO", "APROVADO"):
            raise ApiError("Cliente indisponível.", 409)
        if not cliente["cnh_numero"]:
            raise ApiError("Cadastre o número da CNH antes de solicitar a reserva.", 409)
        if not cliente["cnh_validade"] or cliente["cnh_validade"] < fim.date():
            raise ApiError(
                "A validade da CNH precisa cobrir todo o período até a devolução.",
                409,
            )
        categoria_cnh = (cliente["cnh_categoria"] or "").strip().upper()
        if not categoria_cnh:
            raise ApiError(
                "A categoria da sua CNH ainda não foi cadastrada. Solicite a atualização do cadastro.",
                409,
            )
        if "A" not in categoria_cnh:
            raise ApiError(
                "A categoria da CNH precisa ser compatível com a motocicleta (categoria A).",
                409,
            )
        anuncio = None
        if anuncio_id:
            cur.execute(
                "SELECT * FROM anuncio_moto WHERE id_anuncio=%s FOR UPDATE",
                (anuncio_id,),
            )
            anuncio = cur.fetchone()
            if (
                not anuncio
                or not anuncio["ativo"]
                or not anuncio["disponivel_para_aluguel"]
                or not anuncio["id_modelo"]
            ):
                raise ApiError("Anúncio sem modelo/unidades disponíveis.", 409)
        query = "SELECT * FROM motocicleta WHERE status_motocicleta IN ('DISPONIVEL','RESERVADA')"
        params = []
        if unidade:
            query += " AND id_motocicleta=%s"
            params.append(unidade)
        if anuncio:
            query += " AND id_modelo=%s"
            params.append(anuncio["id_modelo"])
        cur.execute(query + " ORDER BY id_motocicleta FOR UPDATE", tuple(params))
        candidates = cur.fetchall()
        moto = None
        for candidate in candidates:
            cur.execute(
                "SELECT 1 FROM manutencao WHERE id_motocicleta=%s AND status_manutencao IN ('AGENDADA','EM_ANDAMENTO') LIMIT 1",
                (candidate["id_motocicleta"],),
            )
            if not cur.fetchone() and not conflict(
                cur, candidate["id_motocicleta"], inicio, fim
            ):
                moto = candidate
                break
        if not moto:
            raise ApiError("Nenhuma unidade disponível para o período.", 409)
        if moto["id_modelo"]:
            cur.execute(
                "SELECT status FROM modelo_motocicleta WHERE id_modelo=%s",
                (moto["id_modelo"],),
            )
            if cur.fetchone()["status"] != "ATIVO":
                raise ApiError("Modelo inativo.", 409)
        diaria = money(
            anuncio["preco_dia"] if anuncio else moto["valor_diaria_padrao"],
            "diária",
            minimum=Decimal("0.01"),
        )
        dias = math.ceil((fim - inicio).total_seconds() / 86400)
        extras_calculados = []
        extras_total = Decimal("0")
        for extra_id, quantidade in sorted(extras_quantidades.items()):
            cur.execute(
                "SELECT * FROM equipamento_extra WHERE id_extra=%s FOR UPDATE",
                (extra_id,),
            )
            extra = cur.fetchone()
            if not extra or not extra["ativo"]:
                raise ApiError("Equipamento extra não encontrado ou inativo.", 409)
            cur.execute(
                "SELECT COALESCE(SUM(le.quantidade),0) AS reservado "
                "FROM locacao_extra le JOIN locacao l ON l.id_locacao=le.id_locacao "
                "WHERE le.id_extra=%s AND l.status_locacao IN (%s,%s,%s,%s) "
                "AND l.data_hora_inicio < %s AND l.data_hora_devolucao_prevista > %s",
                (extra_id, *ATIVOS, fim, inicio),
            )
            reservado = int(cur.fetchone()["reservado"] or 0)
            disponivel = int(extra["quantidade_total"]) - reservado
            if quantidade > disponivel:
                raise ApiError(
                    f"O extra '{extra['nome']}' tem apenas {disponivel} unidade(s) disponível(is) para o período.",
                    409,
                )
            valor_diaria_extra = money(
                extra["valor_diaria"], "valor_diaria_extra", minimum=Decimal("0")
            )
            valor_total_extra = money(
                valor_diaria_extra * quantidade * dias,
                "valor_total_extra",
            )
            extras_total += valor_total_extra
            extras_calculados.append(
                (extra_id, quantidade, valor_diaria_extra, valor_total_extra)
            )
        total = money(diaria * dias + extras_total, "valor_base_locacao")
        code = "LOC-" + secrets.token_hex(12).upper()
        cur.execute(
            """INSERT INTO locacao (codigo_contrato,id_cliente,id_motocicleta,
          id_funcionario_abertura,id_anuncio,data_hora_inicio,data_hora_devolucao_prevista,
          valor_diaria_contratada,quantidade_diarias,valor_base_locacao,valor_franquia_contratada,
          forma_garantia_caucao)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                code,
                cliente_id,
                moto["id_motocicleta"],
                identidade["id"]
                if identidade["tipo_usuario"] == "funcionario"
                else None,
                anuncio_id,
                inicio,
                fim,
                diaria,
                dias,
                total,
                moto["valor_franquia_padrao"],
                forma_garantia,
            ),
        )
        locacao_id = cur.lastrowid
        for extra_id, quantidade, valor_diaria_extra, valor_total_extra in extras_calculados:
            cur.execute(
                "INSERT INTO locacao_extra "
                "(id_locacao,id_extra,quantidade,valor_diaria,valor_total) "
                "VALUES (%s,%s,%s,%s,%s)",
                (
                    locacao_id,
                    extra_id,
                    quantidade,
                    valor_diaria_extra,
                    valor_total_extra,
                ),
            )
        sync_moto(cur, moto["id_motocicleta"])
        audit(cur, "RESERVAR", "locacao", locacao_id)
        cur.execute(f"SELECT {COLUNAS} FROM locacao WHERE id_locacao=%s", (locacao_id,))
        return cur.fetchone()


def listing(reservas=False):
    where = []
    params = []
    if g.identidade_jwt["tipo_usuario"] == "cliente":
        where.append("locacao.id_cliente=%s")
        params.append(g.identidade_jwt["id"])
    if reservas:
        where.append(
            "locacao.status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA','CANCELADA')"
        )
    filtro = " WHERE " + " AND ".join(where) if where else ""
    return fetch_all(
        f"SELECT {COLUNAS}, "
        "(SELECT nome_cliente FROM cliente WHERE cliente.id_cliente=locacao.id_cliente) AS nome_cliente, "
        "(SELECT CONCAT(marca,' ',modelo) FROM motocicleta WHERE motocicleta.id_motocicleta=locacao.id_motocicleta) AS motocicleta, "
        "EXISTS(SELECT 1 FROM contrato_documento d WHERE d.id_locacao=locacao.id_locacao) AS documento_emitido, "
        "EXISTS(SELECT 1 FROM contrato_assinatura a JOIN contrato_documento d2 ON d2.id_documento=a.id_documento WHERE d2.id_locacao=locacao.id_locacao AND a.status='ASSINADO') AS contrato_assinado, "
        "COALESCE((SELECT p.status FROM pagamento p WHERE p.id_locacao=locacao.id_locacao "
        "ORDER BY p.id_pagamento DESC LIMIT 1),'SEM_PAGAMENTO') AS status_pagamento, "
        "(SELECT p.confirmado_em FROM pagamento p WHERE p.id_locacao=locacao.id_locacao "
        "AND p.status='CONFIRMADO' ORDER BY p.id_pagamento DESC LIMIT 1) AS pagamento_confirmado_em FROM locacao"
        + filtro
        + " ORDER BY locacao.id_locacao DESC LIMIT 500",
        tuple(params),
    )


def transition(id_locacao, status, data=None):
    data = data or {}
    integer(id_locacao, "id_locacao")
    status = text(status, "status", 40)
    with transaction() as cur:
        contrato, moto = get_locked(cur, id_locacao)
        atual = contrato["status_locacao"]
        cliente = g.identidade_jwt["tipo_usuario"] == "cliente"
        if cliente and status != "CANCELADA":
            raise ApiError("Ação exclusiva da equipe.", 403)
        allowed = {
            "RESERVA_PENDENTE": {"RESERVA_CONFIRMADA", "CANCELADA"},
            "RESERVA_CONFIRMADA": {"EM_ANDAMENTO", "CANCELADA"},
            "DEVOLVIDA_EM_ANALISE": {"COM_PENDENCIA_FINANCEIRA", "FINALIZADA"},
            "COM_PENDENCIA_FINANCEIRA": {"FINALIZADA"},
        }
        if status not in allowed.get(atual, set()):
            raise ApiError("Transição de status não permitida.", 409)
        if status == "CANCELADA":
            cur.execute(
                "SELECT 1 FROM pagamento WHERE id_locacao=%s AND status='CONFIRMADO' LIMIT 1",
                (id_locacao,),
            )
            if cur.fetchone():
                raise ApiError(
                    "Contrato pago exige tratamento de estorno antes do cancelamento.",
                    409,
                )
            cur.execute(
                "UPDATE pagamento SET status='CANCELADO' WHERE id_locacao=%s AND status='PENDENTE'",
                (id_locacao,),
            )
        if status == "EM_ANDAMENTO":
            if current_app.config.get("CONTRATOS_EXIGIR_ASSINATURA", True):
                from services.contratos import ensure_signed

                ensure_signed(cur, contrato)
            if (
                utcnow() < contrato["data_hora_inicio"]
                or utcnow() >= contrato["data_hora_devolucao_prevista"]
            ):
                raise ApiError("Retirada fora do período contratado.", 409)
            # Reconcile the unit status before validating availability.  A
            # previous interrupted transition can leave the materialized
            # status as LOCADA even though this reservation is still the only
            # active record; sync_moto derives it from the authoritative
            # locacao/manutencao rows.
            sync_moto(cur, moto["id_motocicleta"])
            cur.execute(
                "SELECT status_motocicleta FROM motocicleta WHERE id_motocicleta=%s FOR UPDATE",
                (moto["id_motocicleta"],),
            )
            moto_status = cur.fetchone()["status_motocicleta"]
            if moto_status in ("INATIVA", "MANUTENCAO", "LOCADA"):
                raise ApiError("Motocicleta indisponível.", 409)
            cur.execute(
                "SELECT status_cliente FROM cliente WHERE id_cliente=%s",
                (contrato["id_cliente"],),
            )
            if cur.fetchone()["status_cliente"] not in ("ATIVO", "APROVADO"):
                raise ApiError("Cliente indisponível.", 409)
            cur.execute(
                "SELECT COALESCE(SUM(valor),0) AS total FROM pagamento WHERE id_locacao=%s AND status='CONFIRMADO'",
                (id_locacao,),
            )
            if cur.fetchone()["total"] < contrato["valor_base_locacao"]:
                raise ApiError("Pagamento confirmado insuficiente para retirada.", 409)
            km = money(
                data.get("quilometragem_inicial", moto["quilometragem_atual"]),
                "quilometragem_inicial",
                scale=1,
            )
            if km < moto["quilometragem_atual"]:
                raise ApiError("Quilometragem inicial inferior à registrada.", 409)
            cur.execute(
                "UPDATE locacao SET quilometragem_inicial=%s,id_funcionario_abertura=%s WHERE id_locacao=%s",
                (km, g.identidade_jwt["id"], id_locacao),
            )
        if status == "FINALIZADA":
            cur.execute(
                "SELECT COALESCE(SUM(valor),0) AS total FROM pagamento WHERE id_locacao=%s AND status='CONFIRMADO'",
                (id_locacao,),
            )
            if cur.fetchone()["total"] < contrato["valor_total_final"]:
                raise ApiError("Existe pendência financeira.", 409)
        cur.execute(
            "UPDATE locacao SET status_locacao=%s WHERE id_locacao=%s",
            (status, id_locacao),
        )
        sync_moto(cur, moto["id_motocicleta"])
        audit(cur, status, "locacao", id_locacao)
        cur.execute(f"SELECT {COLUNAS} FROM locacao WHERE id_locacao=%s", (id_locacao,))
        return cur.fetchone()


def devolver(data):
    locacao_id = integer(data.get("id_locacao"), "id_locacao")
    km = money(data.get("quilometragem_final"), "quilometragem_final", scale=1)
    avarias = money(data.get("valor_avarias", "0"), "valor_avarias")
    adicional = money(
        data.get("valor_adicional_atraso_km", data.get("valor_total_adicional", "0")),
        "valor_adicional_atraso_km",
    )
    identificadas = boolean(
        data.get("avarias_identificadas", False), "avarias_identificadas"
    )
    motivo = text(
        data.get("observacoes_devolucao", data.get("observacoes")),
        "observacoes_devolucao",
        4000,
        optional=True,
    )
    if (avarias or adicional) and not motivo:
        raise ApiError("Encargos exigem justificativa.")
    with transaction() as cur:
        contrato, moto = get_locked(cur, locacao_id)
        if contrato["status_locacao"] != "EM_ANDAMENTO":
            raise ApiError("Apenas contratos em andamento podem ser devolvidos.", 409)
        if (
            km < (contrato["quilometragem_inicial"] or moto["quilometragem_atual"])
            or km < moto["quilometragem_atual"]
        ):
            raise ApiError("Quilometragem final inferior à inicial.", 409)
        real = utcnow()
        if real < contrato["data_hora_inicio"]:
            raise ApiError("Devolução anterior à retirada.", 409)
        cur.execute(
            """UPDATE locacao SET data_hora_devolucao_real=%s,quilometragem_final=%s,
           valor_avarias=%s,valor_adicional_atraso_km=%s,avarias_identificadas=%s,
           observacoes_devolucao=%s,id_funcionario_devolucao=%s,status_locacao='DEVOLVIDA_EM_ANALISE'
           WHERE id_locacao=%s""",
            (
                real,
                km,
                avarias,
                adicional,
                bool(avarias or identificadas),
                motivo,
                g.identidade_jwt["id"],
                locacao_id,
            ),
        )
        cur.execute(
            "UPDATE motocicleta SET quilometragem_atual=%s WHERE id_motocicleta=%s",
            (km, moto["id_motocicleta"]),
        )
        # Análise física mantém a unidade bloqueada; liberação ocorre na conclusão.
        audit(cur, "DEVOLVER", "locacao", locacao_id)
        cur.execute(f"SELECT {COLUNAS} FROM locacao WHERE id_locacao=%s", (locacao_id,))
        return cur.fetchone()
