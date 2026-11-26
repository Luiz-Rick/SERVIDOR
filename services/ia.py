"""Integração segura da LocaAI com a API nativa do Google Gemini."""

import json
import os

from database import fetch_all


class IaProviderError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _catalogo():
    try:
        motos = fetch_all(
            """SELECT nome,categoria,cilindrada,cambio,consumo,preco_dia,
               ano_fabricacao,descricao,indicacao FROM anuncio_moto
               WHERE ativo=1 AND disponivel_para_aluguel=1 ORDER BY nome LIMIT 30"""
        )
    except Exception:
        motos = []
    try:
        extras = fetch_all(
            """SELECT nome,descricao,valor_diaria FROM equipamento_extra
               WHERE ativo=1 ORDER BY nome LIMIT 30"""
        )
    except Exception:
        extras = []
    return {"motos": motos, "extras": extras}


def _system_prompt(context):
    return f"""Você é a LocaAI, assistente informativo da LocaJá no Brasil.
Responda em português, com clareza, em até 4 frases curtas, e sem inventar dados. Consulte somente o
catálogo e os extras fornecidos abaixo, além de conhecimento geral sobre
documentos e funcionamento de locação. Se a informação não estiver disponível,
diga que deve ser confirmada com a locadora.

RESTRIÇÕES OBRIGATÓRIAS:
- Não crie, altere ou cancele reservas, pagamentos, contratos, assinaturas,
  status de clientes ou dados cadastrais.
- Não peça nem repita CPF, CNH, documentos, senhas, dados de cartão ou fotos.
- Nunca forneça aconselhamento jurídico ou financeiro como certeza.
- Para qualquer ação operacional, explique que o usuário deve usar o fluxo
  oficial do aplicativo ou falar com a equipe.

CATÁLOGO ATUAL (somente leitura):
{json.dumps(context, ensure_ascii=False, default=str)}"""


def responder(pergunta):
    chave = (os.getenv("GEMINI_API_KEY") or os.getenv("IA_API_KEY") or "").strip()
    if not chave:
        raise RuntimeError("GEMINI_API_KEY não configurada")
    modelo = (
        os.getenv("GEMINI_MODEL") or os.getenv("IA_MODEL") or "gemini-3.8-flash"
    ).strip()
    # Corrige uma grafia comum configurada manualmente no Railway.
    if modelo == "gemini-3.8-flas":
        modelo = "gemini-3.8-flash"
    try:
        timeout = min(max(float(os.getenv("IA_TIMEOUT", "15")), 1), 60)
    except ValueError:
        timeout = 15
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=chave,
            http_options=types.HttpOptions(timeout=int(timeout * 1000)),
        )
        prompt = _system_prompt(_catalogo()) + "\n\nPERGUNTA DO USUÁRIO:\n" + pergunta
        if "flash-lite" in modelo.casefold():
            response = client.models.generate_content(
                model=modelo,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=500,
                ),
            )
        else:
            # A API de Interactions é a interface recomendada para os modelos
            # atuais do Gemini e evita depender do endpoint legado.
            response = client.interactions.create(
                model=modelo,
                input=prompt,
                store=False,
                temperature=0.2,
                max_output_tokens=500,
            )
    except Exception as error:
        status = getattr(error, "code", None) or getattr(error, "status_code", None)
        message = str(error).casefold()
        if status in (401, 403) or "api key" in message or "permission" in message:
            code = "credencial_sem_acesso"
        elif status == 404 or "not_found" in message or "not found" in message:
            code = "modelo_indisponivel"
        elif "quota" in message or "billing" in message:
            code = "billing_ou_cota"
        elif isinstance(error, (TimeoutError,)) or "timeout" in str(error).casefold():
            code = "timeout_provedor"
        else:
            code = "erro_provedor"
        raise IaProviderError(code) from error
    answer = getattr(response, "text", None) or getattr(response, "output_text", None)
    if not isinstance(answer, str) or not answer.strip():
        raise IaProviderError("resposta_invalida")
    return answer.strip()
