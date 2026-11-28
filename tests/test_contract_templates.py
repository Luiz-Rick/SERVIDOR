import re
import sys
import unittest
from io import BytesIO
from pathlib import Path

from flask import Flask
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.documento_contrato import (
    LEGACY_VERSION,
    VERSION,
    append_signature_receipt,
    logo_data_uri,
    make_pdf,
    render,
)


def clauses(source):
    return [
        re.sub(r"<[^>]+>", "", paragraph).strip()
        for paragraph in re.findall(
            r"<p>(\d{1,2}\.\d+\.[\s\S]*?)</p>", source
        )
    ]


class ContractTemplateTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(ROOT / "templates"))
        self.base = {
            "emitente": {
                "canal_privacidade": "privacidade@locaja.test",
                "contato_privacidade": "Encarregado",
                "foro": "São Paulo",
            },
            "contrato": {"codigo_contrato": "LEGADO-1"},
            "documento_id": "a" * 32,
            "locatario_nome": "Cliente Teste",
            "quadro": [],
            "condicoes": {},
            "versao": LEGACY_VERSION,
        }

    def test_clausulas_da_v1_foram_preservadas_literalmente(self):
        legacy = (ROOT / "templates/contratos/locacao_v1.html").read_text("utf-8")
        current = (ROOT / "templates/contratos/locacao_v2.html").read_text("utf-8")
        self.assertEqual(clauses(legacy), clauses(current))
        self.assertEqual(len(clauses(legacy)), 42)

    def test_versao_legada_continua_na_v1(self):
        with self.app.app_context():
            html = render(self.base)
        self.assertIn("Contrato LEGADO-1", html)
        self.assertNotIn('class="form-section"', html)

    def test_v2_renderiza_dados_logo_e_pdf(self):
        dash = {
            "nome": "Cliente Teste", "cpf": "—", "rg": "—",
            "cnh_numero": "—", "cnh_categoria": "—", "cnh_data_emissao": "—",
            "cnh_validade": "—", "data_nascimento": "—",
            "endereco_logradouro": "—", "endereco_bairro": "—",
            "endereco_cep": "—", "endereco_cidade": "—",
            "endereco_estado": "—", "email": "—", "celular": "—",
            "telefone": "—", "profissao": "—", "estado_civil": "—",
            "condutor_adicional_nome": None,
        }
        vehicle = {
            "marca": "LocaJá", "modelo": "Teste", "ano_modelo": "2026",
            "cor": "verde", "placa": "ABC1D23", "chassi": "CHASSI123",
            "renavam": "RENAVAM1", "km_retirada": "42",
            "nivel_combustivel_retirada": "—",
            "data_ultima_revisao": "01/11/2026",
            "data_proxima_revisao": "01/12/2026",
            "acessorios_entregues": "1x Capacete",
        }
        rental = {
            "data_retirada": "24/11/2026", "hora_retirada": "10:30",
            "data_devolucao_prevista": "25/11/2026",
            "hora_devolucao_prevista": "10:30", "local_retirada": "—",
            "local_devolucao": "—", "quantidade_diarias": 1,
            "valor_diaria": "R$ 100,00", "modalidade_protecao": "Total",
            "franquia_km": "Livre", "valor_caucao": "R$ 500,00",
            "valor_total": "R$ 100,00", "valor_total_extenso": "—",
            "forma_pagamento": "PIX",
        }
        issuer = {
            **self.base["emitente"], "nome_fantasia": "LocaJá",
            "razao_social": "Locadora", "cnpj": "1", "endereco": "Rua A",
            "telefone_sac": "1", "logo_url": logo_data_uri(),
        }
        snapshot = {
            **self.base, "versao": VERSION, "emitente": issuer,
            "contrato": {"codigo_contrato": "V2-1", "data_emissao": "24/11/2026 10:00"},
            "locatario": dash, "veiculo": vehicle, "locacao": rental,
        }
        with self.app.app_context():
            html = render(snapshot)
        self.assertIn("data:image/png;base64,", html)
        for value in ("CHASSI123", "10:30", "01/12/2026", "1x Capacete"):
            self.assertIn(value, html)

        pdf = PdfReader(BytesIO(make_pdf(html)))
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        self.assertIn("CHASSI123", text)
        self.assertIn("Assinatura Eletrônica e Evidências", text)
        self.assertTrue(any("/XObject" in page["/Resources"] for page in pdf.pages))

        original = make_pdf(html)
        signed = append_signature_receipt(
            original,
            None,
            "<h2>Recibo de assinatura eletrônica</h2><p>Cliente: Cliente Teste</p>",
        )
        original_reader = PdfReader(BytesIO(original))
        signed_reader = PdfReader(BytesIO(signed))
        self.assertGreater(len(signed_reader.pages), len(original_reader.pages))
        for index, page in enumerate(original_reader.pages):
            self.assertEqual(
                page.get_contents().get_data(),
                signed_reader.pages[index].get_contents().get_data(),
            )


if __name__ == "__main__":
    unittest.main()
