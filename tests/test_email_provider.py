import json
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from services.email_provider import (
    EmailProviderConfigurationError,
    EmailProviderError,
    get_resend_config,
    send_email,
)


class ResendEmailProviderTests(unittest.TestCase):
    def test_config_usa_variaveis_de_ambiente_sem_expor_segredos(self):
        with patch.dict(
            "os.environ",
            {
                "RESEND_API_KEY": "re_test_fake_key",
                "RESEND_FROM_EMAIL": "Loca Ja <no-reply@example.test>",
                "RESEND_REPLY_TO": "locaja.contato@gmail.com",
            },
            clear=True,
        ):
            config = get_resend_config()

        self.assertEqual(config["api_key"], "re_test_fake_key")
        self.assertEqual(config["from_email"], "Loca Ja <no-reply@example.test>")
        self.assertEqual(config["reply_to"], "locaja.contato@gmail.com")

    def test_envia_json_por_https_com_timeout(self):
        response = MagicMock()
        response.status = 200
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        config = {
            "api_key": "re_test_fake_key",
            "from_email": "Loca Ja <no-reply@example.test>",
            "reply_to": "locaja.contato@gmail.com",
        }

        with patch("services.email_provider.urlopen", return_value=response) as http:
            send_email(
                config,
                recipient="cliente@example.test",
                subject="Recuperação de senha",
                text="Código de teste",
            )

        request = http.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.resend.com/emails")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer re_test_fake_key")
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["from"], "Loca Ja <no-reply@example.test>")
        self.assertEqual(payload["to"], ["cliente@example.test"])
        self.assertEqual(payload["subject"], "Recuperação de senha")
        self.assertEqual(payload["text"], "Código de teste")
        self.assertEqual(payload["reply_to"], "locaja.contato@gmail.com")
        self.assertEqual(http.call_args.kwargs["timeout"], 10)

    def test_http_error_preserva_status_sem_corpo_da_resposta(self):
        provider_response = b"private-response-content"
        error = HTTPError(
            "https://api.resend.com/emails",
            422,
            provider_response.decode(),
            hdrs=None,
            fp=None,
        )
        config = {"api_key": "re_test_fake_key", "from_email": "sender@example.test"}

        with patch("services.email_provider.urlopen", side_effect=error):
            with self.assertRaises(EmailProviderError) as caught:
                send_email(config, "cliente@example.test", "Assunto", "Mensagem")

        self.assertEqual(caught.exception.http_status, 422)
        self.assertEqual(caught.exception.phase, "http_response")
        self.assertNotIn(provider_response.decode(), str(caught.exception))

    def test_http_error_classifica_nome_sem_mensagem(self):
        provider_response = json.dumps(
            {
                "name": "validation_error",
                "message": "private-domain-or-recipient-details",
            }
        ).encode("utf-8")
        error = HTTPError(
            "https://api.resend.com/emails",
            403,
            "Forbidden",
            hdrs=None,
            fp=BytesIO(provider_response),
        )
        config = {"api_key": "re_test_fake_key", "from_email": "sender@example.test"}

        with patch("services.email_provider.urlopen", side_effect=error):
            with self.assertRaises(EmailProviderError) as caught:
                send_email(config, "cliente@example.test", "Assunto", "Mensagem")

        self.assertEqual(caught.exception.provider_error, "validation_error")
        self.assertNotIn("private-domain-or-recipient-details", str(caught.exception))

    def test_network_error_registra_errno_sem_detalhes_sensiveis(self):
        config = {"api_key": "re_test_fake_key", "from_email": "sender@example.test"}
        reason = OSError(101, "private-network-details")

        with patch(
            "services.email_provider.urlopen",
            side_effect=URLError(reason),
        ):
            with self.assertRaises(EmailProviderError) as caught:
                send_email(config, "cliente@example.test", "Assunto", "Mensagem")

        self.assertEqual(caught.exception.phase, "request")
        self.assertEqual(caught.exception.exception_type, "OSError")
        self.assertEqual(caught.exception.errno, 101)
        self.assertNotIn("private-network-details", str(caught.exception))

    def test_config_incompleta_falha_sem_mostrar_valores(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(EmailProviderConfigurationError) as caught:
                get_resend_config()

        self.assertNotIn("re_test_fake_key", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
