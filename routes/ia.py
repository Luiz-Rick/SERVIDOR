import os

from flask import Blueprint, current_app, g, jsonify

from api import ApiError, body, text
from rate_limit import rate_limit
from services.ia import responder

ia_bp = Blueprint("ia", __name__, url_prefix="/ia")


@ia_bp.get("/status")
def status():
    """Diagnóstico não sensível para confirmar a configuração do provedor."""
    modelo = os.getenv("GEMINI_MODEL") or os.getenv("IA_MODEL") or "gemini-3.8-flash"
    if modelo == "gemini-3.8-flas":
        modelo = "gemini-3.8-flash"
    return jsonify(
        configurada=bool((os.getenv("GEMINI_API_KEY") or os.getenv("IA_API_KEY") or "").strip()),
        provedor="gemini",
        modelo=modelo,
    )


@ia_bp.post("/chat")
@rate_limit(20, 60)
def chat():
    data = body()
    pergunta = text(data.get("pergunta"), "pergunta", 2000)
    try:
        resposta = responder(pergunta)
    except RuntimeError as error:
        current_app.logger.warning(
            "LocaAI indisponível: type=%s request_id=%s",
            type(error).__name__,
            getattr(g, "request_id", None),
        )
        raise ApiError("Assistente temporariamente indisponível.", 503) from None
    return jsonify(resposta=resposta, escopo="informativo")
