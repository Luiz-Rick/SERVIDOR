import unittest
from unittest.mock import patch

from app import app


class IaTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_chat_valida_pergunta_e_nao_exige_operacao(self):
        with patch("routes.ia.responder", return_value="Há motos e planos disponíveis.") as responder:
            response = self.client.post("/ia/chat", json={"pergunta": "Quais motos existem?"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["escopo"], "informativo")
        self.assertEqual(response.json["resposta"], "Há motos e planos disponíveis.")
        responder.assert_called_once_with("Quais motos existem?")

    def test_chat_nao_expoe_erro_do_provedor(self):
        with patch("routes.ia.responder", side_effect=RuntimeError("segredo")):
            response = self.client.post("/ia/chat", json={"pergunta": "oi"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json, {"error": "Assistente temporariamente indisponível."})

    def test_chat_rejeita_pergunta_grande(self):
        response = self.client.post("/ia/chat", json={"pergunta": "x" * 2001})
        self.assertEqual(response.status_code, 400)

