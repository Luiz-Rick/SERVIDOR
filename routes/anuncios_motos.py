from flask import Blueprint, jsonify, request

from database import execute_query, fetch_all, fetch_one
from routes.admin import administrador_obrigatorio

anuncios_motos_bp = Blueprint(
    "anuncios_motos", __name__, url_prefix="/catalogo-motos"
)

_CAMPOS = (
    "id",
    "nome",
    "categoria",
    "cilindrada",
    "cambio",
    "consumo",
    "preco_dia",
    "imagem",
    "ano_fabricacao",
    "descricao",
    "indicacao",
    "destaque",
    "disponivel_para_aluguel",
    "ativo",
)


def _serializar(registro):
    return {
        "id": registro["id_anuncio"],
        "nome": registro["nome"],
        "categoria": registro["categoria"],
        "cilindrada": registro["cilindrada"],
        "cambio": registro["cambio"],
        "consumo": registro["consumo"],
        "precoDia": int(registro["preco_dia"]),
        "imagem": registro["imagem"],
        "anoFabricacao": registro["ano_fabricacao"],
        "descricao": registro["descricao"],
        "indicacao": registro["indicacao"],
        "destaque": registro["destaque"],
        "disponivelParaAluguel": bool(registro["disponivel_para_aluguel"]),
        "ativo": bool(registro["ativo"]),
    }


def _validar(dados):
    obrigatorios = (
        "id",
        "nome",
        "categoria",
        "cilindrada",
        "cambio",
        "consumo",
        "precoDia",
        "imagem",
        "anoFabricacao",
        "descricao",
        "indicacao",
    )
    faltando = [campo for campo in obrigatorios if dados.get(campo) in (None, "")]
    if faltando:
        return f"Campos obrigatórios faltando: {faltando}"
    if not isinstance(dados["id"], str) or len(dados["id"]) > 80:
        return "O id do anúncio é inválido."
    try:
        if int(dados["precoDia"]) < 0 or int(dados["anoFabricacao"]) < 1900:
            return "Preço e ano do anúncio são inválidos."
    except (TypeError, ValueError):
        return "Preço e ano do anúncio são inválidos."
    return None


@anuncios_motos_bp.route("", methods=["GET"])
def listar_anuncios():
    registros = fetch_all(
        "SELECT id_anuncio, nome, categoria, cilindrada, cambio, consumo, "
        "preco_dia, imagem, ano_fabricacao, descricao, indicacao, destaque, "
        "disponivel_para_aluguel, ativo FROM anuncio_moto ORDER BY nome"
    )
    return jsonify({"anuncios": [_serializar(registro) for registro in registros]})


@anuncios_motos_bp.route("", methods=["POST"])
@administrador_obrigatorio
def criar_anuncio():
    dados = request.get_json(silent=True) or {}
    erro = _validar(dados)
    if erro:
        return jsonify({"error": erro}), 400
    execute_query(
        """
        INSERT INTO anuncio_moto (
            id_anuncio, nome, categoria, cilindrada, cambio, consumo,
            preco_dia, imagem, ano_fabricacao, descricao, indicacao, destaque,
            disponivel_para_aluguel, ativo
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
        ON DUPLICATE KEY UPDATE
            nome = VALUES(nome), categoria = VALUES(categoria),
            cilindrada = VALUES(cilindrada), cambio = VALUES(cambio),
            consumo = VALUES(consumo), preco_dia = VALUES(preco_dia),
            imagem = VALUES(imagem), ano_fabricacao = VALUES(ano_fabricacao),
            descricao = VALUES(descricao), indicacao = VALUES(indicacao),
            destaque = VALUES(destaque),
            disponivel_para_aluguel = VALUES(disponivel_para_aluguel),
            ativo = 1
        """,
        _valores(dados),
    )
    return jsonify({"message": "Anúncio salvo"}), 201


@anuncios_motos_bp.route("/<string:id_anuncio>", methods=["DELETE"])
@administrador_obrigatorio
def remover_anuncio(id_anuncio):
    existente = fetch_one(
        "SELECT id_anuncio FROM anuncio_moto WHERE id_anuncio = %s",
        (id_anuncio,),
    )
    if not existente:
        return jsonify({"error": "Anúncio não encontrado"}), 404
    alterados = execute_query(
        "UPDATE anuncio_moto SET ativo = 0 WHERE id_anuncio = %s",
        (id_anuncio,),
    )
    return jsonify({"message": "Anúncio removido"})


def _valores(dados):
    return (
        dados["id"],
        dados["nome"],
        dados["categoria"],
        dados["cilindrada"],
        dados["cambio"],
        dados["consumo"],
        int(dados["precoDia"]),
        dados["imagem"],
        int(dados["anoFabricacao"]),
        dados["descricao"],
        dados["indicacao"],
        dados.get("destaque"),
        bool(dados.get("disponivelParaAluguel", True)),
    )
