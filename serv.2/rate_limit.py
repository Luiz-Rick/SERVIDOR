import hashlib
import time
from functools import wraps

from flask import current_app, g, request

from api import ApiError
from database import transaction


def rate_limit(limite, janela_segundos, por_conta=False):
    def decorador(funcao):
        @wraps(funcao)
        def protegida(*args, **kwargs):
            if current_app.config.get("TESTING") and not current_app.config.get(
                "TEST_RATE_LIMIT"
            ):
                return funcao(*args, **kwargs)
            # Contador compartilhado entre workers; usa somente IP do peer confiável.
            identity = getattr(g, "identidade_jwt", None)
            scope = (
                f"{identity['tipo_usuario']}:{identity['id']}"
                if por_conta and identity
                else request.remote_addr
            )
            key = hashlib.sha256(f"{scope}:{request.endpoint}".encode()).hexdigest()
            window = int(time.time()) // janela_segundos
            with transaction() as cur:
                cur.execute(
                    """INSERT INTO limite_requisicao (chave,janela,tentativas) VALUES (%s,%s,1)
                 ON DUPLICATE KEY UPDATE tentativas=IF(janela=VALUES(janela),tentativas+1,1),
                 janela=VALUES(janela)""",
                    (key, window),
                )
                cur.execute(
                    "SELECT tentativas FROM limite_requisicao WHERE chave=%s", (key,)
                )
                attempts = cur.fetchone()["tentativas"]
            if attempts > limite:
                raise ApiError("Muitas tentativas; tente novamente mais tarde.", 429)
            return funcao(*args, **kwargs)

        return protegida

    return decorador


def clear_rate_limits():
    # Compatibilidade com ferramentas antigas; não remove contadores de produção.
    pass
