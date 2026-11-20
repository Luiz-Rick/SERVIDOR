from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request
from PIL import Image, UnidentifiedImageError

from database import fetch_one, transaction
from routes.autenticacao import _agendar_email_cadastro
from routes.jwt_auth import jwt_upload_cadastro_obrigatorio
from storage import StorageError, save_file

aut_fotos_bp = Blueprint("aut_fotos", __name__, url_prefix="/auth")

_FOTOS_ESPERADAS = {
    "foto_frente_cnh": "frente_cnh",
    "foto_verso_cnh": "verso_cnh",
    "foto_rosto": "rosto",
}
_EXTENSOES_IMAGEM = {".jpg", ".jpeg", ".png", ".webp"}


@aut_fotos_bp.route("/fotos/<int:id_cliente>", methods=["POST"])
@jwt_upload_cadastro_obrigatorio
def salvar_fotos_cliente(id_cliente):
    if (
        g.identidade_jwt["tipo_usuario"] == "cliente"
        and g.identidade_jwt["id"] != id_cliente
    ):
        return jsonify({"error": "Acesso não autorizado"}), 403

    faltando = [
        campo
        for campo in _FOTOS_ESPERADAS
        if campo not in request.files or not request.files[campo].filename
    ]
    if faltando:
        return jsonify(
            {"error": "Envie as três fotos do cadastro", "campos": faltando}
        ), 400

    arquivos = {campo: request.files[campo] for campo in _FOTOS_ESPERADAS}
    extensoes = {
        campo: Path(arquivo.filename).suffix.lower()
        for campo, arquivo in arquivos.items()
    }
    invalidas = [
        campo
        for campo, extensao in extensoes.items()
        if extensao not in _EXTENSOES_IMAGEM
    ]
    if invalidas:
        return jsonify(
            {"error": "Formato de imagem inválido", "campos": invalidas}
        ), 400

    try:
        caminhos = {}
        # Verifica todas as imagens antes de gravar qualquer arquivo.
        for campo, nome_base in _FOTOS_ESPERADAS.items():
            arquivo = arquivos[campo]
            try:
                imagem = Image.open(arquivo.stream)
                if imagem.width * imagem.height > 16_000_000:
                    return jsonify(error="Imagem excede 16 megapixels."), 400
                imagem.verify()
                arquivo.stream.seek(0)
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                return jsonify(
                    {"error": "Arquivo de imagem inválido", "campo": campo}
                ), 400

        with transaction() as cursor:
            cursor.execute(
                "SELECT status_cliente FROM cliente WHERE id_cliente=%s FOR UPDATE",
                (id_cliente,),
            )
            cliente = cursor.fetchone()
            if not cliente or cliente["status_cliente"] != "PENDENTE":
                return jsonify(error="Cadastro não está pendente."), 409
            for campo, nome_base in _FOTOS_ESPERADAS.items():
                # Nome estável elimina leitura de uma extensão antiga após reenvio.
                caminho = f"clientes/{id_cliente}/{nome_base}.jpg"
                from io import BytesIO

                from werkzeug.datastructures import FileStorage

                with Image.open(arquivos[campo].stream) as image:
                    encoded = BytesIO()
                    image.convert("RGB").save(encoded, format="JPEG")
                encoded.seek(0)
                caminhos[campo] = save_file(
                    FileStorage(
                        encoded, filename=nome_base + ".jpg", content_type="image/jpeg"
                    ),
                    caminho,
                )
            cursor.execute(
                "UPDATE cliente SET documentos_enviados=1 WHERE id_cliente=%s",
                (id_cliente,),
            )
    except (OSError, StorageError):
        current_app.logger.exception("Falha ao salvar fotos do cliente %s", id_cliente)
        return jsonify({"error": "Não foi possível salvar as fotos"}), 500

    cadastro = fetch_one(
        "SELECT email FROM cliente WHERE id_cliente = %s AND status_cliente = 'PENDENTE'",
        (id_cliente,),
    )
    if cadastro:
        _agendar_email_cadastro(cadastro["email"])

    return jsonify({"message": "Fotos armazenadas", "arquivos": caminhos}), 201
