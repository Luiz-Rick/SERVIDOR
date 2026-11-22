import hashlib
import hmac
import os

from flask import Blueprint, current_app, g, jsonify, request

from api import ApiError, audit, body, integer, money, text
from database import fetch_all, transaction
from routes.jwt_auth import jwt_obrigatorio
from services.locacao import get_locked

pagamentos_bp = Blueprint("pagamentos", __name__, url_prefix="/pagamentos")


@pagamentos_bp.get("")
@jwt_obrigatorio
def listar_pagamentos():
    filtro = (
        " WHERE l.id_cliente=%s"
        if g.identidade_jwt["tipo_usuario"] == "cliente"
        else ""
    )
    params = (g.identidade_jwt["id"],) if filtro else ()
    return jsonify(
        pagamentos=fetch_all(
            "SELECT p.* FROM pagamento p JOIN locacao l ON l.id_locacao=p.id_locacao"
            + filtro
            + " ORDER BY p.id_pagamento DESC LIMIT 500",
            params,
        )
    )


@pagamentos_bp.post("")
@jwt_obrigatorio
def criar_pagamento():
    data = body()
    id = integer(data.get("id_locacao"), "id_locacao")
    valor = money(data.get("valor"), minimum=money("0.01"))
    forma = data.get("forma_pagamento")
    if forma not in ("PIX", "CARTAO_CREDITO", "DINHEIRO", "BOLETO"):
        raise ApiError("Forma de pagamento inválida.")
    chave = text(
        request.headers.get("Idempotency-Key", data.get("chave_idempotencia")),
        "Idempotency-Key",
        80,
    )
    with transaction() as cur:
        contrato, _ = get_locked(cur, id)
        # Bloqueio também no endpoint legado de registro manual: não basta
        # esconder o botão no frontend, a regra deve ser aplicada no servidor.
        from services.contratos import ensure_signed

        ensure_signed(cur, contrato)
        cur.execute(
            "SELECT * FROM pagamento WHERE id_locacao=%s AND chave_idempotencia=%s",
            (id, chave),
        )
        previous = cur.fetchone()
        if previous:
            if previous["valor"] != valor or previous["forma_pagamento"] != forma:
                raise ApiError(
                    "Chave de idempotência reutilizada com dados diferentes.", 409
                )
            return jsonify(
                id_pagamento=previous["id_pagamento"], pagamento=previous
            ), 200
        if contrato["status_locacao"] in ("CANCELADA", "FINALIZADA"):
            raise ApiError("Contrato não aceita novos pagamentos.", 409)
        cur.execute(
            "SELECT COALESCE(SUM(valor),0) AS total FROM pagamento WHERE id_locacao=%s AND status IN ('PENDENTE','CONFIRMADO')",
            (id,),
        )
        if cur.fetchone()["total"] + valor > contrato["valor_total_final"]:
            raise ApiError("Valor excede o saldo do contrato.", 409)
        cur.execute(
            "INSERT INTO pagamento (id_locacao,valor,forma_pagamento,chave_idempotencia,descricao) VALUES (%s,%s,%s,%s,%s)",
            (
                id,
                valor,
                forma,
                chave,
                text(data.get("descricao"), "descricao", 255, True),
            ),
        )
        payment = cur.lastrowid
        audit(cur, "REGISTRAR_PAGAMENTO_PENDENTE", "pagamento", payment)
    return jsonify(
        id_pagamento=payment,
        status="PENDENTE",
        message="Registro pendente; depende de confirmação externa verificável.",
    ), 201


@pagamentos_bp.post("/webhook")
def webhook():
    # Adaptador para integração externa: só habilitado com segredo de assinatura.
    secret = current_app.config.get("PAYMENTS_WEBHOOK_SECRET") or os.getenv(
        "PAYMENTS_WEBHOOK_SECRET"
    )
    if not secret or len(secret) < 32:
        raise ApiError("Integração de pagamento não configurada.", 503)
    signature = request.headers.get("X-Payment-Signature", "")
    expected = hmac.new(secret.encode(), request.get_data(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise ApiError("Assinatura inválida.", 401)
    data = body()
    id = integer(data.get("id_pagamento"), "id_pagamento")
    transacao = text(data.get("codigo_transacao"), "codigo_transacao", 150)
    valor = money(data.get("valor"), minimum=money("0.01"))
    if data.get("moeda") != "BRL" or data.get("status") != "CONFIRMADO":
        raise ApiError("Evento não suportado.")
    with transaction() as cur:
        cur.execute("SELECT id_locacao FROM pagamento WHERE id_pagamento=%s", (id,))
        ref = cur.fetchone()
        if not ref:
            raise ApiError("Pagamento não encontrado.", 404)
        # Mesmo lock do contrato usado na criação/cancelamento.
        contrato, _ = get_locked(cur, ref["id_locacao"], system=True)
        cur.execute("SELECT * FROM pagamento WHERE id_pagamento=%s FOR UPDATE", (id,))
        payment = cur.fetchone()
        if (
            payment["status"] == "CONFIRMADO"
            and payment["codigo_transacao"] == transacao
            and payment["valor"] == valor
        ):
            return jsonify(message="Evento já processado")
        if (
            payment["status"] != "PENDENTE"
            or payment["valor"] != valor
            or contrato["status_locacao"] in ("CANCELADA", "FINALIZADA")
        ):
            raise ApiError("Evento incompatível com o pagamento.", 409)
        cur.execute(
            "UPDATE pagamento SET status='CONFIRMADO',codigo_transacao=%s,confirmado_em=CURRENT_TIMESTAMP WHERE id_pagamento=%s",
            (transacao, id),
        )
    return jsonify(message="Pagamento confirmado por evento assinado")


@pagamentos_bp.put("/<int:id>/cancelar")
@jwt_obrigatorio
def cancelar_pagamento(id):
    with transaction() as cur:
        cur.execute("SELECT id_locacao FROM pagamento WHERE id_pagamento=%s", (id,))
        row = cur.fetchone()
        if not row:
            raise ApiError("Pagamento não encontrado.", 404)
        get_locked(cur, row["id_locacao"])
        cur.execute(
            "UPDATE pagamento SET status='CANCELADO' WHERE id_pagamento=%s AND status='PENDENTE'",
            (id,),
        )
        if cur.rowcount != 1:
            raise ApiError("Apenas pagamentos pendentes podem ser cancelados.", 409)
    return jsonify(message="Pagamento pendente cancelado")
