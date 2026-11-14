import os


bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"

try:
    workers = max(1, int(os.getenv("WEB_CONCURRENCY", "2")))
except ValueError as erro:
    raise RuntimeError("WEB_CONCURRENCY deve ser um número inteiro") from erro

timeout = int(os.getenv("GUNICORN_TIMEOUT", "60"))
graceful_timeout = int(os.getenv("GUNICORN_GRACEFUL_TIMEOUT", "30"))
keepalive = int(os.getenv("GUNICORN_KEEPALIVE", "5"))
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("LOG_LEVEL", "info")
