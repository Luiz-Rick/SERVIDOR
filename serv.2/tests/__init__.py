"""Bootstrap independente da ordem de descoberta e sem credenciais de produção."""

import os

# Integração somente por variáveis explícitas TEST_DB_*. Nunca herdar DB_* do .env.
for key, value in {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "33307",
    "DB_USER": "root",
    "DB_PASSWORD": "test-password",
    "DB_NAME": "locaja_test",
}.items():
    os.environ[key] = os.getenv("TEST_" + key, value)
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-that-is-32bytes!"
os.environ["FLASK_SECRET_KEY"] = "test-flask-secret-key-that-is-32bytes!"
os.environ["APP_ENV"] = "test"
os.environ["FIREBASE_CREDENCIAIS"] = ""
for key in (
    "MAIL_SERVER",
    "MAIL_USERNAME",
    "MAIL_PASSWORD",
    "MAIL_DEFAULT_SENDER",
    "SERVIDOR_DE_EMAIL",
    "USUARIO_DE_EMAIL",
    "SENHA_DE_EMAIL",
    "REMETENTE_DE_EMAIL",
):
    os.environ[key] = ""
os.environ["CORS_ORIGINS"] = "http://localhost:54321"
from app import app

app.config["TESTING"] = True
# Cenários operacionais anteriores mantêm o foco em pagamentos/frota. A suíte de
# assinatura habilita explicitamente a exigência e verifica o bloqueio de retirada.
app.config["CONTRATOS_EXIGIR_ASSINATURA"] = False
