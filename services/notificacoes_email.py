"""Notificações transacionais HTML da LocaJá.

As notificações são disparadas em segundo plano para que uma indisponibilidade
temporária do provedor de e-mail nunca desfaça uma reserva ou assinatura.
"""

import html
import threading

from flask import current_app

from services.email_provider import (
    EmailProviderConfigurationError,
    get_gmail_config,
    send_gmail_email,
)


_SITE = "https://www.locajaveiculos.com.br"


def _pagina(titulo, preheader, saudacao, mensagem, destaque, rodape):
    return f"""<!doctype html><html><body style=\"margin:0;background:#f2f6f3;font-family:Arial,sans-serif;color:#17352a\">
<div style=\"max-width:620px;margin:28px auto;background:#fff;border-radius:18px;overflow:hidden;border:1px solid #d9e6de\">
<div style=\"background:#006b45;padding:25px 30px;color:white\"><div style=\"font-size:24px;font-weight:700\">Loca<span style=\"color:#f5bd19\">Já</span></div><div style=\"font-size:12px;opacity:.86;margin-top:5px\">{html.escape(preheader)}</div></div>
<div style=\"padding:32px 30px\"><h1 style=\"font-size:24px;margin:0 0 18px;color:#17352a\">{html.escape(titulo)}</h1><p style=\"font-size:16px\">{html.escape(saudacao)}</p><p style=\"font-size:15px;line-height:1.6\">{html.escape(mensagem)}</p>
<div style=\"margin:24px 0;padding:18px;border-left:4px solid #f5bd19;background:#f7faf8;font-size:15px;line-height:1.6\">{html.escape(destaque)}</div>
<a href=\"{_SITE}\" style=\"display:inline-block;background:#006b45;color:white;text-decoration:none;padding:13px 22px;border-radius:22px;font-weight:700\">Acessar o LocaJá</a></div>
<div style=\"padding:18px 30px;background:#f7faf8;color:#60756b;font-size:12px\">{html.escape(rodape)}<br>Este é um e-mail automático da LocaJá.</div></div></body></html>"""


def _agendar(recipient, subject, text, html_body):
    if not recipient:
        return
    try:
        config = get_gmail_config()
    except EmailProviderConfigurationError:
        config = None
    if not config:
        current_app.logger.warning("Notificação %s sem Gmail configurado", subject)
        return
    app = current_app._get_current_object()

    def enviar():
        with app.app_context():
            try:
                send_gmail_email(config, recipient, subject, text, html=html_body)
            except Exception:
                app.logger.exception("Falha ao enviar notificação %s", subject)

    threading.Thread(target=enviar, daemon=True).start()


def reserva_criada(nome, email, codigo, total, extras=""):
    _agendar(
        email,
        f"LocaJá — pedido de reserva recebido ({codigo})",
        f"Olá, {nome}. Recebemos seu pedido de reserva {codigo}. Total estimado: {total}. Aguarde as próximas instruções no LocaJá.",
        _pagina(
            "Pedido de reserva recebido",
            "Sua solicitação foi registrada com segurança.",
            f"Olá, {nome}!",
            "Recebemos seu pedido de reserva da motocicleta. Nossa equipe já pode iniciar a conferência dos dados.",
            f"Reserva: {codigo}\nTotal estimado: {total}\nExtras selecionados: {extras or 'Nenhum'}",
            "Você receberá uma nova mensagem quando o contrato estiver disponível.",
        ),
    )


def contrato_disponivel(nome, email, codigo, total):
    _agendar(
        email,
        f"LocaJá — seu contrato está disponível ({codigo})",
        f"Olá, {nome}. O contrato {codigo} foi disponibilizado para leitura e assinatura. Total: {total}.",
        _pagina(
            "Seu contrato está disponível",
            "Leia as condições antes de assinar.",
            f"Olá, {nome}!",
            "A equipe da LocaJá disponibilizou o contrato da sua reserva. Acesse sua conta para conferir todos os detalhes e assinar.",
            f"Contrato: {codigo}\nValor total contratado: {total}",
            "A assinatura só deve ser feita após a conferência de todas as informações.",
        ),
    )


def assinatura_recebida(nome, email, codigo, total):
    _agendar(
        email,
        f"LocaJá — assinatura recebida ({codigo})",
        f"Olá, {nome}. Sua assinatura do contrato {codigo} foi recebida e está em análise. Total: {total}.",
        _pagina(
            "Assinatura recebida",
            "Sua solicitação está em análise pela equipe LocaJá.",
            f"Olá, {nome}!",
            "Recebemos sua assinatura e os dados de conferência. A equipe analisará as informações e enviará uma nova atualização quando concluir.",
            f"Contrato: {codigo}\nValor total: {total}\nStatus: assinatura recebida — aguardando análise",
            "Este e-mail é uma confirmação visual da solicitação; ele não substitui o contrato oficial nem o comprovante de aprovação.",
        ),
    )
