from flask import Blueprint, jsonify

from api import ApiError, body, text
from rate_limit import rate_limit
from services.ia import responder

ia_bp = Blueprint("ia", __name__, url_prefix="/ia")


@ia_bp.post("/chat")
@rate_limit(20, 60)
def chat():
    data = body()
    pergunta = text(data.get("pergunta"), "pergunta", 2000)
    try:
        resposta = responder(pergunta)
    except RuntimeError:
        raise ApiError("Assistente temporariamente indisponível.", 503) from None
    return jsonify(resposta=resposta, escopo="informativo")
