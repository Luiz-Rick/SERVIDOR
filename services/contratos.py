"""Contrato imutável, aceite autenticado e conclusão após conferência facial."""

import base64
import hmac
import json
import math
import secrets
import unicodedata
import uuid
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

from flask import g, request
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash

from api import ApiError, instant, owner, password, text, utcnow
from database import transaction
from services.documento_contrato import (
    SOURCE_SHA256,
    VERSION,
    append_signature_receipt,
    logo_data_uri,
    make_pdf,
    render,
    sha256,
    text_blocks,
)
from services.cofre_contratos import (
    canonical,
    seal,
    signed_manifest,
    signing_key,
    unseal,
    verify_manifest,
)
from services.locacao import get_locked

COMPANY_FIELDS = (
    "razao_social",
    "cnpj",
    "endereco",
    "representante",
    "cpf_representante",
    "atendimento",
    "emergencia",
    "canal_privacidade",
    "contato_privacidade",
    "foro",
    "aviso_privacidade",
    "prazo_retencao",
)
CONDITION_FIELDS = (
    "vistoria",
    "protecao",
    "cancelamento",
    "limite_territorial",
    "quilometragem",
    "combustivel",
)
CONDITION_LABELS = {
    "vistoria": "VISTORIA E ENTREGA",
    "protecao": "PROTEÇÃO E EXCLUSÕES",
    "cancelamento": "CANCELAMENTO",
    "limite_territorial": "LIMITE TERRITORIAL E CONDUTOR AUTORIZADO",
    "quilometragem": "FRANQUIA DE QUILOMETRAGEM",
    "combustivel": "COMBUSTÍVEL",
}
CONSENT = "Li e aceito o contrato identificado pelo hash apresentado e autorizo o registro da selfie e da localização para autenticação e comprovação do aceite, conforme o aviso de privacidade apresentado."


def fallback(value):
    # Values read from MySQL can be ``Decimal`` or numeric types.  The
    # contract snapshot is sealed as JSON, so normalize every displayed
    # fallback value to text before serializing it.  Leaving a DECIMAL (for
    # example the vehicle's current mileage) in the snapshot makes
    # ``json.dumps`` raise ``TypeError`` and aborts contract issuance.
    return "—" if value is None or value == "" else str(value)


def date_br(value):
    return value.strftime("%d/%m/%Y") if value else "—"


def time_br(value):
    return value.strftime("%H:%M") if value else "—"


def datetime_br(value):
    return value.strftime("%d/%m/%Y %H:%M") if value else "—"


