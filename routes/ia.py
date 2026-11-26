import os

from flask import Blueprint, current_app, g, jsonify

from api import ApiError, body, text
from rate_limit import rate_limit
from services.ia import IaProviderError, responder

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
    except IaProviderError as error:
        current_app.logger.warning(
            "LocaAI indisponível: code=%s request_id=%s",
            error.code,
            getattr(g, "request_id", None),
        )
        return jsonify(
            error="Assistente temporariamente indisponível.", codigo=error.code
        ), 503
    return jsonify(resposta=resposta, escopo="informativo")
