import hashlib
import html as html_lib
import hmac
import os
import re
import secrets
import smtplib
import threading
from datetime import date, datetime, timezone
from email.message import EmailMessage

from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from api import ApiError, body, day, documento, password, text
from api import email as validate_email
from database import (
    execute_query,
    fetch_one,
    transaction,
)
from rate_limit import rate_limit
from routes.jwt_auth import (
    ACCESS_TOKEN_SECONDS,
    JWTConfiguracaoError,
    _chave_jwt,
    criar_token_acesso,
    criar_token_upload_cadastro,
    jwt_obrigatorio,
)
from services.email_provider import (
    EmailProviderConfigurationError,
    EmailProviderError,
    get_resend_config,
    get_gmail_config,
    send_gmail_email,
    send_email,
)

aut_bp = Blueprint("aut", __name__, url_prefix="/auth")
_MENSAGEM_RECUPERACAO = "Se o e-mail estiver cadastrado, você receberá as instruções para recuperar sua senha."


class SMTPDeliveryError(RuntimeError):
    def __init__(self, phase, exception_type):
        self.phase = phase
        self.exception_type = exception_type
        super().__init__("SMTP delivery failed")


def _verificar_senha(senha, senha_armazenada):
    try:
        if check_password_hash(senha_armazenada, senha):
            return True, False
    except (TypeError, ValueError):
        pass

    senha_legada_valida = (
        os.getenv("ALLOW_LEGACY_PASSWORDS", "false").lower() == "true"
        and isinstance(senha_armazenada, str)
        and not senha_armazenada.startswith(("scrypt:", "pbkdf2:"))
        and hmac.compare_digest(senha_armazenada.encode("utf-8"), senha.encode("utf-8"))
    )
    return senha_legada_valida, senha_legada_valida


def _configuracao_recuperacao():
    mail_username = (
        os.getenv("MAIL_USERNAME")
        or os.getenv("USUARIO_DE_EMAIL")
        or os.getenv("USUARIO_DE-E-MAIL")
        or os.getenv("MAIL_DEFAULT_SENDER")
        or ""
    ).strip()
    mail_password = (
        os.getenv("MAIL_PASSWORD")
        or os.getenv("SENHA_DE_EMAIL")
        or os.getenv("SENHA_DE-E-MAIL")
        or ""
    ).strip()
    mail_server = (
        os.getenv("MAIL_SERVER")
        or os.getenv("SERVIDOR_DE_EMAIL")
        or os.getenv("SERVIDOR_DE-E-MAIL")
        or ""
    ).strip()
    mail_sender = (
        os.getenv("MAIL_DEFAULT_SENDER")
        or os.getenv("REMETENTE_DE_EMAIL")
        or os.getenv("REMETENTE_DE-E-MAIL")
        or ""
    ).strip() or mail_username
    # O Google exibe senhas de app em quatro blocos de quatro caracteres.
    # Aceita a colagem desses blocos com espaços, mas somente para Gmail: outros
    # provedores podem usar espaços como parte legítima da senha SMTP.
    if mail_server.casefold() == "smtp.gmail.com":
        mail_password = "".join(mail_password.split())
        # O endereço usado no cabeçalho From precisa ser a conta autenticada ou
        # um alias previamente autorizado no Gmail. Usar a própria conta torna o
        # envio determinístico para a configuração padrão.
        mail_sender = mail_username
    try:
        mail_port = int(os.getenv("MAIL_PORT", "587"))
    except ValueError:
        current_app.logger.error("MAIL_PORT deve ser um número inteiro")
        return None

    mail_use_tls = os.getenv("MAIL_USE_TLS", "true").lower() in ("1", "true", "yes")
    mail_use_ssl = os.getenv("MAIL_USE_SSL", "false").lower() in ("1", "true", "yes")
    ausentes = [
        nome
        for nome, valor in (
            ("MAIL_SERVER", mail_server),
            ("MAIL_USERNAME", mail_username),
            ("MAIL_PASSWORD", mail_password),
            ("MAIL_DEFAULT_SENDER", mail_sender),
        )
        if not valor
    ]
    if ausentes:
        current_app.logger.error(
            "Configuração SMTP incompleta; variáveis ausentes: %s",
            ", ".join(ausentes),
        )
        return None
    if mail_use_tls == mail_use_ssl:
        current_app.logger.error(
            "Configuração SMTP inválida: habilite TLS ou SSL, mas não ambos"
        )
        return None

    return {
        "mail_server": mail_server,
        "mail_port": mail_port,
        "mail_username": mail_username,
        "mail_password": mail_password,
        "mail_sender": mail_sender,
        "mail_use_tls": mail_use_tls,
        "mail_use_ssl": mail_use_ssl,
    }


