import os
from datetime import timedelta
from functools import wraps
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, redirect, request, send_file

from database import (
    TransactionConflictError,
    execute_transaction,
    fetch_all,
    fetch_one,
)
from routes.jwt_auth import jwt_permitido
from routes.aut import _agendar_email_aprovacao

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
        funcionario = fetch_one(
            "SELECT perfil, status_funcionario FROM funcionario "
            "WHERE id_funcionario = %s",
            (g.identidade_jwt["id"],),
        )
        if (
            not funcionario
            or funcionario["perfil"] != "ADMINISTRADOR"
            or funcionario["status_funcionario"] != "ATIVO"
        ):
            return jsonify({"error": "Acesso restrito a administradores"}), 403
        return funcao(*args, **kwargs)

    return decorada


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
        "nome_contato_emergencia": registro["nome_contato_emergencia"],
        "telefone_contato_emergencia": registro["telefone_contato_emergencia"],
        "cep": registro["cep"],
        "logradouro": registro["logradouro"],
        "numero_endereco": registro["numero_endereco"],
        "complemento": registro["complemento"],
        "cidade": registro["cidade"],
        "uf": registro["uf"],
        "status": registro["status_cliente"],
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
                c.data_nascimento, c.telefone, c.cnh_numero, c.cnh_validade,
                c.nome_contato_emergencia, c.telefone_contato_emergencia,
                c.cep, c.logradouro, c.numero_endereco, c.complemento,
                c.cidade, c.uf, c.status_cliente, c.data_cadastro
            FROM cliente c
            {filtro}
            ORDER BY c.data_cadastro DESC
            """,
            parametros,
        )
        return jsonify({"cadastros": [_serializar_cadastro(registro) for registro in registros]})
    except Exception:
        current_app.logger.exception("Falha ao listar cadastros pendentes")
        return jsonify({"error": "Não foi possível carregar os cadastros"}), 500


@admin_bp.route("/cadastros/<int:id_cliente>/status", methods=["PUT"])
@administrador_obrigatorio
def decidir_cadastro(id_cliente):
    dados = request.get_json(silent=True) or {}
    status = dados.get("status")
    mapa_status = {"aprovado": "APROVADO", "rejeitado": "REJEITADO"}
    novo_status = mapa_status.get(status)
    if novo_status is None:
        return jsonify({"error": "Informe status aprovado ou rejeitado"}), 400

    try:
        execute_transaction(
            [
                (
                    """
                    UPDATE cliente
                    SET status_cliente = %s, data_analise = CURRENT_TIMESTAMP,
                        id_funcionario_analise = %s
                    WHERE id_cliente = %s AND status_cliente = 'PENDENTE'
                    """,
                    (novo_status, g.identidade_jwt["id"], id_cliente),
                )
            ],
            expected_rowcounts={0: 1},
        )
        if novo_status == "APROVADO":
            cadastro = fetch_one(
                "SELECT nome_cliente, email FROM cliente WHERE id_cliente = %s",
                (id_cliente,),
            )
            if cadastro:
                _agendar_email_aprovacao(
                    cadastro["nome_cliente"],
                    cadastro["email"],
                )
            else:
                current_app.logger.error(
                    "Cadastro %s aprovado, mas não foi possível localizar o e-mail",
                    id_cliente,
                )
        return jsonify({"id": id_cliente, "status": novo_status}), 200
    except TransactionConflictError:
        return jsonify({"error": "Cadastro não encontrado ou já analisado"}), 409
    except Exception:
        current_app.logger.exception("Falha ao decidir cadastro %s", id_cliente)
        return jsonify({"error": "Não foi possível atualizar o cadastro"}), 500


@admin_bp.route("/cadastros/<int:id_cliente>/documentos/<tipo>", methods=["GET"])
@administrador_obrigatorio
def obter_documento(id_cliente, tipo):
    coluna = _DOCUMENTOS.get(tipo)
    if coluna is None:
        return jsonify({"error": "Documento inválido"}), 404

    upload_folder = os.getenv("UPLOAD_FOLDER") or current_app.config.get("UPLOAD_FOLDER")
    base = _DOCUMENTOS[tipo]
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
                COUNT(CASE WHEN status_locacao = 'FINALIZADA'
                    AND data_hora_devolucao_real >= DATE_FORMAT(CURRENT_DATE, '%Y-%m-01')
                    THEN 1 END) AS vendas_mes,
                COALESCE(SUM(CASE WHEN status_locacao = 'FINALIZADA'
                    AND data_hora_devolucao_real >= DATE_FORMAT(CURRENT_DATE, '%Y-%m-01')
                    THEN valor_total_final ELSE 0 END), 0) AS receita_mes
            FROM locacao
            """
        )
        motos = fetch_one(
            "SELECT COUNT(*) AS total FROM motocicleta "
            "WHERE status_motocicleta <> 'INATIVA'"
        )
        vendedores = fetch_all(
            """
            SELECT id_funcionario AS id, nome_funcionario AS nome, email,
                telefone, cargo, status_funcionario AS status
            FROM funcionario
            WHERE perfil = 'FUNCIONARIO' AND status_funcionario = 'ATIVO'
            ORDER BY nome_funcionario
            """
        )
        return jsonify(
            {
                "vendas_mes": metricas["vendas_mes"] or 0,
                "receita_mes": float(metricas["receita_mes"] or 0),
                "motos_cadastradas": motos["total"] or 0,
                "vendedores": vendedores,
            }
        )
    except Exception:
        current_app.logger.exception("Falha ao carregar dashboard administrativo")
        return jsonify({"error": "Não foi possível carregar o dashboard"}), 500
