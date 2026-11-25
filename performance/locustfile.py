"""Carga somente contra ambiente local/isolado e explicitamente autorizada."""

import os
from urllib.parse import urlparse

from locust import HttpUser, between, task


def test_target():
    target = os.getenv("LOCAJA_LOAD_BASE_URL", "http://127.0.0.1:5000")
    parsed = urlparse(target)
    if os.getenv("LOCAJA_LOAD_TEST") != "1":
        raise RuntimeError("Defina LOCAJA_LOAD_TEST=1 para autorizar teste de carga.")
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise RuntimeError("Carga só é permitida contra localhost/ambiente isolado.")
    return target


class PublicCatalogUser(HttpUser):
    host = test_target()
    wait_time = between(1, 3)

    @task(4)
    def status(self):
        self.client.get("/api/status", name="status")

    @task(1)
    def catalog(self):
        self.client.get("/catalogo-motos", name="catalogo-publico")
