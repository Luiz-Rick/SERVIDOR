import hashlib
import hmac
import os
from datetime import timedelta
from decimal import Decimal

import mercadopago
from flask import Blueprint, g, jsonify, request

from api import ApiError, body, integer, money, utcnow
from database import transaction
from routes.jwt_auth import jwt_obrigatorio
from services.locacao import get_locked

pagamentos_mp_bp = Blueprint(
    "pagamentos_mp", __name__, url_prefix="/api/pagamentos"
)


def _com_parametro_id(url, pagamento_id):
    if not url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}id={pagamento_id}"


def _mp_sdk():
    token = os.getenv("MERCADOPAGO_ACCESS_TOKEN")
    if not token:
        raise ApiError("Credenciais do Mercado Pago nao configuradas.", 503)
    return mercadopago.SDK(token)


def _validar_configuracao_checkout():
    ausentes = [
        nome
        for nome in (
            "MERCADOPAGO_ACCESS_TOKEN",
            "MERCADOPAGO_WEBHOOK_SECRET",
            "MERCADOPAGO_SUCCESS_URL",
            "MERCADOPAGO_PENDING_URL",
            "MERCADOPAGO_FAILURE_URL",
            "MERCADOPAGO_NOTIFICATION_URL",
        )
        if not os.getenv(nome)
    ]
    if ausentes:
        raise ApiError(
            "Configuracao Mercado Pago ausente: " + ", ".join(ausentes),
            503,
        )


