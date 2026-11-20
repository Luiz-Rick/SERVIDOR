"""Outbox durável: envio com lease, TLS verificado e nova tentativa após falhas."""

import smtplib
import ssl
import uuid
from datetime import timedelta
from email.message import EmailMessage
from email.utils import parseaddr

from api import utcnow
from database import transaction
from routes.autenticacao import _configuracao_recuperacao
from services.cofre_contratos import canonical
from services.contratos import validated_artifacts


def deliver_one(job_id=None):
    config = _configuracao_recuperacao()
    if not config:
        return False
    token = uuid.uuid4().hex
    with transaction() as cur:
        cur.execute(
            "SELECT * FROM contrato_email WHERE ((status='PENDENTE' AND proxima_tentativa<=UTC_TIMESTAMP()) OR (status='ENVIANDO' AND lease_ate<UTC_TIMESTAMP())) AND (%s IS NULL OR id_email=%s) ORDER BY proxima_tentativa LIMIT 1 FOR UPDATE SKIP LOCKED",
            (job_id, job_id),
        )
        job = cur.fetchone()
        if not job:
            return False
        cur.execute(
            "UPDATE contrato_email SET status='ENVIANDO',lease_token=%s,lease_ate=DATE_ADD(UTC_TIMESTAMP(),INTERVAL 10 MINUTE),tentativas=tentativas+1 WHERE id_email=%s",
            (token, job["id_email"]),
        )
    try:
        with transaction() as cur:
            cur.execute(
                "SELECT a.*,d.documento_cifrado,d.sha256_documento FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento WHERE a.id_assinatura=%s AND a.status='ASSINADO'",
                (job["id_assinatura"],),
            )
            row = cur.fetchone()
        if not row:
            raise ValueError("Assinatura indisponível")
        pdf, receipt, saved = validated_artifacts(row)
        message = EmailMessage()
        message["From"], message["To"] = config["mail_sender"], saved["destinatario"]
        message["Subject"] = "LocaJá — confirmação da assinatura e cópia do contrato"
        sender_domain = parseaddr(config["mail_sender"])[1].rsplit("@", 1)[-1]
        message["Message-ID"] = f"<contrato-{job['id_email']}@{sender_domain}>"
        message.set_content(
            f"Olá, {saved['nome']}.\n\nSeu aceite foi registrado e a análise facial foi concluída. Seguem o contrato e o comprovante de integridade.\n\nSHA-256 do PDF: {row['sha256_pdf']}\nCódigo de validação: {receipt['dados']['codigo_validacao']}\n\nMétodo: conferência humana com documento, sem prova de vida automatizada. A foto do rosto permanece protegida e não está anexada.\n"
        )
        message.add_attachment(
            pdf, maintype="application", subtype="pdf", filename="contrato-assinado.pdf"
        )
        message.add_attachment(
            canonical(receipt),
            maintype="application",
            subtype="json",
            filename="comprovante-assinatura.json",
        )
        context = ssl.create_default_context()
        transport = smtplib.SMTP_SSL if config["mail_use_ssl"] else smtplib.SMTP
        options = {"timeout": 30}
        if config["mail_use_ssl"]:
            options["context"] = context
        with transport(config["mail_server"], config["mail_port"], **options) as server:
            if config["mail_use_tls"]:
                server.starttls(context=context)
            server.login(config["mail_username"], config["mail_password"])
            server.send_message(message)
        with transaction() as cur:
            cur.execute(
                "UPDATE contrato_email SET status='ENVIADO',enviado_em=UTC_TIMESTAMP(),lease_ate=NULL,lease_token=NULL WHERE id_email=%s AND lease_token=%s",
                (job["id_email"], token),
            )
    except Exception:
        # Não persistir mensagem da exceção: SMTP pode conter endereço/dados pessoais.
        with transaction() as cur:
            cur.execute(
                "UPDATE contrato_email SET status='PENDENTE',proxima_tentativa=%s,lease_ate=NULL,lease_token=NULL WHERE id_email=%s AND lease_token=%s",
                (
                    utcnow()
                    + timedelta(minutes=min(60, 2 ** min(job["tentativas"], 6))),
                    job["id_email"],
                    token,
                ),
            )
        return False
    return True
