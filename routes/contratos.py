import json
import os
from io import BytesIO

from flask import Blueprint, g, jsonify, request, send_file

from api import ApiError, body, text
from database import fetch_all, fetch_one, transaction
from rate_limit import rate_limit
from routes.admin import administrador_obrigatorio
from routes.jwt_auth import jwt_obrigatorio, jwt_permitido
from services import contratos
from services.documento_contrato import sha256
from services.cofre_contratos import public_keys, unseal, verify_manifest
from services.notificacoes_email import (
    contrato_disponivel,
    assinatura_aprovada,
    assinatura_recebida,
)

contratos_bp = Blueprint("contratos", __name__, url_prefix="/contratos")


@contratos_bp.before_request
def require_secure_transport():
    if (
        os.getenv("APP_ENV", "development").lower() == "production"
        and not request.is_secure
    ):
        raise ApiError("Use HTTPS para acessar contratos e evidências.", 400)


@contratos_bp.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def private_file(content, mime, name):
    response = send_file(
        BytesIO(content),
        mimetype=mime,
        download_name=name,
        as_attachment=True,
        max_age=0,
    )
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@contratos_bp.get("/configuracao")
@administrador_obrigatorio
def get_company():
    return jsonify(configuracao=contratos.company())


@contratos_bp.get("/chaves-publicas")
def get_public_keys():
    return jsonify(algoritmo="Ed25519", chaves=public_keys())


@contratos_bp.put("/configuracao")
@administrador_obrigatorio
def put_company():
    return jsonify(configuracao=contratos.save_company(body()))


@contratos_bp.put("/locacoes/<int:rental_id>/preparacao")
@jwt_permitido("funcionario")
def prepare(rental_id):
    contratos.prepare_rental(rental_id, body())
    return jsonify(status="PREPARADO")


@contratos_bp.post("/locacoes/<int:rental_id>/documento")
@jwt_obrigatorio
def issue(rental_id):
    ja_emitido = fetch_one(
        "SELECT id_documento FROM contrato_documento WHERE id_locacao=%s",
        (rental_id,),
    )
    document_id = contratos.issue(rental_id)
    # A emissão administrativa é o momento em que o cliente deve ser
    # avisado. Se o próprio cliente abrir uma minuta, não duplicamos o aviso.
    if ja_emitido is None and g.identidade_jwt.get("tipo_usuario") == "funcionario":
        dados = fetch_one(
            """SELECT c.nome_cliente,c.email,l.codigo_contrato,l.valor_total_final
                 FROM contrato_documento d JOIN locacao l ON l.id_locacao=d.id_locacao
                 JOIN cliente c ON c.id_cliente=l.id_cliente
                WHERE d.id_documento=%s""",
            (document_id,),
        )
        if dados:
            contrato_disponivel(
                dados["nome_cliente"], dados["email"], dados["codigo_contrato"],
                f"R$ {dados['valor_total_final']}",
            )
    return jsonify(documento=contratos.preview(document_id))


@contratos_bp.get("/documentos/<document_id>")
@jwt_obrigatorio
def preview(document_id):
    return jsonify(documento=contratos.preview(document_id))


@contratos_bp.post("/documentos/<document_id>/assinar")
@jwt_permitido("cliente")
@rate_limit(5, 900, por_conta=True)
def sign(document_id):
    assinatura = contratos.submit(document_id, body())
    dados = fetch_one(
        """SELECT c.nome_cliente,c.email,l.codigo_contrato,l.valor_total_final
             FROM contrato_documento d JOIN locacao l ON l.id_locacao=d.id_locacao
             JOIN cliente c ON c.id_cliente=l.id_cliente
            WHERE d.id_documento=%s""",
        (document_id,),
    )
    if dados:
        assinatura_recebida(
            dados["nome_cliente"], dados["email"], dados["codigo_contrato"],
            f"R$ {dados['valor_total_final']}",
        )
    return jsonify(assinatura=assinatura), 202


@contratos_bp.get("/documentos/<document_id>/pdf")
@jwt_obrigatorio
def pdf(document_id):
    return private_file(
        contratos.artifact(document_id, signed=request.args.get("assinado") == "true"),
        "application/pdf",
        "contrato-locaja.pdf",
    )


