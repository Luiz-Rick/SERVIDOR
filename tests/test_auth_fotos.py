import unittest
from io import BytesIO
from unittest.mock import patch

from routes.jwt_auth import criar_token_upload_cadastro
from tests import app


class FotoTests(unittest.TestCase):
    def setUp(self):
        with app.app_context():
            self.headers = {
                "Authorization": "Bearer " + criar_token_upload_cadastro(41)
            }
        self.auth = patch(
            "routes.jwt_auth.fetch_one",
            return_value={"status": "PENDENTE", "versao_token": 0},
        )
        self.auth.start()
        self.addCleanup(self.auth.stop)

    def test_exige_tres_fotos(self):
        self.assertEqual(
            app.test_client()
            .post("/auth/fotos/41", headers=self.headers, data={})
            .status_code,
            400,
        )

    def test_nao_envia_para_outro_cliente(self):
        self.assertEqual(
            app.test_client().post("/auth/fotos/42", headers=self.headers).status_code,
            403,
        )

    def test_imagem_invalida_nao_grava(self):
        with patch("routes.fotos_cadastro.save_file") as save:
            response = app.test_client().post(
                "/auth/fotos/41",
                headers=self.headers,
                data={
                    field: (BytesIO(b"invalid"), "image.jpg")
                    for field in ("foto_frente_cnh", "foto_verso_cnh", "foto_rosto")
                },
            )
            self.assertEqual(response.status_code, 400)
            save.assert_not_called()