def _validar_assinatura_webhook():
    secret = os.getenv("MERCADOPAGO_WEBHOOK_SECRET")
    if not secret:
        raise ApiError("Webhook do Mercado Pago nao configurado.", 503)

    signature = request.headers.get("x-signature", "")
    request_id = request.headers.get("x-request-id", "")
    data_id = (
        request.args.get("data.id")
        or body().get("data", {}).get("id")
        or body().get("id")
    )
    if not signature or not request_id or not data_id:
        raise ApiError("Assinatura do webhook invalida.", 401)

    parts = {}
    for item in signature.split(","):
        key, separator, value = item.strip().partition("=")
        if separator:
            parts[key.strip()] = value.strip()

    ts = parts.get("ts")
    v1 = parts.get("v1")
    if not ts or not v1:
        raise ApiError("Assinatura do webhook invalida.", 401)

    manifest = f"id:{data_id};request-id:{request_id};ts:{ts};"
    expected = hmac.new(
        secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(v1, expected):
        raise ApiError("Assinatura do webhook invalida.", 401)
    return str(data_id)


def _status_interno(status_externo):
    status_externo = str(status_externo or "").lower()
    if status_externo == "approved":
        return "CONFIRMADO"
    if status_externo in ("rejected", "cancelled"):
        return "CANCELADO"
    if status_externo == "refunded":
        return "ESTORNADO"
    if status_externo in ("pending", "in_process", "authorized"):
        return "PENDENTE"
    return None


def _normalizar_status(pagamento):
    externo = pagamento.get("status_externo")
    interno = pagamento["status"]
    if externo:
        if externo == "approved":
            normalizado = "approved"
        elif externo in ("pending", "in_process", "authorized"):
            normalizado = externo
        elif externo in ("rejected", "cancelled"):
            normalizado = externo
        elif externo == "refunded":
            normalizado = "refunded"
        elif externo == "charged_back":
            normalizado = "charged_back"
        else:
            normalizado = "unknown"
    else:
        normalizado = "pending" if interno == "PENDENTE" else interno.lower()
    return normalizado


def _forma_pagamento_interna(provider):
    method = str(provider.get("payment_method_id") or "").lower()
    payment_type = str(provider.get("payment_type_id") or "").lower()
    if method == "pix":
        return "PIX"
    if payment_type in ("credit_card", "debit_card", "prepaid_card"):
        return "CARTAO_CREDITO"
    if payment_type in ("ticket", "atm"):
        return "BOLETO"
    return None


def _cancelar_checkout_incompleto(pagamento_id):
    with transaction() as cur:
        cur.execute(
            "UPDATE pagamento SET status='CANCELADO' "
            "WHERE id_pagamento=%s AND status='PENDENTE' AND preferencia_id IS NULL",
            (pagamento_id,),
        )


@pagamentos_mp_bp.post("/checkout")
@jwt_obrigatorio
def criar_preferencia():
    _validar_configuracao_checkout()
    data = body()
    id_locacao = integer(data.get("id_locacao"), "id_locacao")
    chave = request.headers.get("Idempotency-Key") or data.get(
        "chave_idempotencia"
    )
    if not isinstance(chave, str) or not 1 <= len(chave.strip()) <= 80:
        raise ApiError("Idempotency-Key obrigatorio.", 400)
    chave = chave.strip()

    preference_id = None

    with transaction() as cur:
        contrato, _ = get_locked(cur, id_locacao)
        # O pagamento só pode ser iniciado depois que o contrato foi emitido,
        # assinado pelo cliente e aprovado na conferência facial.
        from services.contratos import ensure_signed

        ensure_signed(cur, contrato)
        if contrato["status_locacao"] in ("CANCELADA", "FINALIZADA"):
            raise ApiError("Locacao nao aceita novos pagamentos.", 409)

        cur.execute(
            "SELECT * FROM pagamento WHERE id_locacao=%s AND chave_idempotencia=%s",
            (id_locacao, chave),
        )
        previa = cur.fetchone()
        if previa:
            if previa["status"] == "CONFIRMADO":
                raise ApiError("Locacao ja possui pagamento confirmado.", 409)
            if previa["status"] != "PENDENTE":
                raise ApiError("Tentativa de pagamento encerrada.", 409)
            pagamento_id = previa["id_pagamento"]
            saldo = Decimal(str(previa["valor"]))
            preference_id = previa.get("preferencia_id")
        else:
            cur.execute(
                """SELECT COALESCE(SUM(CASE WHEN status='CONFIRMADO'
                   THEN valor ELSE 0 END),0) AS total
                   FROM pagamento WHERE id_locacao=%s""",
                (id_locacao,),
            )
            total = cur.fetchone()["total"]
            saldo = Decimal(str(contrato["valor_total_final"])) - Decimal(str(total))
            if saldo <= 0:
                raise ApiError("Locacao ja quitada.", 409)

            # Uma tentativa anterior pode ter criado uma preferência, mas não
            # ter sido aprovada. Ela não pode bloquear uma nova tentativa nem
            # ser confirmada depois de substituída.
            cur.execute(
                """UPDATE pagamento SET status='CANCELADO',
                   status_externo=COALESCE(status_externo,'cancelled'),
                   data_atualizacao=CURRENT_TIMESTAMP
                   WHERE id_locacao=%s AND status='PENDENTE'""",
                (id_locacao,),
            )

            cur.execute(
                """INSERT INTO pagamento
                   (id_locacao,valor,forma_pagamento,chave_idempotencia,descricao,
                    ambiente,status,moeda)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    id_locacao,
                    saldo,
                    "CARTAO_CREDITO",
                    chave,
                    f"Pagamento da locacao #{id_locacao}",
                    os.getenv("MERCADOPAGO_ENVIRONMENT", "test"),
                    "PENDENTE",
                    "BRL",
                ),
            )
            pagamento_id = cur.lastrowid

    if preference_id:
        previous_response = _mp_sdk().preference().get(preference_id)
        previous_checkout = previous_response.get("response", {})
        if previous_response.get("status") == 200 and previous_checkout.get(
            "init_point"
        ):
            return jsonify(
                id_pagamento=pagamento_id,
                init_point=previous_checkout["init_point"],
                preference_id=preference_id,
                status="pending",
            ), 200

    preference = {
        "items": [
            {
                "title": f"Locacao #{id_locacao}",
                "quantity": 1,
                "unit_price": float(saldo),
                "currency_id": "BRL",
            }
        ],
        "external_reference": str(pagamento_id),
        "back_urls": {
            "success": _com_parametro_id(
                os.getenv("MERCADOPAGO_SUCCESS_URL"), pagamento_id
            ),
            "pending": _com_parametro_id(
                os.getenv("MERCADOPAGO_PENDING_URL"), pagamento_id
            ),
            "failure": _com_parametro_id(
                os.getenv("MERCADOPAGO_FAILURE_URL"), pagamento_id
            ),
        },
        "auto_return": "approved",
        "notification_url": os.getenv("MERCADOPAGO_NOTIFICATION_URL"),
    }

    try:
        response = _mp_sdk().preference().create(preference)
    except Exception as error:
        _cancelar_checkout_incompleto(pagamento_id)
        raise ApiError("Falha ao conectar ao Mercado Pago.", 502) from error
    if response.get("status") != 201:
        _cancelar_checkout_incompleto(pagamento_id)
        raise ApiError("Falha ao criar preferencia no Mercado Pago.", 502)

    preference_response = response["response"]
    with transaction() as cur:
        cur.execute(
            """UPDATE pagamento SET preferencia_id=%s,
               data_criacao=CURRENT_TIMESTAMP WHERE id_pagamento=%s""",
            (preference_response["id"], pagamento_id),
        )

    return jsonify(
        id_pagamento=pagamento_id,
        init_point=preference_response["init_point"],
        preference_id=preference_response["id"],
        status="pending",
    ), 201


@pagamentos_mp_bp.get("/<int:id>/status")
@jwt_obrigatorio
def consultar_status(id):
    with transaction() as cur:
        cur.execute(
            "SELECT p.*,l.id_cliente FROM pagamento p "
            "JOIN locacao l ON l.id_locacao=p.id_locacao "
            "WHERE p.id_pagamento=%s",
            (id,),
        )
        pagamento = cur.fetchone()
        if not pagamento:
            raise ApiError("Pagamento nao encontrado.", 404)
        if (
            g.identidade_jwt["tipo_usuario"] == "cliente"
            and pagamento["id_cliente"] != g.identidade_jwt["id"]
        ):
            raise ApiError("Pagamento nao encontrado.", 404)

    return jsonify(
        id_pagamento=pagamento["id_pagamento"],
        status=_normalizar_status(pagamento),
        preference_id=pagamento.get("preferencia_id"),
    ), 200


@pagamentos_mp_bp.post("/locacoes/<int:id_locacao>/reembolso")
@jwt_obrigatorio
def solicitar_reembolso(id_locacao):
    """Solicita estorno de uma locação paga ainda dentro do prazo."""
    with transaction() as cur:
        cur.execute(
            """SELECT p.*,l.id_cliente,l.status_locacao,
                      l.data_hora_devolucao_prevista
               FROM pagamento p JOIN locacao l ON l.id_locacao=p.id_locacao
              WHERE p.id_locacao=%s AND p.status='CONFIRMADO'
              ORDER BY p.id_pagamento DESC LIMIT 1 FOR UPDATE""",
            (id_locacao,),
        )
        pagamento = cur.fetchone()
        if not pagamento:
            raise ApiError("Não há pagamento confirmado para reembolsar.", 404)
        if (
            g.identidade_jwt["tipo_usuario"] == "cliente"
            and pagamento["id_cliente"] != g.identidade_jwt["id"]
        ):
            raise ApiError("Pagamento não encontrado.", 404)
        if pagamento["status_locacao"] != "RESERVA_CONFIRMADA":
            raise ApiError(
                "O reembolso só está disponível antes da retirada da motocicleta.",
                409,
            )
        confirmado_em = pagamento.get("confirmado_em")
        if confirmado_em is None:
            raise ApiError("A confirmação do pagamento ainda não foi registrada.", 409)
        if utcnow() >= confirmado_em + timedelta(days=7):
            raise ApiError("O prazo de 7 dias para solicitar reembolso terminou.", 409)
        transacao = pagamento.get("codigo_transacao")
        if not transacao:
            raise ApiError("O pagamento não possui transação externa.", 409)

    try:
        # A versão do SDK utilizada pelo servidor não expõe ``payment().refund``.
        # O endpoint oficial de pagamentos recebe o estorno como atualização do
        # status da transação para ``refunded``.
        resposta = _mp_sdk().payment().update(transacao, {"status": "refunded"})
    except Exception as error:
        raise ApiError("Não foi possível solicitar o reembolso ao Mercado Pago.", 502) from error
    if resposta.get("status") not in (200, 201):
        raise ApiError("O Mercado Pago não aprovou o reembolso.", 502)

    with transaction() as cur:
        cur.execute(
            """UPDATE pagamento SET status='ESTORNADO',status_externo='refunded',
               data_atualizacao=CURRENT_TIMESTAMP WHERE id_pagamento=%s
               AND status='CONFIRMADO'""",
            (pagamento["id_pagamento"],),
        )
        if cur.rowcount != 1:
            raise ApiError("O pagamento já foi atualizado.", 409)
        if pagamento["status_locacao"] == "RESERVA_CONFIRMADA":
            cur.execute(
                "UPDATE locacao SET status_locacao='CANCELADA' WHERE id_locacao=%s",
                (id_locacao,),
            )
    return jsonify(message="Reembolso solicitado", status="ESTORNADO"), 200


@pagamentos_mp_bp.post("/webhook")
def webhook_mercado_pago():
    data_id = _validar_assinatura_webhook()
    response = _mp_sdk().payment().get(data_id)
    if response.get("status") != 200:
        raise ApiError("Pagamento nao encontrado no Mercado Pago.", 502)

    provider = response["response"]
    external_reference = provider.get("external_reference")
    pagamento_id = integer(
        int(external_reference) if str(external_reference).isdigit() else 0,
        "id_pagamento",
    )
    status_externo = provider.get("status")
    novo_status = _status_interno(status_externo)
    if novo_status is None:
        return jsonify(message="Status aguardando classificacao"), 200

    transaction_amount = money(
        provider.get("transaction_amount"), "transaction_amount", minimum=money("0.01")
    )
    if provider.get("currency_id") != "BRL":
        raise ApiError("Moeda nao suportada.", 400)
    forma_pagamento = _forma_pagamento_interna(provider)

    with transaction() as cur:
        cur.execute(
            "SELECT p.*,l.id_cliente FROM pagamento p "
            "JOIN locacao l ON l.id_locacao=p.id_locacao "
            "WHERE p.id_pagamento=%s FOR UPDATE",
            (pagamento_id,),
        )
        pagamento = cur.fetchone()
        if not pagamento:
            raise ApiError("Pagamento nao encontrado.", 404)
        if Decimal(str(pagamento["valor"])) != transaction_amount:
            raise ApiError("Valor do pagamento divergente.", 409)
        if (
            pagamento["status"] == "CONFIRMADO"
            and pagamento.get("status_externo") == status_externo
        ):
            return jsonify(message="Evento ja processado"), 200
        if pagamento["status"] == "ESTORNADO" and novo_status != "ESTORNADO":
            raise ApiError("Pagamento estornado nao pode ser regressado.", 409)
        if pagamento["status"] == "CANCELADO" and novo_status != "CANCELADO":
            raise ApiError("Pagamento cancelado nao pode ser confirmado.", 409)

        cur.execute(
            """UPDATE pagamento SET status=%s,status_externo=%s,
               valor_aprovado=%s,moeda=%s,codigo_transacao=%s,
               forma_pagamento=COALESCE(%s,forma_pagamento),
               data_atualizacao=CURRENT_TIMESTAMP,
               confirmado_em=CASE WHEN %s='CONFIRMADO'
                   THEN COALESCE(confirmado_em,CURRENT_TIMESTAMP)
                   ELSE confirmado_em END
               WHERE id_pagamento=%s""",
            (
                novo_status,
                status_externo,
                transaction_amount,
                "BRL",
                str(provider.get("id")),
                forma_pagamento,
                novo_status,
                pagamento_id,
            ),
        )
        if novo_status == "CONFIRMADO":
            # Pagamento aprovado confirma a reserva automaticamente. A retirada
            # continua dependendo das demais validações operacionais.
            cur.execute(
                "UPDATE locacao SET status_locacao='RESERVA_CONFIRMADA' "
                "WHERE id_locacao=%s AND status_locacao='RESERVA_PENDENTE'",
                (pagamento["id_locacao"],),
            )
    return jsonify(message=f"Pagamento {novo_status.lower()}"), 200