@contratos_bp.get("/documentos/<document_id>/manifesto")
@jwt_obrigatorio
def manifest(document_id):
    return private_file(
        contratos.artifact(document_id, signed=True, manifest=True),
        "application/json",
        "comprovante-assinatura.json",
    )


@contratos_bp.get("/analises")
@administrador_obrigatorio
def queue():
    return jsonify(
        analises=fetch_all(
            "SELECT a.id_assinatura,a.id_documento,d.id_locacao,l.id_cliente,c.nome_cliente,l.codigo_contrato,a.status,a.recebido_em FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento JOIN locacao l ON l.id_locacao=d.id_locacao JOIN cliente c ON c.id_cliente=l.id_cliente WHERE a.status='EM_ANALISE' ORDER BY a.recebido_em LIMIT 100"
        )
    )


@contratos_bp.get("/assinados")
@administrador_obrigatorio
def signed_contracts():
    return jsonify(
        contratos=fetch_all(
            "SELECT a.id_assinatura,a.id_documento,a.status,a.recebido_em,a.analisado_em,l.codigo_contrato,c.nome_cliente "
            "FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento "
            "JOIN locacao l ON l.id_locacao=d.id_locacao JOIN cliente c ON c.id_cliente=l.id_cliente "
            "WHERE a.status='ASSINADO' ORDER BY a.analisado_em DESC LIMIT 200"
        )
    )


@contratos_bp.post("/assinaturas/<signature_id>/foto")
@administrador_obrigatorio
@rate_limit(60, 300)
def face(signature_id):
    contratos.identifier(signature_id)
    reason = text(body().get("justificativa"), "justificativa", 500)
    with transaction() as cur:
        cur.execute(
            "SELECT id_documento,foto_cifrada FROM contrato_assinatura WHERE id_assinatura=%s",
            (signature_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ApiError("Evidência não encontrada.", 404)
        content = unseal(signature_id, "foto", row["foto_cifrada"])
        contratos.access(cur, row["id_documento"], "LER_FOTO", signature_id, reason)
    return private_file(content, "image/jpeg", "evidencia-facial.jpg")


@contratos_bp.put("/assinaturas/<signature_id>/analise")
@administrador_obrigatorio
def review(signature_id):
    resultado = contratos.review(signature_id, body())
    if resultado.get("status") == "ASSINADO":
        dados = fetch_one(
            """SELECT c.nome_cliente,c.email,l.codigo_contrato,l.valor_total_final
                 FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento
                 JOIN locacao l ON l.id_locacao=d.id_locacao JOIN cliente c ON c.id_cliente=l.id_cliente
                WHERE a.id_assinatura=%s""",
            (signature_id,),
        )
        if dados:
            assinatura_aprovada(
                dados["nome_cliente"], dados["email"], dados["codigo_contrato"],
                f"R$ {dados['valor_total_final']}",
            )
    return jsonify(assinatura=resultado)


@contratos_bp.post("/verificar")
@rate_limit(10, 300)
def verify():
    data = body()
    code = text(data.get("codigo"), "codigo", 100)
    pdf_hash = text(data.get("sha256_pdf"), "sha256_pdf", 64)
    row = fetch_one(
        "SELECT id_assinatura,manifesto_cifrado,sha256_pdf FROM contrato_assinatura WHERE codigo_validacao_hash=%s AND status='ASSINADO'",
        (sha256(code.encode()),),
    )
    valid = False
    if row and row["sha256_pdf"] == pdf_hash:
        receipt = json.loads(
            unseal(row["id_assinatura"], "manifesto", row["manifesto_cifrado"])
        )
        valid = verify_manifest(receipt) and receipt["dados"]["sha256_pdf"] == pdf_hash
    return jsonify(valido=valid)


@contratos_bp.get("/documentos/<document_id>/email")
@jwt_obrigatorio
def email_status(document_id):
    with transaction() as cur:
        contratos.locked_document(cur, document_id)
        cur.execute(
            "SELECT e.status,e.tentativas,e.enviado_em FROM contrato_email e JOIN contrato_assinatura a ON a.id_assinatura=e.id_assinatura WHERE a.id_documento=%s",
            (document_id,),
        )
        return jsonify(email=cur.fetchone())
