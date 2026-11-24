from contextlib import contextmanager
from smtplib import SMTPAuthenticationError
import unittest
from unittest.mock import Mock, patch

from routes.autenticacao import (
    SMTPDeliveryError,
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

    def test_smtp_conexao_registra_fase_errno_sem_mensagem_da_excecao(self):
        config = {
            "mail_server": "smtp.example.test",
            "mail_port": 587,
            "mail_username": "sender@example.test",
            "mail_password": "private-password",
            "mail_sender": "sender@example.test",
            "mail_use_tls": True,
            "mail_use_ssl": False,
        }
        with app.app_context(), patch(
            "routes.autenticacao.smtplib.SMTP",
            side_effect=OSError(101, "private-network-details"),
        ):
            with self.assertRaises(SMTPDeliveryError) as caught:
                _enviar_email_recuperacao(
                    "private-address@example.test", "012345", config
                )

        self.assertEqual(caught.exception.smtp_phase, "connect")
        self.assertEqual(caught.exception.smtp_exception_type, "OSError")
        self.assertEqual(caught.exception.errno, 101)
        self.assertIsNone(caught.exception.smtp_code)
        self.assertNotIn("private-network-details", str(caught.exception))

    def test_falha_smtp_registra_codigo_sem_dados_sensiveis(self):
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
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"configured": True},
            ),
            patch("routes.autenticacao._chave_jwt"),
            patch("routes.autenticacao.transaction", fake_transaction),
            patch(
                "routes.autenticacao._enviar_email_recuperacao",
                side_effect=SMTPDeliveryError(
                    "login",
                    SMTPAuthenticationError(
                        535, b"private-provider-response-and-secret"
                    ),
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
        self.assertIn("SMTPAuthenticationError", logged)
        self.assertIn("login", logged)
        self.assertIn("535", logged)
        self.assertEqual(log_error.call_args.args[1:5], (
            "SMTPAuthenticationError",
            "login",
            535,
            None,
        ))
        self.assertNotIn("private-provider-response-and-secret", logged)
        self.assertNotIn("private-address@example.test", logged)
