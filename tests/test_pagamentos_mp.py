import os
import json
import hmac
import hashlib
from unittest import mock
import pytest
from app import app as flask_app

# Helper to set testing config
flask_app.config.update({
    "TESTING": True,
    "MERCADOPAGO_ACCESS_TOKEN": "test-token",
    "MERCADOPAGO_WEBHOOK_SECRET": "a" * 32,
})
client = flask_app.test_client()

@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    # Ensure env vars exist for the duration of tests
    monkeypatch.setenv("MERCADOPAGO_ACCESS_TOKEN", "test-token")
    monkeypatch.setenv("MERCADOPAGO_WEBHOOK_SECRET", "a" * 32)
    yield

def mock_transaction_success(*args, **kwargs):
    """Mock context manager that yields a cursor with minimal behavior."""
    class Cursor:
        def __init__(self):
            self.lastrowid = 12345
            self._data = {}
        def execute(self, sql, params=None):
            # Store last executed sql for possible assertions (optional)
            self._last_sql = sql
            self._last_params = params
        def fetchone(self):
            # Return a fake contrato/locacao record as needed
            return {"status_locacao": "AGUARDANDO_PAGAMENTO"}
        def fetchall(self):
            return []
    return mock.patch('database.transaction', lambda: mock.MagicMock(__enter__=lambda s: Cursor(), __exit__=lambda s, exc_type, exc, tb: None))

def test_criar_preferencia_success(monkeypatch):
    # Mock DB transaction
    cursor = mock.Mock()
    cursor.lastrowid = 999
    cursor.fetchone.return_value = {"status_locacao": "AGUARDANDO_PAGAMENTO"}
    monkeypatch.setattr('database.transaction', lambda: mock.MagicMock(__enter__=lambda _: cursor, __exit__=lambda *a: None))

    # Mock Mercado Pago SDK
    pref_response = {
        "status": 201,
        "response": {"id": "pref-001", "init_point": "https://checkout.test"},
    }
    mock_sdk = mock.Mock()
    mock_sdk.preference.return_value.create.return_value = pref_response
    monkeypatch.setattr('mercadopago.SDK', lambda token: mock_sdk)

    payload = {
        "id_locacao": 1,
        "valor": "150.00",
        "forma_pagamento": "PIX",
        "descricao": "Teste",
    }
    resp = client.post('/api/pagamentos/', json=payload, headers={"Idempotency-Key": "abc123"})
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["preference_id"] == "pref-001"
    assert "init_point" in data

def test_idempotencia_reuse(monkeypatch):
    # First call creates record
    cursor = mock.Mock()
    cursor.lastrowid = 777
    cursor.fetchone.side_effect = [
        {"status_locacao": "AGUARDANDO_PAGAMENTO"},  # lock contrato
        {"id_pagamento": 777, "valor": "150.00", "forma_pagamento": "PIX"},  # existing record
    ]
    monkeypatch.setattr('database.transaction', lambda: mock.MagicMock(__enter__=lambda _: cursor, __exit__=lambda *a: None))
    # Mock SDK (won't be called on second request)
    mock_sdk = mock.Mock()
    mock_sdk.preference.return_value.create.return_value = {
        "status": 201,
        "response": {"id": "pref-002", "init_point": "url"},
    }
    monkeypatch.setattr('mercadopago.SDK', lambda token: mock_sdk)

    payload = {"id_locacao": 2, "valor": "200.00", "forma_pagamento": "PIX", "descricao": "Teste"}
    # first request
    resp1 = client.post('/api/pagamentos/', json=payload, headers={"Idempotency-Key": "key123"})
    assert resp1.status_code == 201
    # second request with same key
    resp2 = client.post('/api/pagamentos/', json=payload, headers={"Idempotency-Key": "key123"})
    assert resp2.status_code == 200
    data2 = resp2.get_json()
    assert data2["id_pagamento"] == 777

def test_webhook_valid_signature(monkeypatch):
    secret = "a" * 32
    payload = {"id": 555, "status": "approved", "transaction_amount": "150.00", "currency_id": "BRL"}
    body_bytes = json.dumps(payload).encode()
    signature = hmac.new(secret.encode(), body_bytes, hashlib.sha256).hexdigest()
    # Mock DB transaction to return a pending payment
    cursor = mock.Mock()
    cursor.fetchone.side_effect = [
        {"status_locacao": "AGUARDANDO_PAGAMENTO"},  # get_locked (unused here)
        {"id_pagamento": 555, "status": "PENDENTE", "valor": 150.00},
    ]
    monkeypatch.setattr('database.transaction', lambda: mock.MagicMock(__enter__=lambda _: cursor, __exit__=lambda *a: None))
    resp = client.post('/api/pagamentos/webhook', data=json.dumps(payload), headers={"Content-Type": "application/json", "X-Payment-Signature": signature})
    assert resp.status_code == 200
    assert b"confirmado" in resp.data.lower()

def test_webhook_invalid_signature(monkeypatch):
    payload = {"id": 555, "status": "approved", "transaction_amount": "150.00", "currency_id": "BRL"}
    # No valid signature header
    resp = client.post('/api/pagamentos/webhook', data=json.dumps(payload), headers={"Content-Type": "application/json", "X-Payment-Signature": "invalid"})
    assert resp.status_code == 401
