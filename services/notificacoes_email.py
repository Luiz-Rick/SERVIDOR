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
    linhas = "".join(
        f'<div style="padding:9px 0;border-bottom:1px solid #e6eee9">{html.escape(linha)}</div>'
        for linha in destaque.splitlines() if linha.strip()
    )
    return f"""<!doctype html><html><body style="margin:0;background:#eaf1ed;font-family:Arial,sans-serif;color:#18352b">
<div style="max-width:640px;margin:26px auto;padding:0 12px"><div style="background:#fff;border-radius:22px;overflow:hidden;box-shadow:0 8px 28px #17352b1c">
<div style="background:#075b3d;padding:32px 34px 28px;color:#fff;position:relative"><div style="font-size:28px;font-weight:800;letter-spacing:-1px">Loca<span style="color:#f6c343">Já</span></div><div style="margin-top:22px;font-size:12px;letter-spacing:1.4px;text-transform:uppercase;color:#bcebd3">{html.escape(preheader)}</div><div style="position:absolute;right:30px;top:30px;width:54px;height:54px;border:2px solid #f6c343;border-radius:50%;text-align:center;line-height:54px;font-size:25px">✓</div></div>
<div style="padding:34px"><div style="display:inline-block;background:#fff4d6;color:#8a6100;border-radius:18px;padding:7px 12px;font-size:12px;font-weight:700">LOCAJÁ • NOTIFICAÇÃO</div><h1 style="font-size:28px;line-height:1.15;margin:18px 0 14px;color:#16382b">{html.escape(titulo)}</h1><p style="font-size:16px;margin:0 0 16px">{html.escape(saudacao)}</p><p style="font-size:15px;line-height:1.7;color:#53675e">{html.escape(mensagem)}</p>
<div style="margin:26px 0;padding:18px 20px;background:#f5faf7;border:1px solid #d8e9df;border-radius:14px;font-size:14px;color:#254c3c">{linhas}</div>
<a href="{_SITE}" style="display:block;text-align:center;background:#075b3d;color:white;text-decoration:none;padding:15px;border-radius:12px;font-weight:700">Abrir minha área no LocaJá</a></div>
<div style="padding:18px 34px;background:#f7faf8;color:#71827a;font-size:12px;line-height:1.55">{html.escape(rodape)}<br>Mensagem automática • LocaJá Veículos</div></div></div></body></html>"""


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


def assinatura_aprovada(nome, email, codigo, total):
    _agendar(
        email,
        f"LocaJá — contrato validado com sucesso ({codigo})",
        f"Olá, {nome}. O administrador validou o contrato {codigo} e a conferência facial foi aprovada. Total: {total}.",
        _pagina(
            "Contrato validado com sucesso",
            "A análise administrativa e facial foi concluída.",
            f"Parabéns, {nome}!",
            "Seu contrato foi conferido e validado pela equipe da LocaJá. O aceite facial foi aprovado com sucesso e sua locação está pronta para as próximas etapas.",
            f"Contrato: {codigo}\nValor total: {total}\nStatus: VALIDADO ✓\nConferência facial: APROVADA ✓",
            "Guarde este e-mail como confirmação da aprovação. O contrato oficial permanece disponível na sua área do cliente.",
        ),
    )
