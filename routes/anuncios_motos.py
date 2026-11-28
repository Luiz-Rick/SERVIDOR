import base64
import json
from io import BytesIO

from flask import Blueprint, jsonify
from PIL import Image, UnidentifiedImageError

from api import ApiError, body, boolean, integer, money, text
from database import fetch_one, transaction
from routes.admin import administrador_obrigatorio

anuncios_motos_bp = Blueprint("anuncios_motos", __name__, url_prefix="/catalogo-motos")


def _serializar(row):
    return {
        "id": row["id_anuncio"],
        "nome": row["nome"],
        "categoria": row["categoria"],
        "cilindrada": row["cilindrada"],
        "cambio": row["cambio"],
        "consumo": row["consumo"],
        "precoDia": str(row["preco_dia"]),
        "imagem": row["imagem"],
        "anoFabricacao": row["ano_fabricacao"],
        "descricao": row["descricao"],
        "indicacao": row["indicacao"],
        "destaque": row["destaque"],
        "disponivelParaAluguel": bool(row["disponivel_para_aluguel"]),
        "ativo": bool(row["ativo"]),
        "id_modelo": row["id_modelo"],
        "fotos": json.loads(row["fotos_json"] or "[]"),
        "quantidadeTotal": int(row.get("quantidade_total") or 0),
        "quantidadeDisponivel": int(row.get("quantidade_disponivel") or 0),
        "quantidadeReservada": int(row.get("quantidade_reservada") or 0),
        "quantidadeLocada": int(row.get("quantidade_locada") or 0),
        "quantidadeManutencao": int(row.get("quantidade_manutencao") or 0),
    }


@anuncios_motos_bp.get("")
def listar_anuncios():
    # Ordenar apenas as chaves evita carregar descricao/fotos_json no buffer
    # de ordenacao do MySQL; buscar os dados completos depois preserva o contrato.
    with transaction() as cur:
        cur.execute("SELECT id_anuncio FROM anuncio_moto ORDER BY nome LIMIT 500")
        ids = [row["id_anuncio"] for row in cur.fetchall()]
        if not ids:
            return jsonify(anuncios=[])
        cur.execute(
            """SELECT a.*,
                      COALESCE(f.quantidade_total,0) AS quantidade_total,
                      COALESCE(f.quantidade_disponivel,0) AS quantidade_disponivel,
                      COALESCE(f.quantidade_reservada,0) AS quantidade_reservada,
                      COALESCE(f.quantidade_locada,0) AS quantidade_locada,
                      COALESCE(f.quantidade_manutencao,0) AS quantidade_manutencao
                 FROM anuncio_moto a
                 LEFT JOIN (
                   SELECT id_modelo,
                          COUNT(CASE WHEN status_motocicleta <> 'INATIVA' THEN 1 END) AS quantidade_total,
                          COUNT(CASE WHEN status_motocicleta = 'DISPONIVEL' THEN 1 END) AS quantidade_disponivel,
                          COUNT(CASE WHEN status_motocicleta = 'RESERVADA' THEN 1 END) AS quantidade_reservada,
                          COUNT(CASE WHEN status_motocicleta = 'LOCADA' THEN 1 END) AS quantidade_locada,
                          COUNT(CASE WHEN status_motocicleta = 'MANUTENCAO' THEN 1 END) AS quantidade_manutencao
                     FROM motocicleta
                    GROUP BY id_modelo
                 ) f ON f.id_modelo=a.id_modelo
                WHERE a.id_anuncio IN ("""
            + ",".join(["%s"] * len(ids))
            + ")",
            ids,
        )
        por_id = {row["id_anuncio"]: row for row in cur.fetchall()}
    return jsonify(
        anuncios=[_serializar(por_id[id]) for id in ids]
    )


