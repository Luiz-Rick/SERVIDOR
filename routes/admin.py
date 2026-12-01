import os
from datetime import timedelta
from decimal import Decimal
from functools import wraps
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, redirect, request, send_file

from api import ApiError, audit, body, integer, money, text
from database import (
    fetch_all,
    fetch_one,
    transaction,
)
from routes.autenticacao import _agendar_email_aprovacao
from routes.jwt_auth import jwt_permitido

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

_DOCUMENTOS = {
    "frente_cnh": "foto_frente_cnh",
    "verso_cnh": "foto_verso_cnh",
    "rosto": "foto_rosto",
}


def administrador_obrigatorio(funcao):
    @wraps(funcao)
    @jwt_permitido("funcionario")
    def decorada(*args, **kwargs):
        if g.identidade_jwt.get("perfil") != "ADMINISTRADOR":
            return jsonify({"error": "Acesso restrito a administradores"}), 403
        return funcao(*args, **kwargs)

    return decorada


@admin_bp.get('/frota')
@administrador_obrigatorio
def frota_listar():
    try:
        limite = integer(int(request.args.get('limite', '500')), 'limite', 1, 500)
        deslocamento = integer(int(request.args.get('deslocamento', '0')), 'deslocamento', 0)
    except ValueError:
        raise ApiError('Paginação inválida.') from None
    motos = fetch_all(
        'SELECT m.id_motocicleta,m.id_modelo,m.placa,m.renavam,m.chassi,'
        'm.marca,m.modelo,m.ano_fabricacao,m.cor,m.valor_franquia_padrao,'
        'm.status_motocicleta FROM motocicleta m '
        'ORDER BY m.id_motocicleta DESC LIMIT %s OFFSET %s',
        (limite, deslocamento),
    )
    return jsonify(motos=motos)


