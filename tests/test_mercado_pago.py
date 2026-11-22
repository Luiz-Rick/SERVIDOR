import os
import unittest
from unittest.mock import patch

from api import ApiError
from routes.pagamentos_mercado import (
    _forma_pagamento_interna,
    _status_interno,
    _validar_configuracao_checkout,
)


class MercadoPagoConfigTests(unittest.TestCase):
    def test_configuracao_incompleta_retorna_503(self):
        names = (
            "MERCADOPAGO_ACCESS_TOKEN",
            "MERCADOPAGO_WEBHOOK_SECRET",
            "MERCADOPAGO_SUCCESS_URL",
            "MERCADOPAGO_PENDING_URL",
            "MERCADOPAGO_FAILURE_URL",
            "MERCADOPAGO_NOTIFICATION_URL",
        )
        vazio = {name: "" for name in names}
        with patch.dict(os.environ, vazio, clear=False):
            with self.assertRaises(ApiError) as captured:
                _validar_configuracao_checkout()
        self.assertEqual(captured.exception.status, 503)

    def test_mapeamento_status_rejeita_desconhecido(self):
        self.assertEqual(_status_interno("approved"), "CONFIRMADO")
        self.assertEqual(_status_interno("in_process"), "PENDENTE")
        self.assertEqual(_status_interno("rejected"), "CANCELADO")
        self.assertIsNone(_status_interno("novo_status"))

    def test_mapeia_forma_real_informada_pelo_provedor(self):
        self.assertEqual(
            _forma_pagamento_interna({"payment_type_id": "credit_card"}),
            "CARTAO_CREDITO",
        )
        self.assertEqual(
            _forma_pagamento_interna({"payment_method_id": "pix"}), "PIX"
        )

