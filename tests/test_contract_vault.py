import base64
import json
import os
import secrets
import unittest
from unittest.mock import patch

from config import ConfigurationError
from services.cofre_contratos import seal, signed_manifest, unseal, verify_manifest


class ContractVaultTests(unittest.TestCase):
    def test_cifra_tem_nonce_unico_e_vinculo_ao_registro(self):
        env = {
            "CONTRATOS_CHAVE_ATIVA": "v1",
            "CONTRATOS_CHAVES_JSON": json.dumps(
                {"v1": base64.b64encode(secrets.token_bytes(32)).decode()}
            ),
        }
        with patch.dict(os.environ, env):
            first, second = seal("a", "foto", b"image"), seal("a", "foto", b"image")
            self.assertNotEqual(first, second)
            self.assertEqual(unseal("a", "foto", first), b"image")
            for record, purpose in (("b", "foto"), ("a", "pdf")):
                with self.assertRaises(ConfigurationError):
                    unseal(record, purpose, first)

    def test_falta_de_chave_nao_usa_segredo_jwt(self):
        with patch.dict(
            os.environ,
            {
                "CONTRATOS_CHAVES_JSON": "{}",
                "CONTRATOS_CHAVE_ATIVA": "ausente",
                "JWT_SECRET_KEY": "x" * 64,
            },
        ):
            with self.assertRaises(ConfigurationError):
                seal("a", "foto", b"image")

    def test_assinatura_detecta_alteracao_das_evidencias(self):
        with patch.dict(
            os.environ,
            {
                "CONTRATOS_ASSINATURA_KID": "v1",
                "CONTRATOS_ASSINATURA_CHAVE": base64.b64encode(
                    secrets.token_bytes(32)
                ).decode(),
            },
        ):
            value = signed_manifest({"id": "exemplo", "sha256_pdf": "a" * 64})
            self.assertTrue(verify_manifest(value))
            value["dados"]["sha256_pdf"] = "b" * 64
            self.assertFalse(verify_manifest(value))