@admin_bp.post('/frota')
@administrador_obrigatorio
def frota_criar():
    data = body()
    anuncio_id = text(data.get('id_anuncio'), 'id_anuncio', 80)
    marca = text(data.get('marca'), 'marca', 50)
    modelo = text(data.get('modelo'), 'modelo', 100)
    placa = text(data.get('placa'), 'placa', 10).upper()
    ano = integer(data.get('ano_fabricacao'), 'ano_fabricacao', 1900, 2200)
    renavam = text(data.get('renavam'), 'renavam', 15)
    chassi = text(data.get('chassi'), 'chassi', 20, True)
    cor = text(data.get('cor'), 'cor', 30, True)
    franquia = money(data.get('valor_franquia_padrao', 0), 'valor_franquia_padrao')
    with transaction() as cur:
        cur.execute('SELECT * FROM anuncio_moto WHERE id_anuncio=%s FOR UPDATE', (anuncio_id,))
        anuncio = cur.fetchone()
        if not anuncio or not anuncio['ativo'] or not anuncio['disponivel_para_aluguel']:
            raise ApiError('Salve e ative o anúncio para aluguel antes de adicionar unidades.', 409)
        model_id = anuncio['id_modelo']
        if model_id:
            cur.execute('SELECT * FROM modelo_motocicleta WHERE id_modelo=%s FOR UPDATE', (model_id,))
            model = cur.fetchone()
            if not model or model['status'] != 'ATIVO' or model['marca'].casefold() != marca.casefold() or model['modelo'].casefold() != modelo.casefold():
                raise ApiError('Marca ou modelo não corresponde ao vínculo do anúncio.', 409)
        else:
            cur.execute('SELECT * FROM modelo_motocicleta WHERE marca=%s AND modelo=%s AND ano_modelo=%s FOR UPDATE', (marca, modelo, anuncio['ano_fabricacao']))
            model = cur.fetchone()
            if model:
                if model['status'] != 'ATIVO':
                    raise ApiError('Modelo inativo.', 409)
                model_id = model['id_modelo']
            else:
                cur.execute(
                    "SELECT COLUMN_NAME,COLUMN_TYPE FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='modelo_motocicleta'"
                )
                buscar_colunas = getattr(cur, "fetchall", None)
                colunas_modelo = (
                    {
                        row["COLUMN_NAME"]: row["COLUMN_TYPE"]
                        for row in buscar_colunas()
                    }
                    if callable(buscar_colunas)
                    else {
                        "marca": "varchar",
                        "modelo": "varchar",
                        "categoria": "varchar",
                        "cilindrada": "varchar",
                        "ano_modelo": "int",
                        "valor_diaria": "decimal",
                    }
                )
                cilindrada = str(anuncio["cilindrada"] or "").strip()
                if "int" in colunas_modelo.get("cilindrada", "").lower():
                    numero_cilindrada = "".join(
                        caractere for caractere in cilindrada if caractere.isdigit()
                    )
                    if not numero_cilindrada or int(numero_cilindrada) <= 0:
                        raise ApiError(
                            "A cilindrada do anúncio precisa conter um número maior que zero.",
                            409,
                        )
                    cilindrada = int(numero_cilindrada)
                preco_diaria = Decimal(str(anuncio["preco_dia"]))
                campos_modelo = {
                    "marca": marca,
                    "modelo": modelo,
                    "categoria": anuncio["categoria"],
                    "cilindrada": cilindrada,
                    "ano_modelo": anuncio["ano_fabricacao"],
                    "valor_diaria": preco_diaria,
                    "valor_semanal": preco_diaria * 7,
                    "valor_mensal": preco_diaria * 30,
                    "descricao": anuncio.get("descricao"),
                }
                campos_modelo = {
                    campo: valor
                    for campo, valor in campos_modelo.items()
                    if campo in colunas_modelo
                }
                colunas = ",".join(campos_modelo)
                marcadores = ",".join(["%s"] * len(campos_modelo))
                cur.execute(
                    f"INSERT INTO modelo_motocicleta ({colunas}) VALUES ({marcadores})",
                    tuple(campos_modelo.values()),
                )
                model_id = cur.lastrowid
            cur.execute('UPDATE anuncio_moto SET id_modelo=%s WHERE id_anuncio=%s', (model_id, anuncio_id))
        cur.execute('INSERT INTO motocicleta (id_modelo,placa,chassi,renavam,marca,modelo,ano_fabricacao,cor,valor_diaria_padrao,valor_franquia_padrao) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)', (model_id, placa, chassi, renavam, marca, modelo, ano, cor, anuncio['preco_dia'], franquia))
        bike_id = cur.lastrowid
        audit(cur, 'CRIAR_MOTOCICLETA', 'motocicleta', bike_id)
    return jsonify(id_motocicleta=bike_id, id_modelo=model_id, message='Unidade cadastrada'), 201


@admin_bp.patch('/frota/<int:id_motocicleta>')
@administrador_obrigatorio
def frota_editar(id_motocicleta):
    data = body()
    permitidos = {'placa', 'renavam', 'chassi', 'cor', 'ano_fabricacao', 'valor_franquia_padrao'}
    if not data or set(data) - permitidos:
        raise ApiError('Informe apenas campos editáveis da unidade.')
    validadores = {
        'placa': lambda value: text(value, 'placa', 10).upper(),
        'renavam': lambda value: text(value, 'renavam', 15),
        'chassi': lambda value: text(value, 'chassi', 20, True),
        'cor': lambda value: text(value, 'cor', 30, True),
        'ano_fabricacao': lambda value: integer(value, 'ano_fabricacao', 1900, 2200),
        'valor_franquia_padrao': lambda value: money(value, 'valor_franquia_padrao'),
    }
    alteracoes = {key: validadores[key](value) for key, value in data.items()}
    with transaction() as cur:
        cur.execute(
            'SELECT id_motocicleta,status_motocicleta FROM motocicleta '
            'WHERE id_motocicleta=%s FOR UPDATE', (id_motocicleta,),
        )
        moto = cur.fetchone()
        if not moto:
            raise ApiError('Motocicleta não encontrada.', 404)
        cur.execute('SELECT 1 FROM locacao WHERE id_motocicleta=%s LIMIT 1', (id_motocicleta,))
        if cur.fetchone() or moto['status_motocicleta'] != 'DISPONIVEL':
            raise ApiError('Unidade com histórico ou indisponível não pode ser editada.', 409)
        cur.execute(
            'UPDATE motocicleta SET '
            + ','.join(f'{key}=%s' for key in alteracoes)
            + ' WHERE id_motocicleta=%s',
            (*alteracoes.values(), id_motocicleta),
        )
        audit(cur, 'EDITAR_MOTOCICLETA', 'motocicleta', id_motocicleta)
    return jsonify(message='Unidade atualizada')