def currency(value):
    if value is None:
        return "—"
    return f"R$ {value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def amount_words(value):
    """Render a Brazilian-real amount in Portuguese for the contract."""
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (ArithmeticError, TypeError, ValueError):
        return "—"
    units = ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove")
    teens = ("dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove")
    tens = ("", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa")
    hundreds = ("", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos")

    def under_thousand(number):
        if number < 10:
            return units[number]
        if number < 20:
            return teens[number - 10]
        if number < 100:
            return tens[number // 10] + (f" e {units[number % 10]}" if number % 10 else "")
        if number == 100:
            return "cem"
        return hundreds[number // 100] + (f" e {under_thousand(number % 100)}" if number % 100 else "")

    def integer_words(number):
        if number < 1000:
            return under_thousand(number)
        groups = []
        thousands, remainder = divmod(number, 1000)
        if thousands:
            groups.append("mil" if thousands == 1 else f"{under_thousand(thousands)} mil")
        if remainder:
            groups.append(under_thousand(remainder))
        return " e ".join(groups)

    integer = int(amount)
    cents = int((amount - integer) * 100)
    result = f"{integer_words(integer)} real" if integer == 1 else f"{integer_words(integer)} reais"
    if cents:
        result += f" e {under_thousand(cents)} centavo" + ("" if cents == 1 else "s")
    return result.capitalize()


def identifier(value):
    if (
        not isinstance(value, str)
        or len(value) != 32
        or any(c not in "0123456789abcdef" for c in value)
    ):
        raise ApiError("Identificador de contrato inválido.")
    return value


def rental_binding(rental):
    return {
        name: str(rental[name])
        for name in (
            "id_locacao",
            "id_cliente",
            "id_motocicleta",
            "codigo_contrato",
            "data_hora_inicio",
            "data_hora_devolucao_prevista",
            "valor_diaria_contratada",
            "quantidade_diarias",
            "valor_base_locacao",
            "valor_franquia_contratada",
            "valor_caucao",
            "forma_garantia_caucao",
        )
    }


def validate_binding(saved, rental):
    if saved.get("vinculo") != rental_binding(rental):
        raise ApiError(
            "Os dados da locação diferem do contrato emitido. Exige revisão antes da assinatura/retirada.",
            409,
        )


def ensure_signed(cursor, rental):
    cursor.execute(
        "SELECT a.*,d.documento_cifrado,d.sha256_documento FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento WHERE d.id_locacao=%s AND a.status='ASSINADO' LIMIT 1",
        (rental["id_locacao"],),
    )
    row = cursor.fetchone()
    if not row:
        raise ApiError(
            "Contrato deve estar assinado e com análise facial concluída antes da retirada.",
            409,
        )
    _, _, saved = validated_artifacts(row)
    validate_binding(saved, rental)


def validated_artifacts(row):
    saved = unpack(row)
    receipt = json.loads(
        unseal(row["id_assinatura"], "manifesto", row["manifesto_cifrado"])
    )
    pdf = unseal(row["id_assinatura"], "pdf", row["pdf_cifrado"])
    proof = receipt["dados"]
    if (
        not verify_manifest(receipt)
        or sha256(pdf) != proof["sha256_pdf"]
        or proof["id_assinatura"] != row["id_assinatura"]
        or proof["id_documento"] != row["id_documento"]
        or proof["sha256_documento"] != row["sha256_documento"]
        or str(proof["id_cliente"]) != saved["vinculo"]["id_cliente"]
    ):
        raise ApiError("Integridade ou vínculo da assinatura inválido.", 409)
    return pdf, receipt, saved


def strings(data, fields):
    if not isinstance(data, dict):
        raise ApiError("Dados contratuais devem ser um objeto.")
    result = {name: text(data.get(name), name, 10000) for name in fields}
    if any("____" in value for value in result.values()):
        raise ApiError("Preencha os campos contratuais antes de emitir.")
    return result


def access(cursor, document_id, action, signature_id=None, reason=None):
    identity = g.identidade_jwt
    cursor.execute(
        "INSERT INTO contrato_acesso (id_documento,id_assinatura,tipo_usuario,id_usuario,acao,justificativa) VALUES (%s,%s,%s,%s,%s,%s)",
        (
            document_id,
            signature_id,
            identity["tipo_usuario"],
            identity["id"],
            action,
            reason,
        ),
    )


def save_company(data):
    company = strings(data, COMPANY_FIELDS)
    with transaction() as cur:
        cur.execute(
            "INSERT INTO contrato_configuracao (id_configuracao,dados_cifrados,id_funcionario) VALUES (1,%s,%s) ON DUPLICATE KEY UPDATE dados_cifrados=VALUES(dados_cifrados),id_funcionario=VALUES(id_funcionario)",
            (
                seal("empresa", "configuracao", canonical(company)),
                g.identidade_jwt["id"],
            ),
        )
    return company


def company():
    with transaction() as cur:
        cur.execute(
            "SELECT dados_cifrados FROM contrato_configuracao WHERE id_configuracao=1"
        )
        row = cur.fetchone()
        return (
            json.loads(unseal("empresa", "configuracao", row["dados_cifrados"]))
            if row
            else None
        )


def prepare_rental(rental_id, data):
    conditions = strings(data, CONDITION_FIELDS)
    if data.get("elegibilidade_conferida") is not True:
        raise ApiError(
            "A equipe deve conferir a elegibilidade prevista na cláusula 2 antes da emissão."
        )
    with transaction() as cur:
        get_locked(cur, rental_id)
        cur.execute(
            "SELECT 1 FROM contrato_documento WHERE id_locacao=%s", (rental_id,)
        )
        if cur.fetchone():
            raise ApiError("Documento já emitido; seus dados são imutáveis.", 409)
        value = {
            "condicoes": conditions,
            "elegibilidade_conferida_por": g.identidade_jwt["id"],
            "conferido_em": utcnow().isoformat() + "Z",
        }
        cur.execute(
            "INSERT INTO contrato_preparacao (id_locacao,dados_cifrados,id_funcionario) VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE dados_cifrados=VALUES(dados_cifrados),id_funcionario=VALUES(id_funcionario)",
            (
                rental_id,
                seal(str(rental_id), "preparacao", canonical(value)),
                g.identidade_jwt["id"],
            ),
        )


def unpack(row):
    value = json.loads(
        unseal(row["id_documento"], "documento", row["documento_cifrado"])
    )
    if sha256(base64.b64decode(value["pdf"])) != row["sha256_documento"]:
        raise ApiError("Integridade do documento inválida.", 409)
    return value


def issue(rental_id):
    with transaction() as cur:
        rental, bike = get_locked(cur, rental_id)
        cur.execute(
            "SELECT * FROM contrato_documento WHERE id_locacao=%s FOR UPDATE",
            (rental_id,),
        )
        existing = cur.fetchone()
        if existing:
            return existing["id_documento"]
        if rental["status_locacao"] not in ("RESERVA_PENDENTE", "RESERVA_CONFIRMADA"):
            raise ApiError("Emissão permitida apenas antes da retirada.", 409)
        cur.execute(
            "SELECT * FROM cliente WHERE id_cliente=%s", (rental["id_cliente"],)
        )
        customer = cur.fetchone()
        if customer["status_cliente"] not in ("ATIVO", "APROVADO"):
            raise ApiError("Cadastro não aprovado.", 409)
        # A idade é usada antes da montagem do snapshot. Sem esta validação,
        # um cadastro antigo sem data de nascimento causava AttributeError
        # (`None.year`) e a emissão terminava em HTTP 500, sem explicar o
        # problema ao administrador.
        birth = customer.get("data_nascimento")
        if birth is None:
            raise ApiError(
                "O cadastro do cliente está sem data de nascimento. "
                "Atualize o cadastro antes de emitir o contrato.",
                409,
            )
        today = utcnow().date()
        if (
            today.year
            - birth.year
            - ((today.month, today.day) < (birth.month, birth.day))
        ) < 21:
            raise ApiError("A minuta exige idade mínima de 21 anos.", 409)
        cur.execute(
            "SELECT dados_cifrados FROM contrato_configuracao WHERE id_configuracao=1"
        )
        config = cur.fetchone()
        cur.execute(
            "SELECT dados_cifrados FROM contrato_preparacao WHERE id_locacao=%s",
            (rental_id,),
        )
        preparation = cur.fetchone()
        if not config or not preparation:
            raise ApiError(
            "Conclua o cadastro institucional da locadora e as condições da vistoria antes de emitir o contrato.",
                409,
            )
        issuer = strings(
            json.loads(unseal("empresa", "configuracao", config["dados_cifrados"])),
            COMPANY_FIELDS,
        )
        details = json.loads(
            unseal(str(rental_id), "preparacao", preparation["dados_cifrados"])
        )
        for name in (
            "nome_cliente",
            "cpf",
            "rg",
            "cnh_numero",
            "cnh_categoria",
            "telefone",
            "email",
            "cep",
            "logradouro",
            "numero_endereco",
            "cidade",
            "uf",
        ):
            if not customer.get(name):
                raise ApiError(
                f"O campo institucional '{name}' precisa ser preenchido antes da emissão do contrato.", 409
                )
        if (
            not bike["renavam"]
            or not customer["cnh_validade"]
            or customer["cnh_validade"] < rental["data_hora_devolucao_prevista"].date()
        ):
            raise ApiError(
                "Confira o Renavam da moto e a validade da CNH no banco.", 409
            )
        address_parts = [
            f"{customer['logradouro']}, {customer['numero_endereco']}",
            customer.get("complemento"),
            f"{customer['cidade']}/{customer['uf']}",
            f"CEP {customer['cep']}",
        ]
        address = ", ".join(str(item) for item in address_parts if item)

        cur.execute(
            """SELECT
                MAX(CASE WHEN tipo_manutencao='REVISAO' AND status_manutencao='CONCLUIDA'
                    THEN COALESCE(data_conclusao_manutencao,data_inicio_manutencao) END) AS ultima_revisao,
                MIN(CASE WHEN tipo_manutencao='REVISAO' AND status_manutencao='AGENDADA'
                    THEN data_inicio_manutencao END) AS proxima_revisao
               FROM manutencao WHERE id_motocicleta=%s""",
            (bike["id_motocicleta"],),
        )
        revisions = cur.fetchone() or {}
        cur.execute(
            """SELECT le.quantidade,e.nome,le.valor_diaria,le.valor_total
               FROM locacao_extra le
               JOIN equipamento_extra e ON e.id_extra=le.id_extra
               WHERE le.id_locacao=%s ORDER BY e.nome""",
            (rental_id,),
        )
        extra_rows = cur.fetchall()
        accessories = ", ".join(
            f"{row['quantidade']}x {row['nome']}" for row in extra_rows
        ) or None
        extras_contrato = [
            {
                "nome": row["nome"],
                "quantidade": row["quantidade"],
                "valor_diaria": currency(row["valor_diaria"]),
                "valor_total": currency(row["valor_total"]),
            }
            for row in extra_rows
        ]
        cur.execute(
            """SELECT forma_pagamento FROM pagamento WHERE id_locacao=%s
               ORDER BY (status='CONFIRMADO') DESC, criado_em DESC, id_pagamento DESC
               LIMIT 1""",
            (rental_id,),
        )
        payment = cur.fetchone() or {}
        model_year = None
        if bike.get("id_modelo"):
            cur.execute(
                "SELECT ano_modelo FROM modelo_motocicleta WHERE id_modelo=%s",
                (bike["id_modelo"],),
            )
            model = cur.fetchone()
            model_year = model.get("ano_modelo") if model else None

        document_id = uuid.uuid4().hex
        issued_at = utcnow()
        quadro = [
            ("Número do contrato", rental["codigo_contrato"]),
            (
                "Locadora",
                f"{issuer['razao_social']} — CNPJ {issuer['cnpj']} — {issuer['endereco']}",
            ),
            (
                "Representante da locadora",
                f"{issuer['representante']} — CPF {issuer['cpf_representante']}",
            ),
            ("Locatário", customer["nome_cliente"]),
            ("CPF / RG", f"{customer['cpf']} / {customer['rg']}"),
            (
                "CNH",
                f"{customer['cnh_numero']} — {customer['cnh_categoria']} — validade {customer['cnh_validade']}",
            ),
            ("Endereço", address),
            ("Telefone / e-mail", f"{customer['telefone']} / {customer['email']}"),
            (
                "Veículo",
                f"{bike['marca']} {bike['modelo']} — placa {bike['placa']} — Renavam {bike['renavam']}",
            ),
            (
                "Período (UTC)",
                f"{rental['data_hora_inicio']} até {rental['data_hora_devolucao_prevista']}",
            ),
            (
                "Preço",
                f"R$ {rental['valor_diaria_contratada']} por diária — {rental['quantidade_diarias']} diária(s) — total R$ {rental['valor_base_locacao']}",
            ),
            (
                "Franquia e caução",
                f"Franquia R$ {rental['valor_franquia_contratada']}; caução R$ {rental['valor_caucao']} via {rental['forma_garantia_caucao']} — estado {rental['status_caucao']}",
            ),
            ("Quilometragem registrada da unidade", str(bike["quilometragem_atual"])),
            (
                "Atendimento / emergência",
                f"{issuer['atendimento']} / {issuer['emergencia']}",
            ),
        ]
        conditions = {
            CONDITION_LABELS.get(key, key): value
            for key, value in details["condicoes"].items()
        }
        conditions.update({
            "Aviso de privacidade": issuer["aviso_privacidade"],
            "Retenção das evidências": issuer["prazo_retencao"],
        })
        logo_url = logo_data_uri()
        structured_issuer = {
            **issuer,
            "nome_fantasia": "LocaJá",
            "telefone_sac": issuer.get("atendimento") or "—",
            "logo_url": logo_url,
        }
        structured_customer = {
            "nome": fallback(customer.get("nome_cliente")),
            "cpf": fallback(customer.get("cpf")),
            "rg": fallback(customer.get("rg")),
            "cnh_numero": fallback(customer.get("cnh_numero")),
            "cnh_categoria": fallback(customer.get("cnh_categoria")),
            "cnh_data_emissao": "—",
            "cnh_validade": date_br(customer.get("cnh_validade")),
            "data_nascimento": date_br(customer.get("data_nascimento")),
            "estado_civil": "—",
            "profissao": "—",
            "email": fallback(customer.get("email")),
            "telefone": fallback(customer.get("telefone")),
            "celular": fallback(customer.get("telefone")),
            "endereco_logradouro": fallback(address),
            "endereco_bairro": "—",
            "endereco_cidade": fallback(customer.get("cidade")),
            "endereco_estado": fallback(customer.get("uf")),
            "endereco_cep": fallback(customer.get("cep")),
            "condutor_adicional_nome": None,
            "condutor_adicional_cpf": "—",
            "condutor_adicional_cnh": "—",
        }
        structured_vehicle = {
            "marca": fallback(bike.get("marca")),
            "modelo": fallback(bike.get("modelo")),
            "ano_modelo": fallback(model_year or bike.get("ano_fabricacao")),
            "cor": fallback(bike.get("cor")),
            "placa": fallback(bike.get("placa")),
            "chassi": fallback(bike.get("chassi")),
            "renavam": fallback(bike.get("renavam")),
            "km_retirada": fallback(
                rental.get("quilometragem_inicial")
                if rental.get("quilometragem_inicial") is not None
                else bike.get("quilometragem_atual")
            ),
            "nivel_combustivel_retirada": "—",
            "data_ultima_revisao": date_br(revisions.get("ultima_revisao")),
            "data_proxima_revisao": date_br(revisions.get("proxima_revisao")),
            "acessorios_entregues": fallback(accessories),
        }
        structured_rental = {
            "data_retirada": date_br(rental.get("data_hora_inicio")),
            "hora_retirada": time_br(rental.get("data_hora_inicio")),
            "data_devolucao_prevista": date_br(rental.get("data_hora_devolucao_prevista")),
            "hora_devolucao_prevista": time_br(rental.get("data_hora_devolucao_prevista")),
            "local_retirada": fallback(issuer.get("endereco") or "João Pessoa/PB"),
            "local_devolucao": fallback(issuer.get("endereco") or "João Pessoa/PB"),
            "quantidade_diarias": fallback(rental.get("quantidade_diarias")),
            "valor_diaria": currency(rental.get("valor_diaria_contratada")),
            "modalidade_protecao": fallback(details["condicoes"].get("protecao")),
            "franquia_km": fallback(details["condicoes"].get("quilometragem")),
            "valor_caucao": currency(rental.get("valor_caucao")),
            "valor_total": currency(rental.get("valor_total_final")),
            "valor_total_extenso": amount_words(rental.get("valor_total_final")),
            "extras": extras_contrato,
            "forma_pagamento": fallback(
                payment.get("forma_pagamento") or rental.get("forma_garantia_caucao")
            ),
        }
        snapshot = {
            "emitente": structured_issuer,
            "contrato": {
                "codigo_contrato": rental["codigo_contrato"],
                "data_emissao": datetime_br(issued_at),
            },
            "documento_id": document_id,
            "versao": VERSION,
            "locatario_nome": customer["nome_cliente"],
            "locatario": structured_customer,
            "veiculo": structured_vehicle,
            "locacao": structured_rental,
            "quadro": quadro,
            "condicoes": conditions,
        }
        html = render(snapshot)
        pdf = make_pdf(html)
        value = {
            "snapshot": snapshot,
            "html": html,
            "pdf": base64.b64encode(pdf).decode(),
            "destinatario": customer["email"],
            "nome": customer["nome_cliente"],
            "fonte_sha256": SOURCE_SHA256,
            "vinculo": rental_binding(rental),
        }
        cur.execute(
            "INSERT INTO contrato_documento (id_documento,id_locacao,versao_template,documento_cifrado,sha256_documento) VALUES (%s,%s,%s,%s,%s)",
            (
                document_id,
                rental_id,
                VERSION,
                seal(document_id, "documento", canonical(value)),
                sha256(pdf),
            ),
        )
        access(cur, document_id, "EMITIR")
        return document_id


def locked_document(cur, document_id):
    identifier(document_id)
    cur.execute(
        "SELECT d.*,l.id_cliente,l.id_motocicleta,l.status_locacao FROM contrato_documento d JOIN locacao l ON l.id_locacao=d.id_locacao WHERE d.id_documento=%s FOR UPDATE",
        (document_id,),
    )
    return owner(cur.fetchone())


def latest(cur, document_id):
    cur.execute(
        "SELECT id_assinatura,status,motivo_analise,recebido_em,analisado_em,sha256_pdf FROM contrato_assinatura WHERE id_documento=%s ORDER BY (status IN ('EM_ANALISE','ASSINADO')) DESC,recebido_em DESC,id_assinatura DESC LIMIT 1",
        (document_id,),
    )
    return cur.fetchone()


def preview(document_id):
    with transaction() as cur:
        doc = locked_document(cur, document_id)
        saved = unpack(doc)
        result = {
            "id_documento": document_id,
            "id_locacao": doc["id_locacao"],
            "sha256_documento": doc["sha256_documento"],
            "nome_assinante": saved["nome"],
            # The client preview must receive the immutable HTML snapshot so
            # it can render the same institutional layout used by the PDF.
            "html": saved["html"],
            "texto": "\n\n".join(value for _, value in text_blocks(saved["html"])),
            "aceite": CONSENT,
            "assinatura": latest(cur, document_id),
        }
        access(cur, document_id, "LER")
        return result


def photo(data):
    try:
        if not isinstance(data, str) or len(data) > 7_000_000:
            raise ValueError()
        raw = base64.b64decode(data, validate=True)
        if len(raw) > 5_000_000:
            raise ValueError()
        with Image.open(BytesIO(raw)) as image:
            if (
                image.format not in ("JPEG", "PNG", "WEBP")
                or image.width * image.height > 16_000_000
                or min(image.size) < 160
            ):
                raise ValueError()
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1600, 1600))
            output = BytesIO()
            image.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (
        ValueError,
        TypeError,
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
    ):
        raise ApiError(
            "Envie uma foto JPEG/PNG/WebP válida do rosto, com até 5 MB."
        ) from None


def location(value):
    if not isinstance(value, dict):
        raise ApiError("Localização necessária para registrar o aceite.")
    result = {}
    for key, low, high in (
        ("latitude", -90, 90),
        ("longitude", -180, 180),
        ("precisao_metros", 0, 10000),
    ):
        item = value.get(key)
        if (
            type(item) not in (float, int)
            or not math.isfinite(item)
            or not low <= item <= high
        ):
            raise ApiError("Localização inválida.")
        result[key] = item
    captured = instant(value.get("capturada_em"), "capturada_em")
    if (
        not utcnow() - timedelta(minutes=5)
        <= captured
        <= utcnow() + timedelta(seconds=30)
    ):
        raise ApiError("Capture novamente a localização antes de assinar.")
    return {
        **result,
        "capturada_em": captured.isoformat() + "Z",
        "origem": "declarada_pelo_dispositivo",
    }


def handwritten_signature(data):
    try:
        if not isinstance(data, str) or len(data) > 1_400_000:
            raise ValueError()
        raw = base64.b64decode(data, validate=True)
        if len(raw) > 1_000_000:
            raise ValueError()
        with Image.open(BytesIO(raw)) as img:
            if img.format != 'PNG' or img.width * img.height > 4_000_000:
                raise ValueError()
            img.load()
            rgba = img.convert('RGBA')
            if rgba.getchannel('A').getbbox() is None:
                raise ValueError()
        return raw
    except (ValueError, TypeError, OSError, Image.DecompressionBombError):
        raise ApiError('Assine ou adote seu nome antes de enviar o contrato.') from None


def normalized_signature_name(value):
    return "".join(
        character
        for character in unicodedata.normalize("NFKD", value.casefold())
        if character.isalpha() and not unicodedata.combining(character)
    )


def submit(document_id, data):
    if g.identidade_jwt["tipo_usuario"] != "cliente":
        raise ApiError("Somente o próprio cliente pode assinar.", 403)
    if data.get("aceito") is not True:
        raise ApiError("O aceite expresso do contrato é obrigatório.")
    signature_type = data.get("tipo_assinatura", "DESENHADA")
    if signature_type not in ("DESENHADA", "DIGITADA"):
        raise ApiError("Tipo de assinatura inválido.")
    typed_name = None
    if signature_type == "DIGITADA":
        typed_name = text(data.get("nome_assinatura"), "nome da assinatura", 120)
        if len(typed_name) < 3 or any(
            not (character.isalpha() or character in " -'")
            for character in typed_name
        ):
            raise ApiError("Digite seu nome usando letras para adotar a assinatura.")
    secret = password(data.get("senha"))
    geo = location(data.get("localizacao"))
    picture = photo(data.get("foto_base64"))
    handwritten = handwritten_signature(data.get('assinatura_manuscrita_base64'))
    signing_key()  # Falhar antes de coletar evidências se a autenticação estiver sem chave.
    with transaction() as cur:
        doc = locked_document(cur, document_id)
        if doc["status_locacao"] not in ("RESERVA_PENDENTE", "RESERVA_CONFIRMADA"):
            raise ApiError("Contrato indisponível para assinatura.", 409)
        if not hmac.compare_digest(
            str(data.get("sha256_documento", "")), doc["sha256_documento"]
        ):
            raise ApiError(
                "Documento diferente do apresentado. Atualize a leitura.", 409
            )
        cur.execute(
            "SELECT nome_cliente,senha_hash,status_cliente,versao_token FROM cliente WHERE id_cliente=%s",
            (doc["id_cliente"],),
        )
        customer = cur.fetchone()
        try:
            password_ok = check_password_hash(customer["senha_hash"], secret)
        except (ValueError, TypeError):
            password_ok = False
        if (
            customer["status_cliente"] not in ("ATIVO", "APROVADO")
            or customer["versao_token"] != g.identidade_jwt["versao"]
        ):
            raise ApiError("Sessão expirada. Entre novamente na sua conta.", 401)
        if not password_ok:
            raise ApiError("Senha incorreta. Confira e tente novamente.", 422)
        if typed_name and normalized_signature_name(typed_name) != normalized_signature_name(
            customer["nome_cliente"]
        ):
            raise ApiError("Digite o nome completo do seu cadastro para adotar a assinatura.", 422)
        previous = latest(cur, document_id)
        if previous and previous["status"] in ("EM_ANALISE", "ASSINADO"):
            return previous
        signature_id = uuid.uuid4().hex
        evidence = {
            "id_documento": document_id,
            "id_assinatura": signature_id,
            "id_cliente": doc["id_cliente"],
            "sha256_documento": doc["sha256_documento"],
            "sha256_foto": sha256(picture),
            'assinatura_manuscrita_base64': base64.b64encode(handwritten).decode(),
            'sha256_assinatura_manuscrita': sha256(handwritten),
            "tipo_assinatura": signature_type,
            "nome_assinatura": typed_name,
            "aceite": CONSENT,
            "aceito_em_utc": utcnow().isoformat() + "Z",
            "localizacao": geo,
            "ip": request.remote_addr,
            "agente": request.headers.get("User-Agent", "")[:500],
            "autenticacao": "senha_revalidada_e_sessao_jwt",
            "jti_sha256": sha256(g.identidade_jwt["jti"].encode()),
        }
        cur.execute(
            "INSERT INTO contrato_assinatura (id_assinatura,id_documento,foto_cifrada,evidencia_cifrada) VALUES (%s,%s,%s,%s)",
            (
                signature_id,
                document_id,
                seal(signature_id, "foto", picture),
                seal(signature_id, "evidencia", canonical(evidence)),
            ),
        )
        access(cur, document_id, "ACEITAR_EM_ANALISE", signature_id)
        return {"id_assinatura": signature_id, "status": "EM_ANALISE"}


def review(signature_id, data):
    identifier(signature_id)
    approved = data.get("aprovado")
    if type(approved) is not bool:
        raise ApiError("Informe a decisão da análise.")
    reason = text(data.get("motivo"), "motivo", 500)
    if approved and data.get("comparacao_documento_confirmada") is not True:
        raise ApiError(
            "Confirme a comparação facial com documento e a conferência da identidade."
        )
    with transaction() as cur:
        cur.execute(
            "SELECT d.id_locacao FROM contrato_assinatura a JOIN contrato_documento d ON d.id_documento=a.id_documento WHERE a.id_assinatura=%s",
            (signature_id,),
        )
        target = cur.fetchone()
        if not target:
            raise ApiError("Assinatura não encontrada.", 404)
        rental, _ = get_locked(cur, target["id_locacao"])
        cur.execute(
            "SELECT * FROM contrato_assinatura WHERE id_assinatura=%s FOR UPDATE",
            (signature_id,),
        )
        signature = cur.fetchone()
        doc = locked_document(cur, signature["id_documento"])
        if signature["status"] != "EM_ANALISE":
            raise ApiError("Análise já concluída; evidências são imutáveis.", 409)
        if rental["status_locacao"] not in ("RESERVA_PENDENTE", "RESERVA_CONFIRMADA"):
            raise ApiError(
                "Reserva cancelada ou indisponível para concluir assinatura.", 409
            )
        if approved:
            saved = unpack(doc)
            validate_binding(saved, rental)
            evidence = json.loads(
                unseal(signature_id, "evidencia", signature["evidencia_cifrada"])
            )
            if (
                evidence["id_documento"] != doc["id_documento"]
                or evidence["id_assinatura"] != signature_id
                or evidence["id_cliente"] != rental["id_cliente"]
                or evidence["sha256_documento"] != doc["sha256_documento"]
            ):
                raise ApiError(
                    "Evidências não correspondem ao cliente/documento apresentado.", 409
                )
            picture = unseal(signature_id, "foto", signature["foto_cifrada"])
            if sha256(picture) != evidence["sha256_foto"]:
                raise ApiError("Integridade da foto inválida.", 409)
            handwritten = None
            if evidence.get('assinatura_manuscrita_base64'):
                handwritten = handwritten_signature(evidence['assinatura_manuscrita_base64'])
                if sha256(handwritten) != evidence.get('sha256_assinatura_manuscrita'):
                    raise ApiError('Integridade da assinatura manuscrita inválida.', 409)
            code = secrets.token_urlsafe(32)
            accepted = {
                **evidence,
                "validado_em_utc": utcnow().isoformat() + "Z",
                "metodo_validacao": "CONFERENCIA_HUMANA_DOCUMENTO",
                "id_analista": g.identidade_jwt["id"],
                "motivo": reason,
                "codigo_validacao": code,
            }
            receipt = {
                "Cliente": saved["nome"],
                "Aceite UTC": evidence["aceito_em_utc"],
                "Validação UTC": accepted["validado_em_utc"],
                "Localização informada pelo aparelho": json.dumps(
                    evidence["localizacao"], ensure_ascii=False
                ),
                "IP registrado": evidence["ip"],
                "Autenticação": evidence["autenticacao"],
                "Tipo de assinatura": evidence.get("tipo_assinatura", "DESENHADA"),
                "Nome adotado na assinatura": evidence.get("nome_assinatura") or "Não se aplica",
                "Validação facial": "Conferência humana com documento; sem prova de vida automatizada",
                "SHA-256 do documento aceito": doc["sha256_documento"],
                "Identificador da assinatura": signature_id,
                "Código de verificação": code,
                "Hash SHA-256 da evidência facial": evidence["sha256_foto"],
            }
            # Preserva as páginas exatas do PDF apresentado; não reaplica o
            # template nem o renderizador ao concluir a assinatura.
            from html import escape

            receipt_html = "<h2>Recibo de assinatura eletrônica</h2>" + "".join(
                f"<p>{escape(str(k))}: {escape(str(v))}</p>" for k, v in receipt.items()
            )
            final_pdf = append_signature_receipt(
                base64.b64decode(saved["pdf"]),
                handwritten,
                receipt_html,
            )
            manifest = signed_manifest(
                {
                    **accepted,
                    "sha256_pdf": sha256(final_pdf),
                    "versao_template": doc["versao_template"],
                }
            )
            cur.execute(
                "UPDATE contrato_assinatura SET status='ASSINADO',pdf_cifrado=%s,manifesto_cifrado=%s,sha256_pdf=%s,codigo_validacao_hash=%s,metodo_validacao='CONFERENCIA_HUMANA_DOCUMENTO',id_funcionario_analise=%s,motivo_analise=%s,analisado_em=UTC_TIMESTAMP() WHERE id_assinatura=%s",
                (
                    seal(signature_id, "pdf", final_pdf),
                    seal(signature_id, "manifesto", canonical(manifest)),
                    sha256(final_pdf),
                    sha256(code.encode()),
                    g.identidade_jwt["id"],
                    reason,
                    signature_id,
                ),
            )
            cur.execute(
                "INSERT INTO contrato_email (id_email,id_assinatura) VALUES (%s,%s)",
                (uuid.uuid4().hex, signature_id),
            )
        else:
            cur.execute(
                "UPDATE contrato_assinatura SET status='REJEITADA',id_funcionario_analise=%s,motivo_analise=%s,analisado_em=UTC_TIMESTAMP() WHERE id_assinatura=%s",
                (g.identidade_jwt["id"], reason, signature_id),
            )
        access(
            cur,
            doc["id_documento"],
            "APROVAR" if approved else "REJEITAR",
            signature_id,
            reason,
        )
        return {
            "status": "ASSINADO" if approved else "REJEITADA",
            "email": "PENDENTE" if approved else None,
        }


def artifact(document_id, signed=False, manifest=False):
    with transaction() as cur:
        doc = locked_document(cur, document_id)
        if not signed:
            content = base64.b64decode(unpack(doc)["pdf"])
        else:
            cur.execute(
                "SELECT * FROM contrato_assinatura WHERE id_documento=%s AND status='ASSINADO' LIMIT 1",
                (document_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ApiError("Contrato ainda não foi assinado e validado.", 409)
            pdf, receipt, _ = validated_artifacts(
                {
                    **row,
                    "documento_cifrado": doc["documento_cifrado"],
                    "sha256_documento": doc["sha256_documento"],
                }
            )
            content = canonical(receipt) if manifest else pdf
        access(cur, document_id, "BAIXAR_MANIFESTO" if manifest else "BAIXAR_PDF")
        return content
