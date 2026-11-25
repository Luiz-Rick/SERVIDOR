from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch

from routes.autenticacao import (
    _configuracao_recuperacao,
    _enviar_email_recuperacao,
    _enviar_email_recuperacao_smtp,
    _hash_token_recuperacao_conta,
    SMTPDeliveryError,
)
from services.email_provider import EmailProviderError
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

    def test_smtp_aliases_continuam_para_outros_emails(self):
        with app.app_context(), patch.dict(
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
        ):
            config = _configuracao_recuperacao()
            self.assertEqual(config["mail_server"], "smtp.example.test")

    def test_smtp_incompleto_diagnostico_seguro(self):
        with app.app_context(), patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(_configuracao_recuperacao())

    def test_falha_resend_registra_status_sem_dados_sensiveis(self):
        cursor = Mock()
        cursor.fetchone.side_effect = [
            {"id": 7, "status": "ATIVO"},
            {"total": 0},
        ]

        @contextmanager
        def fake_transaction():
            yield cursor

        with (
            patch(
                "routes.autenticacao.get_resend_config",
                return_value={"api_key": "fake-api-key", "from_email": "sender@example.test"},
            ),
            patch("routes.autenticacao._configuracao_recuperacao", return_value=None),
            patch("routes.autenticacao._chave_jwt"),
            patch("routes.autenticacao.transaction", fake_transaction),
            patch(
                "routes.autenticacao._enviar_email_recuperacao",
                side_effect=EmailProviderError(
                    "http_response",
                    "HTTPError",
                    http_status=422,
                ),
            ),
            patch("routes.autenticacao.execute_query"),
            patch.object(app.logger, "error") as log_error,
        ):
            response = app.test_client().post(
                "/auth/recuperacao",
                json={"email": "private-address@example.test"},
            )

        self.assertEqual(response.status_code, 200)
        log_error.assert_called_once()
        logged = " ".join(str(value) for value in log_error.call_args.args)
        self.assertIn("HTTPError", logged)
        self.assertIn("http_response", logged)
        self.assertIn("422", logged)
        self.assertNotIn("private-address@example.test", logged)

    def test_falha_resend_usa_fallback_smtp(self):
        cursor = Mock()
        cursor.fetchone.side_effect = [
            {"id": 7, "status": "ATIVO"},
            {"total": 0},
        ]

        @contextmanager
        def fake_transaction():
            yield cursor

        with (
            patch(
                "routes.autenticacao.get_resend_config",
                return_value={"api_key": "fake-api-key", "from_email": "sender@example.test"},
            ),
            patch(
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"mail_server": "smtp.example.test"},
            ),
            patch("routes.autenticacao._chave_jwt"),
            patch("routes.autenticacao.transaction", fake_transaction),
            patch(
                "routes.autenticacao._enviar_email_recuperacao",
                side_effect=EmailProviderError(
                    "http_response", "HTTPError", http_status=403
                ),
            ),
            patch("routes.autenticacao._enviar_email_recuperacao_smtp") as send_smtp,
            patch("routes.autenticacao.execute_query") as invalidate,
        ):
            response = app.test_client().post(
                "/auth/recuperacao",
                json={"email": "private-address@example.test"},
            )

        self.assertEqual(response.status_code, 200)
        send_smtp.assert_called_once()
        invalidate.assert_not_called()

    def test_falha_smtp_informa_etapa_sem_expor_configuracao(self):
        config = {
            "mail_server": "smtp.example.test",
            "mail_port": 587,
            "mail_username": "sender@example.test",
            "mail_password": "private-password",
            "mail_sender": "sender@example.test",
            "mail_use_tls": True,
            "mail_use_ssl": False,
        }
        with patch("routes.autenticacao.smtplib.SMTP", side_effect=OSError("private")):
            with self.assertRaises(SMTPDeliveryError) as caught:
                _enviar_email_recuperacao_smtp(
                    "cliente@example.test", "012345", config
                )

        self.assertEqual(caught.exception.phase, "connect")
        self.assertEqual(caught.exception.exception_type, "OSError")
        self.assertNotIn("private-password", str(caught.exception))