@anuncios_motos_bp.post("")
@administrador_obrigatorio
def criar_anuncio():
    data = body()
    fotos = data.get("fotos", [])
    if not isinstance(fotos, list) or len(fotos) > 10:
        raise ApiError("Máximo de 10 fotos.")
    for foto in fotos:
        try:
            if not isinstance(foto, str) or len(foto) > 2_800_000:
                raise ValueError()
            raw = base64.b64decode(foto, validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.width * image.height > 16_000_000:
                    raise ValueError()
                image.verify()
        except (
            ValueError,
            OSError,
            UnidentifiedImageError,
            Image.DecompressionBombError,
        ):
            raise ApiError("Foto inválida ou maior que 2 MB.") from None
    id = text(data.get("id"), "id", 80)
    model = data.get("id_modelo")
    if model is not None:
        integer(model, "id_modelo")
    values = (
        id,
        text(data.get("nome"), "nome"),
        text(data.get("categoria"), "categoria", 80),
        text(data.get("cilindrada"), "cilindrada", 40),
        text(data.get("cambio"), "cambio", 40),
        text(data.get("consumo"), "consumo", 40),
        money(data.get("precoDia"), "precoDia"),
        text(data.get("imagem"), "imagem", 255),
        integer(data.get("anoFabricacao"), "anoFabricacao", 1900, 2200),
        text(data.get("descricao"), "descricao", 4000),
        text(data.get("indicacao"), "indicacao", 4000),
        text(data.get("destaque"), "destaque", 80, True),
        boolean(data.get("disponivelParaAluguel", True), "disponivelParaAluguel"),
    )
    with transaction() as cur:
        cur.execute(
            "SELECT id_modelo FROM anuncio_moto WHERE id_anuncio=%s FOR UPDATE", (id,)
        )
        previous = cur.fetchone()
        # Consumidor antigo não envia vínculo; edição deve preservá-lo.
        if "id_modelo" not in data and previous:
            model = previous["id_modelo"]
        if model:
            cur.execute(
                "SELECT id_modelo FROM modelo_motocicleta WHERE id_modelo=%s AND status='ATIVO'",
                (model,),
            )
            if not cur.fetchone():
                raise ApiError("Modelo não encontrado.", 404)
        cur.execute(
            """INSERT INTO anuncio_moto (id_anuncio,nome,categoria,cilindrada,cambio,consumo,preco_dia,
          imagem,ano_fabricacao,descricao,indicacao,destaque,disponivel_para_aluguel,id_modelo,fotos_json,ativo)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1)
          ON DUPLICATE KEY UPDATE nome=VALUES(nome),categoria=VALUES(categoria),cilindrada=VALUES(cilindrada),
          cambio=VALUES(cambio),consumo=VALUES(consumo),preco_dia=VALUES(preco_dia),imagem=VALUES(imagem),
          ano_fabricacao=VALUES(ano_fabricacao),descricao=VALUES(descricao),indicacao=VALUES(indicacao),
          destaque=VALUES(destaque),disponivel_para_aluguel=VALUES(disponivel_para_aluguel),
          id_modelo=VALUES(id_modelo),fotos_json=VALUES(fotos_json),ativo=1""",
            (*values, model, json.dumps(fotos)),
        )
    return jsonify(message="Anúncio salvo"), 201


@anuncios_motos_bp.delete("/<string:id_anuncio>")
@administrador_obrigatorio
def remover_anuncio(id_anuncio):
    with transaction() as cur:
        cur.execute(
            "SELECT id_anuncio FROM anuncio_moto WHERE id_anuncio=%s FOR UPDATE",
            (id_anuncio,),
        )
        if not cur.fetchone():
            # Catálogo Flutter inclui anúncios fixos. Tombstone torna remoção compartilhada.
            cur.execute(
                """INSERT INTO anuncio_moto (id_anuncio,nome,categoria,cilindrada,cambio,consumo,
               preco_dia,imagem,ano_fabricacao,descricao,indicacao,ativo,disponivel_para_aluguel)
               VALUES (%s,%s,'Indisponível','-','-','-',0,'-',2000,'Removido','Removido',0,0)""",
                (text(id_anuncio, "id", 80), id_anuncio),
            )
        else:
            cur.execute(
                "UPDATE anuncio_moto SET ativo=0 WHERE id_anuncio=%s", (id_anuncio,)
            )
    return jsonify(message="Anúncio removido")


@anuncios_motos_bp.get("/<string:id>/disponibilidade")
def disponibilidade(id):
    from flask import request

    from services.locacao import period

    inicio, fim = period(request.args)
    anuncio = fetch_one(
        "SELECT id_modelo FROM anuncio_moto WHERE id_anuncio=%s AND ativo=1 AND disponivel_para_aluguel=1",
        (id,),
    )
    if not anuncio or not anuncio["id_modelo"]:
        return jsonify(disponiveis=0)
    row = fetch_one(
        """SELECT COUNT(*) AS total FROM motocicleta m
      JOIN modelo_motocicleta md ON md.id_modelo=m.id_modelo
      WHERE m.id_modelo=%s AND md.status='ATIVO' AND m.status_motocicleta IN ('DISPONIVEL','RESERVADA')
      AND NOT EXISTS (SELECT 1 FROM manutencao t WHERE t.id_motocicleta=m.id_motocicleta AND t.status_manutencao IN ('AGENDADA','EM_ANDAMENTO'))
      AND NOT EXISTS (SELECT 1 FROM locacao l WHERE l.id_motocicleta=m.id_motocicleta
        AND (l.status_locacao IN ('EM_ANDAMENTO','DEVOLVIDA_EM_ANALISE') OR
          (l.status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA')
           AND l.data_hora_inicio<%s AND l.data_hora_devolucao_prevista>%s)))""",
        (anuncio["id_modelo"], fim, inicio),
    )
    return jsonify(disponiveis=row["total"])
