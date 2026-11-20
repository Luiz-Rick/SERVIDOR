import unittest
from unittest.mock import patch

from routes.autenticacao import (
    _configuracao_recuperacao,
    _enviar_email_recuperacao,
    _hash_token_recuperacao_conta,
)
from tests import app


class RecuperacaoTests(unittest.TestCase):
    def test_codigo_vinculado_ao_email(self):
        with app.app_context():
            self.assertNotEqual(
                _hash_token_recuperacao_conta("a@example.com", "012345"),
                _hash_token_recuperacao_conta("b@example.com", "012345"),
            )

    def test_validacao_exige_conta_e_codigo(self):
        for payload in (
            {"token": "012345"},
            {"email": "a@example.com", "token": "abc123"},
        ):
            self.assertEqual(
                app.test_client()
                .post("/auth/recuperacao/validar", json=payload)
                .status_code,
                400,
            )

    def test_smtp_aliases_e_tls(self):
        with (
            app.app_context(),
            patch.dict(
                "os.environ",
                {
                    "SERVIDOR_DE_EMAIL": "smtp.example.test",
                    "USUARIO_DE_EMAIL": "sender@example.test",
                    "SENHA_DE_EMAIL": "fake-secret",
                    "REMETENTE_DE_EMAIL": "sender@example.test",
                    "MAIL_PORT": "587",
                    "MAIL_USE_TLS": "true",
                    "MAIL_USE_SSL": "false",
                },
                clear=True,
            ),
        ):
            config = _configuracao_recuperacao()
            self.assertEqual(config["mail_server"], "smtp.example.test")
            with patch("routes.autenticacao.smtplib.SMTP") as smtp:
                _enviar_email_recuperacao("a@example.test", "012345", config)
            smtp.return_value.__enter__.return_value.starttls.assert_called_once()
            message = (
                smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
            )
            self.assertIn("012345", message.get_content())

    def test_smtp_incompleto_diagnostico_seguro(self):
        with app.app_context(), patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(_configuracao_recuperacao())