def _serializar_cadastro(registro):
    return {
        "id": registro["id_cliente"],
        "nome": registro["nome_cliente"],
        "email": registro["email"],
        "cpf": registro["cpf"],
        "rg": registro["rg"],
        "data_nascimento": registro["data_nascimento"],
        "telefone": registro["telefone"],
        "cnh_numero": registro["cnh_numero"],
        "cnh_validade": registro["cnh_validade"],
        "cnh_categoria": registro["cnh_categoria"],
        "nome_contato_emergencia": registro["nome_contato_emergencia"],
        "telefone_contato_emergencia": registro["telefone_contato_emergencia"],
        "cep": registro["cep"],
        "logradouro": registro["logradouro"],
        "numero_endereco": registro["numero_endereco"],
        "complemento": registro["complemento"],
        "cidade": registro["cidade"],
        "uf": registro["uf"],
        "status": registro["status_cliente"],
        "motivo_rejeicao": registro.get("motivo_rejeicao"),
        "data_cadastro": registro["data_cadastro"],
        "documentos": {
            nome: f"/admin/cadastros/{registro['id_cliente']}/documentos/{nome}"
            for nome in _DOCUMENTOS
        },
    }


@admin_bp.route("/cadastros", methods=["GET"])
@administrador_obrigatorio
def listar_cadastros():
    status = request.args.get("status", "PENDENTE").upper()
    if status not in {"PENDENTE", "APROVADO", "REJEITADO", "TODOS"}:
        return jsonify({"error": "Status de cadastro inválido"}), 400

    filtro = "" if status == "TODOS" else "WHERE c.status_cliente = %s"
    parametros = () if not filtro else (status,)
    try:
        registros = fetch_all(
            f"""
            SELECT c.id_cliente, c.nome_cliente, c.email, c.cpf, c.rg,
                c.data_nascimento, c.telefone, c.cnh_numero, c.cnh_validade, c.cnh_categoria,
                c.nome_contato_emergencia, c.telefone_contato_emergencia,
                c.cep, c.logradouro, c.numero_endereco, c.complemento,
                c.cidade, c.uf, c.status_cliente, c.motivo_rejeicao, c.data_cadastro
            FROM cliente c
            {filtro}
            ORDER BY c.data_cadastro DESC
            """,
            parametros,
        )
        return jsonify(
            {"cadastros": [_serializar_cadastro(registro) for registro in registros]}
        )
    except Exception:
        current_app.logger.exception("Falha ao listar cadastros pendentes")
        return jsonify({"error": "Não foi possível carregar os cadastros"}), 500


@admin_bp.route("/cadastros/<int:id_cliente>/status", methods=["PUT"])
@administrador_obrigatorio
def decidir_cadastro(id_cliente):
    data = body()
    status = text(data.get("status"), "status", 20)
    novo_status = {"aprovado": "APROVADO", "rejeitado": "REJEITADO"}.get(status)
    if not novo_status:
        raise ApiError("Informe status aprovado ou rejeitado.")
    motivo_rejeicao = (
        text(data.get("motivo_rejeicao"), "motivo_rejeicao", 500)
        if novo_status == "REJEITADO"
        else None
    )
    with transaction() as cur:
        cur.execute(
            "SELECT nome_cliente,email,status_cliente,documentos_enviados FROM cliente WHERE id_cliente=%s FOR UPDATE",
            (id_cliente,),
        )
        cadastro = cur.fetchone()
        if not cadastro or cadastro["status_cliente"] != "PENDENTE":
            raise ApiError("Cadastro não encontrado ou já analisado.", 409)
        if novo_status == "APROVADO" and not cadastro["documentos_enviados"]:
            raise ApiError(
                "Envio completo dos documentos é necessário para aprovação.", 409
            )
        cur.execute(
            "UPDATE cliente SET status_cliente=%s,data_analise=CURRENT_TIMESTAMP,id_funcionario_analise=%s,motivo_rejeicao=%s WHERE id_cliente=%s",
            (novo_status, g.identidade_jwt["id"], motivo_rejeicao, id_cliente),
        )
        audit(cur, novo_status, "cliente", id_cliente)
    if novo_status == "APROVADO":
        _agendar_email_aprovacao(cadastro["nome_cliente"], cadastro["email"])
    return jsonify(id=id_cliente, status=novo_status, motivo_rejeicao=motivo_rejeicao)