def _hash_token_recuperacao(token):
    chave = (
        current_app.config.get("JWT_SECRET_KEY")
        or current_app.config.get("SECRET_KEY")
        or os.getenv("JWT_SECRET_KEY")
        or os.getenv("FLASK_SECRET_KEY")
    )
    if not isinstance(chave, str) or not chave:
        raise RuntimeError("Chave de aplicação não configurada")
    return hmac.new(
        chave.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _enviar_email_recuperacao(email, token, configuracao):
    send_email(
        configuracao,
        recipient=email,
        subject="Recuperação de senha",
        text=(
            "Use o código de 6 dígitos abaixo no aplicativo Loca Já para redefinir "
            "sua senha. Ele expira em 15 minutos e só pode ser utilizado uma vez.\n\n"
            f"{token}\n\n"
            "Se você não solicitou esta alteração, ignore esta mensagem."
        ),
    )


def _enviar_email_recuperacao_gmail(email, token, configuracao):
    html = _html_email_institucional(
        preheader="Seu código de recuperação de senha do LocaJá.",
        titulo="Recuperação de senha",
        saudacao="Olá!",
        corpo=(
            "Recebemos uma solicitação para redefinir a senha da sua conta. "
            "Use o código abaixo no aplicativo LocaJá."
        ),
        destaque="O código expira em 15 minutos e só pode ser utilizado uma vez.",
        codigo=token,
    )
    send_gmail_email(
        configuracao,
        recipient=email,
        subject="Recuperação de senha",
        text=(
            "Use o código de 6 dígitos abaixo no aplicativo Loca Já para redefinir "
            "sua senha. Ele expira em 15 minutos e só pode ser utilizado uma vez.\n\n"
            f"{token}\n\n"
            "Se você não solicitou esta alteração, ignore esta mensagem."
        ),
        html=html,
    )


def _enviar_email_recuperacao_smtp(email, token, configuracao):
    mensagem = EmailMessage()
    mensagem["Subject"] = "Recuperação de senha"
    mensagem["From"] = configuracao["mail_sender"]
    mensagem["To"] = email
    mensagem.set_content(
        "Use o código de 6 dígitos abaixo no aplicativo Loca Já para redefinir "
        "sua senha. Ele expira em 15 minutos e só pode ser utilizado uma vez.\n\n"
        f"{token}\n\n"
        "Se você não solicitou esta alteração, ignore esta mensagem."
    )
    phase = "connect"
    try:
        tipo_smtp = smtplib.SMTP_SSL if configuracao["mail_use_ssl"] else smtplib.SMTP
        with tipo_smtp(
            configuracao["mail_server"], configuracao["mail_port"], timeout=10
        ) as servidor:
            if configuracao["mail_use_tls"]:
                phase = "starttls"
                servidor.starttls()
            phase = "login"
            servidor.login(
                configuracao["mail_username"], configuracao["mail_password"]
            )
            phase = "send_message"
            servidor.send_message(mensagem)
    except (OSError, smtplib.SMTPException) as error:
        raise SMTPDeliveryError(phase, type(error).__name__) from None


def _enviar_email_cadastro(email, configuracao):
    mensagem = EmailMessage()
    mensagem["Subject"] = "Cadastro recebido - Loca Já"
    mensagem["From"] = configuracao["mail_sender"]
    mensagem["To"] = email
    mensagem.set_content(
        "Daqui a alguns instantes você receberá uma confirmação de criação "
        "de conta após a validação da nossa equipe."
    )

    tipo_smtp = smtplib.SMTP_SSL if configuracao["mail_use_ssl"] else smtplib.SMTP
    with tipo_smtp(
        configuracao["mail_server"], configuracao["mail_port"], timeout=10
    ) as servidor:
        if configuracao["mail_use_tls"]:
            servidor.starttls()
        servidor.login(configuracao["mail_username"], configuracao["mail_password"])
        servidor.send_message(mensagem)


def _html_email_institucional(
    *,
    preheader,
    titulo,
    saudacao,
    corpo,
    destaque,
    codigo=None,
    botao_texto=None,
    botao_url=None,
):
    def safe(value):
        return html_lib.escape(str(value))
    button = ""
    if botao_texto and botao_url:
        button = (
            '<p style="margin:28px 0 8px;text-align:center">'
            f'<a href="{safe(botao_url)}" '
            'style="display:inline-block;background:#0b6b4b;color:#ffffff;'
            'padding:13px 24px;border-radius:7px;text-decoration:none;font-weight:700">'
            f"{safe(botao_texto)}</a></p>"
        )
    code_block = ""
    if codigo:
        code_block = (
            '<div style="margin:24px 0;text-align:center;background:#f7f1df;'
            'border:1px dashed #d39a2c;border-radius:8px;padding:16px">'
            '<div style="font-size:12px;color:#66756d;text-transform:uppercase;'
            'letter-spacing:1px">Seu código</div>'
            f'<div style="font-size:32px;letter-spacing:8px;font-weight:700;'
            f'color:#0b6b4b;margin-top:7px">{safe(codigo)}</div></div>'
        )
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>{safe(titulo)}</title></head>
<body style="margin:0;background:#f2f6f4;font-family:Arial,Helvetica,sans-serif;color:#19342a">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{safe(preheader)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f2f6f4;padding:28px 12px">
<tr><td align="center"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;background:#ffffff;border-radius:14px;overflow:hidden;box-shadow:0 3px 16px rgba(16,58,43,.10)">
<tr><td style="background:#0b6b4b;padding:24px 32px;color:#ffffff;font-size:24px;font-weight:700">LocaJá</td></tr>
<tr><td style="padding:34px 34px 28px"><h1 style="margin:0 0 18px;color:#0b6b4b;font-size:27px">{safe(titulo)}</h1>
<p style="font-size:17px;line-height:1.6;margin:0 0 14px">{safe(saudacao)}</p>
<p style="font-size:16px;line-height:1.7;margin:0 0 18px">{safe(corpo)}</p>
{code_block}
<div style="background:#eaf5ef;border-left:4px solid #e2a93b;padding:14px 16px;font-size:15px;line-height:1.5">{safe(destaque)}</div>
{button}</td></tr>
<tr><td style="border-top:1px solid #e5ece8;padding:20px 34px;color:#61736b;font-size:12px;line-height:1.6">Este é um e-mail automático do LocaJá. Se você não reconhece esta solicitação, ignore esta mensagem.<br>© LocaJá Veículos</td></tr>
</table></td></tr></table></body></html>"""


def _enviar_email_cadastro_gmail(email, configuracao):
    html = _html_email_institucional(
        preheader="Recebemos seu cadastro e ele já está em análise.",
        titulo="Cadastro recebido",
        saudacao="Olá!",
        corpo=(
            "Recebemos seu cadastro no LocaJá. Nossa equipe fará a análise dos "
            "dados enviados e avisará você assim que houver uma decisão."
        ),
        destaque="Você receberá um novo e-mail quando sua conta for aprovada.",
    )
    send_gmail_email(
        configuracao,
        recipient=email,
        subject="Cadastro recebido - Loca Já",
        text=(
            "Olá!\n\n"
            "Recebemos seu cadastro no Loca Já e ele foi enviado para análise "
            "da nossa equipe. Você receberá um novo e-mail quando a conta for "
            "aprovada.\n\n"
            "Obrigado por escolher o Loca Já."
        ),
        html=html,
    )


def _agendar_email_cadastro(email):
    try:
        configuracao_gmail = get_gmail_config()
    except EmailProviderConfigurationError:
        configuracao_gmail = None
    configuracao_smtp = None if configuracao_gmail else _configuracao_recuperacao()
    if configuracao_gmail is None and configuracao_smtp is None:
        current_app.logger.warning(
            "Cadastro recebido sem provedor de e-mail configurado; e-mail não enviado"
        )
        return

    app = current_app._get_current_object()

    def enviar():
        with app.app_context():
            try:
                if configuracao_gmail:
                    _enviar_email_cadastro_gmail(email, configuracao_gmail)
                else:
                    _enviar_email_cadastro(email, configuracao_smtp)
            except Exception:
                app.logger.exception(
                    "Falha ao enviar confirmação de cadastro para %s", email
                )

    threading.Thread(target=enviar, daemon=True).start()


def _enviar_email_aprovacao(nome, email, configuracao):
    mensagem = EmailMessage()
    mensagem["Subject"] = "Cadastro aprovado - Loca Já"
    mensagem["From"] = configuracao["mail_sender"]
    mensagem["To"] = email
    mensagem.set_content(
        f"Olá, {nome}!\n\n"
        "Seu cadastro no Loca Já foi aprovado pela nossa equipe.\n"
        "Agora você já pode acessar sua conta usando o e-mail e a senha "
        "informados no cadastro.\n\n"
        "Obrigado por escolher o Loca Já."
    )

    tipo_smtp = smtplib.SMTP_SSL if configuracao["mail_use_ssl"] else smtplib.SMTP
    with tipo_smtp(
        configuracao["mail_server"], configuracao["mail_port"], timeout=10
    ) as servidor:
        if configuracao["mail_use_tls"]:
            servidor.starttls()
        servidor.login(configuracao["mail_username"], configuracao["mail_password"])
        servidor.send_message(mensagem)


def _enviar_email_aprovacao_gmail(nome, email, configuracao):
    html = _html_email_institucional(
        preheader="Sua conta LocaJá foi aprovada.",
        titulo="Bem-vindo ao LocaJá",
        saudacao=f"Olá, {nome}!",
        corpo=(
            "Seu cadastro foi aprovado pela nossa equipe. Agora você já pode "
            "acessar sua conta e começar a escolher sua próxima motocicleta."
        ),
        destaque="Use o mesmo e-mail e a senha informados no cadastro.",
        botao_texto="Acessar o LocaJá",
        botao_url=os.getenv("APP_PUBLIC_URL", "https://www.locajaveiculos.com.br"),
    )
    send_gmail_email(
        configuracao,
        recipient=email,
        subject="Bem-vindo ao Loca Já: cadastro aprovado",
        text=(
            f"Olá, {nome}!\n\n"
            "Seu cadastro no Loca Já foi aprovado pela nossa equipe.\n"
            "Agora você já pode acessar sua conta usando o e-mail e a senha "
            "informados no cadastro.\n\n"
            "Bem-vindo ao Loca Já e obrigado por escolher a nossa plataforma."
        ),
        html=html,
    )


def _agendar_email_aprovacao(nome, email):
    try:
        configuracao_gmail = get_gmail_config()
    except EmailProviderConfigurationError:
        configuracao_gmail = None
    configuracao_smtp = None if configuracao_gmail else _configuracao_recuperacao()
    if configuracao_gmail is None and configuracao_smtp is None:
        current_app.logger.warning(
            "Cadastro aprovado sem provedor de e-mail configurado; e-mail não enviado"
        )
        return

    app = current_app._get_current_object()

    def enviar():
        with app.app_context():
            try:
                if configuracao_gmail:
                    _enviar_email_aprovacao_gmail(nome, email, configuracao_gmail)
                else:
                    _enviar_email_aprovacao(nome, email, configuracao_smtp)
            except Exception:
                app.logger.exception(
                    "Falha ao enviar aprovação do cadastro para %s", email
                )

    threading.Thread(target=enviar, daemon=True).start()


def _hash_token_recuperacao_conta(email, token):
    return _hash_token_recuperacao(email + ":" + token)


def _dados_cadastro(data):
    address = data.get("endereco")
    h = data.get("registro_habilitacao")
    if not isinstance(address, dict) or not isinstance(h, dict):
        raise ApiError("Endereço e registro_habilitacao devem ser objetos JSON.")
    nome = text(data.get("nome"), "nome")
    cpf = documento(data.get("cpf"), "CPF")
    rg = text(data.get("rg"), "rg", 20)
    nascimento = day(data.get("data_nascimento"), "data_nascimento")
    hoje = date.today()
    idade = (
        hoje.year
        - nascimento.year
        - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))
    )
    if idade < 18 or idade > 120:
        raise ApiError("Idade inválida; mínimo 18 anos.")
    validade = day(h.get("data_validade"), "data_validade")
    if validade < hoje:
        raise ApiError("CNH vencida.")
    cnh = documento(h.get("numero_registro"), "CNH")
    categoria = text(h.get("categoria"), "categoria", 4).upper()
    if categoria not in ("A", "AB", "AC", "AD", "AE"):
        raise ApiError("Categoria de CNH incompatível.")
    uf = text(address.get("uf"), "uf", 2).upper()
    if len(uf) != 2 or not uf.isalpha():
        raise ApiError("UF inválida.")
    senha = password(data.get("senha"), minimum=8, strong=True)
    return (
        nome,
        cpf,
        rg,
        nascimento,
        text(data.get("telefone"), "telefone", 20),
        validate_email(data.get("email")),
        senha,
        text(data.get("nome_contato_emergencia"), "nome_contato_emergencia", 100, True),
        text(
            data.get("telefone_contato_emergencia"),
            "telefone_contato_emergencia",
            20,
            True,
        ),
        text(address.get("cep"), "cep", 9),
        text(address.get("logradouro"), "logradouro"),
        text(address.get("numero"), "numero", 10),
        text(address.get("complemento"), "complemento", 100, True),
        text(address.get("cidade"), "cidade", 100),
        uf,
        cnh,
        validade,
        categoria,
    )


@aut_bp.post("/cadastro")
@rate_limit(5, 60)
def cadastrar_cliente():
    data = body()
    try:
        _chave_jwt()
    except JWTConfiguracaoError:
        raise ApiError("Autenticação indisponível.", 503) from None
    values = _dados_cadastro(data)
    with transaction() as cur:
        cur.execute(
            "SELECT id_cliente,status_cliente,senha_hash,versao_token FROM cliente WHERE email=%s FOR UPDATE",
            (values[5],),
        )
        existing = cur.fetchone()
        if existing:
            if (
                existing["status_cliente"] == "PENDENTE"
                and _verificar_senha(values[6], existing["senha_hash"])[0]
            ):
                token = criar_token_upload_cadastro(
                    existing["id_cliente"], existing["versao_token"]
                )
                return jsonify(
                    id_cliente=existing["id_cliente"],
                    upload_token=token,
                    message="Retome o envio dos documentos.",
                ), 200
            raise ApiError("E-mail, CPF ou CNH já cadastrados.", 409)
        cur.execute("SELECT 1 FROM funcionario WHERE email=%s", (values[5],))
        if cur.fetchone():
            raise ApiError("E-mail já cadastrado.", 409)
        persisted = (*values[:6], generate_password_hash(values[6]), *values[7:])
        cur.execute(
            """INSERT INTO cliente (nome_cliente,cpf,rg,data_nascimento,telefone,email,senha_hash,
          nome_contato_emergencia,telefone_contato_emergencia,cep,logradouro,numero_endereco,
          complemento,cidade,uf,cnh_numero,cnh_validade,cnh_categoria,status_cliente)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDENTE')""",
            persisted,
        )
        cliente_id = cur.lastrowid
        # Falha de emissão ainda acontece dentro da transação.
        token = criar_token_upload_cadastro(cliente_id)
    return jsonify(
        id_cliente=cliente_id, upload_token=token, message="Cliente cadastrado"
    ), 201


@aut_bp.post("/cadastro/retomar")
@rate_limit(5, 300)
def retomar_cadastro():
    data = body()
    address = validate_email(data.get("email"))
    senha = password(data.get("senha"), minimum=1)
    row = fetch_one(
        "SELECT id_cliente,senha_hash,versao_token FROM cliente WHERE email=%s AND status_cliente='PENDENTE'",
        (address,),
    )
    if not row or not _verificar_senha(senha, row["senha_hash"])[0]:
        raise ApiError("Credenciais inválidas ou cadastro não pendente.", 401)
    return jsonify(
        id_cliente=row["id_cliente"],
        upload_token=criar_token_upload_cadastro(
            row["id_cliente"], row["versao_token"]
        ),
    )


@aut_bp.post("/login")
@rate_limit(10, 60)
def login():
    data = body()
    address = validate_email(data.get("email"))
    senha = password(data.get("senha"), minimum=1)
    for tipo, tabela, idcol, nome, statuscol in (
        ("cliente", "cliente", "id_cliente", "nome_cliente", "status_cliente"),
        (
            "funcionario",
            "funcionario",
            "id_funcionario",
            "nome_funcionario",
            "status_funcionario",
        ),
    ):
        extra = ",perfil,nivel_acesso_admin,cargo" if tipo == "funcionario" else ""
        row = fetch_one(
            f"SELECT {idcol} AS id,{nome} AS nome,email,senha_hash,{statuscol} AS status,versao_token{extra} FROM {tabela} WHERE email=%s",
            (address,),
        )
        if not row or row["status"] not in ("ATIVO", "APROVADO"):
            continue
        if tipo == "funcionario" and (row.get("cargo") or "").strip().casefold() == "vendedor":
            continue
        valid, legacy = _verificar_senha(senha, row["senha_hash"])
        if not valid:
            continue
        if legacy:
            execute_query(
                f"UPDATE {tabela} SET senha_hash=%s WHERE {idcol}=%s",
                (generate_password_hash(senha), row["id"]),
            )
        token = criar_token_acesso(row["id"], tipo, row["versao_token"])
        usuario = {k: row[k] for k in ("id", "nome", "email")}
        if tipo == "funcionario":
            usuario["perfil"] = row["perfil"]
            usuario["nivel_acesso_admin"] = row["nivel_acesso_admin"]
        return jsonify(
            message="Login realizado com sucesso",
            access_token=token,
            token_type="Bearer",
            expires_in=ACCESS_TOKEN_SECONDS,
            tipo_usuario=tipo,
            usuario=usuario,
        )
    raise ApiError("E-mail ou senha inválidos.", 401)


@aut_bp.get("/sessao")
@jwt_obrigatorio
def sessao_atual():
    identidade = g.identidade_jwt
    tabela = 'cliente' if identidade['tipo_usuario'] == 'cliente' else 'funcionario'
    id_coluna = 'id_cliente' if tabela == 'cliente' else 'id_funcionario'
    nome_coluna = 'nome_cliente' if tabela == 'cliente' else 'nome_funcionario'
    campos = f'{id_coluna} AS id,{nome_coluna} AS nome,email'
    if identidade['tipo_usuario'] == 'funcionario':
        campos += ',nivel_acesso_admin'
    row = fetch_one(f'SELECT {campos} FROM {tabela} WHERE {id_coluna}=%s', (identidade['id'],))
    if not row:
        raise ApiError('Sessão indisponível.', 401)
    if identidade['tipo_usuario'] == 'funcionario':
        row['perfil'] = identidade['perfil']
    return jsonify(usuario=row, tipo_usuario=identidade['tipo_usuario'])


@aut_bp.get("/me")
@jwt_obrigatorio
def perfil_autenticado():
    if g.identidade_jwt["tipo_usuario"] != "cliente":
        raise ApiError("Perfil de condutor disponível apenas para clientes.", 403)
    row = fetch_one(
        """SELECT id_cliente AS id,nome_cliente AS nome,cpf,cnh_numero AS cnh,
       cnh_categoria,cnh_validade,telefone,email,cidade,cep,logradouro,
       numero_endereco AS numero,complemento,uf
       FROM cliente WHERE id_cliente=%s AND status_cliente IN ('ATIVO','APROVADO')""",
        (g.identidade_jwt["id"],),
    )
    if not row:
        raise ApiError("Cliente não encontrado.", 404)
    result = {
        k: row[k]
        for k in (
            "id", "nome", "cpf", "cnh", "cnh_categoria", "cnh_validade",
            "telefone", "email", "cidade",
        )
    }
    result["endereco"] = {
        k: row[k] or ""
        for k in ("cep", "logradouro", "numero", "complemento", "cidade", "uf")
    }
    return jsonify(result)


@aut_bp.patch("/funcionario/perfil")
@jwt_obrigatorio
def atualizar_perfil_funcionario():
    if g.identidade_jwt["tipo_usuario"] != "funcionario":
        raise ApiError("Perfil disponível apenas para funcionários.", 403)
    data = body()
    nome = text(data.get("nome"), "nome", 150)
    with transaction() as cur:
        cur.execute(
            "UPDATE funcionario SET nome_funcionario=%s WHERE id_funcionario=%s",
            (nome, g.identidade_jwt["id"]),
        )
        if cur.rowcount != 1:
            raise ApiError("Funcionário não encontrado.", 404)
    return jsonify(message="Nome atualizado", nome=nome)


@aut_bp.get("/sessoes")
@jwt_obrigatorio
def sessoes_ativas():
    i = g.identidade_jwt
    return jsonify(
        sessoes=[
            {
                "id": i["jti"],
                "atual": True,
                "dispositivo": request.user_agent.string or "Dispositivo atual",
                "criada_em": datetime.fromtimestamp(i["iat"], timezone.utc).isoformat(),
                "expira_em": datetime.fromtimestamp(i["exp"], timezone.utc).isoformat(),
            }
        ]
    )


@aut_bp.post("/logout")
@jwt_obrigatorio
def logout():
    i = g.identidade_jwt
    execute_query(
        "INSERT IGNORE INTO sessao_revogada (jti,expira_em) VALUES (%s,%s)",
        (i["jti"], datetime.fromtimestamp(i["exp"], timezone.utc).replace(tzinfo=None)),
    )
    return jsonify(message="Sessão encerrada.")


@aut_bp.post("/senha")
@jwt_obrigatorio
def alterar_senha():
    data = body()
    atual = password(data.get("senha_atual"), "senha_atual", 1)
    i = g.identidade_jwt
    table = "cliente" if i["tipo_usuario"] == "cliente" else "funcionario"
    idcol = "id_cliente" if table == "cliente" else "id_funcionario"
    nova = password(
        data.get("nova_senha"),
        "nova_senha",
        minimum=8,
        strong=True,
    )
    with transaction() as cur:
        cur.execute(
            f"SELECT senha_hash,versao_token FROM {table} WHERE {idcol}=%s FOR UPDATE",
            (i["id"],),
        )
        row = cur.fetchone()
        if (
            not row
            or row["versao_token"] != i["versao"]
            or not _verificar_senha(atual, row["senha_hash"])[0]
        ):
            raise ApiError("Senha atual incorreta ou sessão revogada.", 401)
        cur.execute(
            f"UPDATE {table} SET senha_hash=%s,versao_token=versao_token+1 WHERE {idcol}=%s",
            (generate_password_hash(nova), i["id"]),
        )
    return jsonify(message="Senha alterada. Faça login novamente.")


def _token_recuperacao_valido(token):
    return isinstance(token, str) and re.fullmatch(r"[0-9]{6}", token) is not None


def _buscar_token_recuperacao(address, token):
    # Contador da conta também limita ataques distribuídos entre IPs/workers.
    with transaction() as cur:
        cur.execute(
            """SELECT t.id_token,t.id_cliente,t.id_funcionario,t.token_hash,t.tentativas
       FROM token_recuperacao t
       LEFT JOIN cliente c ON c.id_cliente=t.id_cliente
       LEFT JOIN funcionario f ON f.id_funcionario=t.id_funcionario
       WHERE t.utilizado_em IS NULL AND t.expira_em>CURRENT_TIMESTAMP
       AND ((c.email=%s AND c.status_cliente IN ('APROVADO','ATIVO'))
         OR (f.email=%s AND f.status_funcionario='ATIVO'))
       ORDER BY t.id_token DESC LIMIT 1 FOR UPDATE""",
            (address, address),
        )
        row = cur.fetchone()
        if not row or row["tentativas"] >= 5:
            return None
        if not hmac.compare_digest(
            row["token_hash"], _hash_token_recuperacao_conta(address, token)
        ):
            cur.execute(
                "UPDATE token_recuperacao SET tentativas=tentativas+1 WHERE id_token=%s",
                (row["id_token"],),
            )
            return None
        return row


@aut_bp.post("/recuperacao")
@rate_limit(3, 300)
def recuperar_senha():
    data = body()
    address = validate_email(data.get("email"))
    try:
        gmail_config = get_gmail_config()
    except EmailProviderConfigurationError:
        gmail_config = None
    try:
        resend_config = get_resend_config()
    except EmailProviderConfigurationError:
        resend_config = None
    smtp_config = _configuracao_recuperacao()
    # Keep compatibility with integrations that provide a generic configured
    # provider sentinel.  It is not an SMTP configuration and must not reach
    # the SMTP sender, which requires mail_sender/mail_server keys.
    if isinstance(smtp_config, dict) and smtp_config.get("configured"):
        resend_config = resend_config or smtp_config
        smtp_config = None
    if not gmail_config and not resend_config and not smtp_config:
        current_app.logger.error(
            "Configuração de envio ausente para recuperação de senha."
        )
        raise ApiError("Serviço de recuperação temporariamente indisponível.", 503)
    _chave_jwt()
    token = None
    with transaction() as cur:
        cur.execute(
            "SELECT id_cliente AS id,status_cliente AS status FROM cliente WHERE email=%s FOR UPDATE",
            (address,),
        )
        row = cur.fetchone()
        column = "id_cliente"
        if not row:
            cur.execute(
                "SELECT id_funcionario AS id,status_funcionario AS status FROM funcionario WHERE email=%s FOR UPDATE",
                (address,),
            )
            row = cur.fetchone()
            column = "id_funcionario"
        if row and row["status"] in ("ATIVO", "APROVADO"):
            cur.execute(
                f"SELECT COUNT(*) AS total FROM token_recuperacao WHERE {column}=%s AND criado_em >= DATE_SUB(CURRENT_TIMESTAMP,INTERVAL 1 HOUR)",
                (row["id"],),
            )
            if cur.fetchone()["total"] < 3:
                token = f"{secrets.randbelow(1_000_000):06d}"
                hashed = _hash_token_recuperacao_conta(address, token)
                cur.execute(
                    f"UPDATE token_recuperacao SET utilizado_em=CURRENT_TIMESTAMP WHERE {column}=%s AND utilizado_em IS NULL",
                    (row["id"],),
                )
                cur.execute(
                    "INSERT INTO token_recuperacao (id_cliente,id_funcionario,token_hash,expira_em) VALUES (%s,%s,%s,DATE_ADD(CURRENT_TIMESTAMP,INTERVAL 15 MINUTE))",
                    (
                        row["id"] if column == "id_cliente" else None,
                        row["id"] if column == "id_funcionario" else None,
                        hashed,
                    ),
                )
    if token:
        delivered = False
        if gmail_config:
            try:
                _enviar_email_recuperacao_gmail(address, token, gmail_config)
                delivered = True
                current_app.logger.info(
                    "E-mail de recuperação enviado pela Gmail API: request_id=%s",
                    getattr(g, "request_id", None),
                )
            except EmailProviderError as error:
                current_app.logger.error(
                    "Falha de entrega do e-mail de recuperação: provider=gmail_api "
                    "exception_type=%s phase=%s http_status=%s errno=%s request_id=%s",
                    error.exception_type,
                    error.phase,
                    error.http_status,
                    error.errno,
                    getattr(g, "request_id", None),
                )
            except Exception as error:
                current_app.logger.error(
                    "Falha de entrega do e-mail de recuperação: provider=gmail_api "
                    "exception_type=%s request_id=%s",
                    type(error).__name__,
                    getattr(g, "request_id", None),
                )
        if not delivered and resend_config:
            try:
                _enviar_email_recuperacao(address, token, resend_config)
                delivered = True
            except EmailProviderError as error:
                current_app.logger.error(
                    "Falha de entrega do e-mail de recuperação: provider=resend "
                    "exception_type=%s phase=%s http_status=%s errno=%s "
                    "provider_error=%s request_id=%s",
                    error.exception_type,
                    error.phase,
                    error.http_status,
                    error.errno,
                    error.provider_error,
                    getattr(g, "request_id", None),
                )
            except Exception as error:
                # Provider adapters must fail closed and invalidate the token;
                # a third-party/runtime exception must not become HTTP 500.
                current_app.logger.error(
                    "Falha de entrega do e-mail de recuperação: provider=resend "
                    "exception_type=%s request_id=%s",
                    type(error).__name__,
                    getattr(g, "request_id", None),
                )
        if not delivered and smtp_config:
            try:
                _enviar_email_recuperacao_smtp(address, token, smtp_config)
                delivered = True
                current_app.logger.info(
                    "E-mail de recuperação enviado pelo fallback SMTP: request_id=%s",
                    getattr(g, "request_id", None),
                )
            except SMTPDeliveryError as error:
                current_app.logger.error(
                    "Falha de entrega do e-mail de recuperação: provider=smtp "
                    "exception_type=%s phase=%s request_id=%s",
                    error.exception_type,
                    error.phase,
                    getattr(g, "request_id", None),
                )
        if not delivered:
            execute_query(
                "UPDATE token_recuperacao SET utilizado_em=CURRENT_TIMESTAMP WHERE token_hash=%s",
                (hashed,),
            )
    return jsonify(message=_MENSAGEM_RECUPERACAO)


def _recovery_input():
    data = body()
    address = validate_email(data.get("email"))
    token = data.get("token")
    if not _token_recuperacao_valido(token):
        raise ApiError("Token inválido ou expirado.")
    return data, address, token


@aut_bp.post("/recuperacao/validar")
@rate_limit(5, 900)
def validar_token_recuperacao():
    _, address, token = _recovery_input()
    if not _buscar_token_recuperacao(address, token):
        raise ApiError("Token inválido ou expirado.")
    return jsonify(message="Token validado com sucesso")


@aut_bp.put("/atualizaSenha")
@aut_bp.post("/recuperacao/confirmar")
@rate_limit(5, 900)
def atualizar_senha():
    data, address, token = _recovery_input()
    registro = _buscar_token_recuperacao(address, token)
    if not registro:
        raise ApiError("Token inválido ou expirado.")
    table = "cliente" if registro["id_cliente"] else "funcionario"
    nova = password(
        data.get("nova_senha", data.get("novaSenha")),
        "nova_senha",
        minimum=8,
        strong=True,
    )
    column = "id_cliente" if table == "cliente" else "id_funcionario"
    status = "status_cliente" if table == "cliente" else "status_funcionario"
    with transaction() as cur:
        # A ordem de lock é igual à emissão; consumo condicional impede replay.
        cur.execute(
            f"SELECT {column} FROM {table} WHERE {column}=%s FOR UPDATE",
            (registro[column],),
        )
        cur.execute(
            "UPDATE token_recuperacao SET utilizado_em=CURRENT_TIMESTAMP WHERE id_token=%s AND utilizado_em IS NULL AND expira_em>CURRENT_TIMESTAMP",
            (registro["id_token"],),
        )
        if cur.rowcount != 1:
            raise ApiError("Token inválido ou expirado.")
        cur.execute(
            f"UPDATE {table} SET senha_hash=%s,versao_token=versao_token+1 WHERE {column}=%s AND {status} IN ('ATIVO','APROVADO')",
            (generate_password_hash(nova), registro[column]),
        )
        if cur.rowcount != 1:
            raise ApiError("Token inválido ou expirado.")
    return jsonify(message="Senha atualizada com sucesso")


2