@admin_bp.route("/cadastros/<int:id_cliente>/documentos/<tipo>", methods=["GET"])
@administrador_obrigatorio
def obter_documento(id_cliente, tipo):
    coluna = _DOCUMENTOS.get(tipo)
    if coluna is None:
        return jsonify({"error": "Documento inválido"}), 404

    upload_folder = os.getenv("UPLOAD_FOLDER") or current_app.config.get(
        "UPLOAD_FOLDER"
    )
    base = tipo
    if not upload_folder:
        try:
            from firebase_admin import storage

            bucket = storage.bucket()
            blobs = bucket.list_blobs(prefix=f"clientes/{id_cliente}/{base}.")
            blob = next(blobs, None)
            if blob is None:
                return jsonify({"error": "Documento não encontrado"}), 404
            return redirect(
                blob.generate_signed_url(
                    version="v4",
                    expiration=timedelta(minutes=5),
                    method="GET",
                )
            )
        except Exception:
            current_app.logger.exception(
                "Falha ao gerar URL protegida do documento do cliente %s",
                id_cliente,
            )
            return jsonify({"error": "Não foi possível carregar o documento"}), 500

    arquivos = [
        Path(upload_folder) / f"clientes/{id_cliente}/{base}{extensao}"
        for extensao in (".jpg", ".jpeg", ".png", ".webp")
    ]
    caminho = next((arquivo for arquivo in arquivos if arquivo.is_file()), None)
    if caminho is None:
        return jsonify({"error": "Documento não encontrado"}), 404
    return send_file(caminho)


@admin_bp.route("/dashboard", methods=["GET"])
@administrador_obrigatorio
def dashboard():
    try:
        metricas = fetch_one(
            """
            SELECT
                COUNT(CASE WHEN p.status = 'CONFIRMADO'
                    AND p.confirmado_em >= DATE_FORMAT(CURRENT_DATE, '%%Y-%%m-01')
                    THEN 1 END) AS vendas_mes,
                COALESCE(SUM(CASE WHEN p.status = 'CONFIRMADO'
                    AND p.confirmado_em >= DATE_FORMAT(CURRENT_DATE, '%%Y-%%m-01')
                    THEN p.valor ELSE 0 END), 0) AS receita_mes
            FROM locacao l
            LEFT JOIN pagamento p ON p.id_locacao=l.id_locacao
            """
        )
        reembolsos = fetch_one(
            """SELECT COUNT(*) AS quantidade,
                      COALESCE(SUM(p.valor),0) AS total
                 FROM pagamento p
                WHERE p.status='ESTORNADO'
                  AND p.data_atualizacao >= DATE_FORMAT(CURRENT_DATE, '%%Y-%%m-01')"""
        )
        historico_receita = fetch_all(
            """SELECT DATE_FORMAT(p.confirmado_em, '%%Y-%%m') AS mes,
                      COUNT(*) AS vendas, COALESCE(SUM(p.valor), 0) AS receita
                 FROM pagamento p
                WHERE p.status='CONFIRMADO'
                  AND p.confirmado_em >= DATE_SUB(
                      DATE_FORMAT(CURRENT_DATE, '%%Y-%%m-01'), INTERVAL 11 MONTH)
                GROUP BY DATE_FORMAT(p.confirmado_em, '%%Y-%%m')
                ORDER BY mes DESC"""
        )
        motos = fetch_one(
            """SELECT
                 COUNT(CASE WHEN status_motocicleta <> 'INATIVA' THEN 1 END) AS total,
                 COUNT(CASE WHEN status_motocicleta = 'DISPONIVEL' THEN 1 END) AS disponiveis,
                 COUNT(CASE WHEN status_motocicleta = 'RESERVADA' THEN 1 END) AS reservadas,
                 COUNT(CASE WHEN status_motocicleta = 'LOCADA' THEN 1 END) AS locadas,
                 COUNT(CASE WHEN status_motocicleta = 'MANUTENCAO' THEN 1 END) AS manutencao
               FROM motocicleta"""
        )
        reservas = fetch_all(
            """SELECT l.id_locacao,l.id_motocicleta,l.codigo_contrato,
                      l.status_locacao,l.data_hora_inicio,
                      l.data_hora_devolucao_prevista,
                      c.nome_cliente,
                      CONCAT(m.marca,' ',m.modelo) AS motocicleta
               FROM locacao l
               JOIN cliente c ON c.id_cliente=l.id_cliente
               JOIN motocicleta m ON m.id_motocicleta=l.id_motocicleta
              WHERE l.status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA')
              ORDER BY c.nome_cliente ASC,l.data_hora_inicio ASC
              LIMIT 100"""
        )
        proximas_devolucoes = fetch_all(
            """SELECT c.nome_cliente,l.codigo_contrato,l.status_locacao,
                      l.data_hora_devolucao_prevista
               FROM locacao l JOIN cliente c ON c.id_cliente=l.id_cliente
              WHERE l.status_locacao IN ('RESERVA_CONFIRMADA','EM_ANDAMENTO')
                AND l.data_hora_devolucao_prevista >= UTC_TIMESTAMP()
              ORDER BY c.nome_cliente ASC,l.data_hora_devolucao_prevista ASC
              LIMIT 100"""
        )
        vendas = fetch_all(
            """SELECT p.id_pagamento,p.id_locacao,p.valor,p.forma_pagamento,
                      p.status,p.confirmado_em AS data_venda,
                      p.data_atualizacao AS data_reembolso,
                      l.codigo_contrato,c.nome_cliente AS cliente,
                      CONCAT(m.marca,' ',m.modelo) AS motocicleta,
                      p.descricao
               FROM pagamento p
               JOIN locacao l ON l.id_locacao=p.id_locacao
               JOIN cliente c ON c.id_cliente=l.id_cliente
               JOIN motocicleta m ON m.id_motocicleta=l.id_motocicleta
              WHERE p.status IN ('CONFIRMADO','ESTORNADO','CANCELADO')
                AND (CASE WHEN p.status='ESTORNADO' THEN p.data_atualizacao
                          ELSE COALESCE(p.confirmado_em,p.data_atualizacao,p.criado_em) END)
                    >= DATE_FORMAT(CURRENT_DATE, '%%Y-%%m-01')
              ORDER BY (CASE WHEN p.status='ESTORNADO' THEN p.data_atualizacao
                             ELSE COALESCE(p.confirmado_em,p.data_atualizacao,p.criado_em) END) DESC
              LIMIT 100"""
        )
        return jsonify(
            {
                "vendas_mes": metricas["vendas_mes"] or 0,
                "receita_mes": float(metricas["receita_mes"] or 0),
                "historico_receita": [
                    {
                        "mes": item["mes"],
                        "vendas": item["vendas"] or 0,
                        "receita": float(item["receita"] or 0),
                    }
                    for item in historico_receita
                ],
                "devolucoes_mes": reembolsos["quantidade"] or 0,
                "devolvido_mes": float(reembolsos["total"] or 0),
                "motos_cadastradas": motos["total"] or 0,
                "motos_disponiveis": motos["disponiveis"] or 0,
                "motos_reservadas": motos["reservadas"] or 0,
                "motos_locadas": motos["locadas"] or 0,
                "motos_manutencao": motos["manutencao"] or 0,
                "reservas": reservas,
                "proximas_devolucoes": proximas_devolucoes,
                "vendas": vendas,
            }
        )
    except Exception:
        current_app.logger.exception("Falha ao carregar dashboard administrativo")
        return jsonify({"error": "Não foi possível carregar o dashboard"}), 500
