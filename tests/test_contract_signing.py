"""Assinatura com MySQL real, cofre, PDF, autorização, análise e outbox."""

import base64
import json
import os
import secrets
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch

from PIL import Image
from pypdf import PdfReader
from werkzeug.security import generate_password_hash

from api import utcnow
from database import execute_query, fetch_one
from services.cofre_contratos import unseal, verify_manifest
from tests import app
from tests import test_mysql_integration as fixture

COMPANY = {
    name: "Informação contratual conferida"
    for name in (
        "razao_social",
        "cnpj",
        "endereco",
        "representante",
        "cpf_representante",
        "atendimento",
        "emergencia",
        "canal_privacidade",
        "contato_privacidade",
        "foro",
        "aviso_privacidade",
        "prazo_retencao",
    )
}
COMPANY.update(
    razao_social="Locadora Teste",
    cnpj="12345678000190",
    cpf_representante="11144477735",
)
CONDITIONS = {
    name: "Condição verificada pela equipe"
    for name in (
        "vistoria",
        "protecao",
        "cancelamento",
        "limite_territorial",
        "quilometragem",
        "combustivel",
    )
}
MAIL = {
    "mail_server": "smtp.example.test",
    "mail_port": 587,
    "mail_username": "test",
    "mail_password": "fixture",
    "mail_sender": "contato@example.test",
    "mail_use_tls": True,
    "mail_use_ssl": False,
}


@unittest.skipUnless(
    os.getenv("LOCAJA_MYSQL_TESTS") == "1", "Requer runner MySQL isolado"
)
class ContractSigningTests(unittest.TestCase):
    new_customer = fixture.MySQLIntegrationTests.new_customer
    new_employee = fixture.MySQLIntegrationTests.new_employee
    headers = fixture.MySQLIntegrationTests.headers
    call = fixture.MySQLIntegrationTests.call
    fleet = fixture.MySQLIntegrationTests.fleet
    payload = fixture.MySQLIntegrationTests.payload
    reserve = fixture.MySQLIntegrationTests.reserve
    confirmed_payment = fixture.MySQLIntegrationTests.confirmed_payment
    webhook = fixture.MySQLIntegrationTests.webhook

    @classmethod
    def setUpClass(cls):
        cls.password_hash = generate_password_hash("F0rte!Senha2026")

    def setUp(self):
        fixture.MySQLIntegrationTests.setUp(self)
        keys = {
            "CONTRATOS_CHAVES_JSON": json.dumps(
                {"test": base64.b64encode(secrets.token_bytes(32)).decode()}
            ),
            "CONTRATOS_CHAVE_ATIVA": "test",
            "CONTRATOS_ASSINATURA_KID": "sign-test",
            "CONTRATOS_ASSINATURA_CHAVE": base64.b64encode(
                secrets.token_bytes(32)
            ).decode(),
        }
        p = patch.dict(os.environ, keys)
        p.start()
        self.addCleanup(p.stop)
        config = patch.dict(app.config, {"CONTRATOS_EXIGIR_ASSINATURA": True})
        config.start()
        self.addCleanup(config.stop)
        self.call("put", "/contratos/configuracao", COMPANY)

    def document(self, started=False):
        self.rental = self.reserve()
        if started:
            execute_query(
                "UPDATE locacao SET data_hora_inicio=DATE_SUB(UTC_TIMESTAMP(),INTERVAL 5 MINUTE) WHERE id_locacao=%s",
                (self.rental["id_locacao"],),
            )
        execute_query(
            "UPDATE motocicleta SET renavam=%s,chassi=%s WHERE id_motocicleta=%s",
            (self.tag, f"CHASSI-{self.tag}", self.rental["id_motocicleta"]),
        )
        execute_query(
            """INSERT INTO manutencao
               (id_motocicleta,tipo_manutencao,descricao_servico,
                data_inicio_manutencao,data_conclusao_manutencao,
                quilometragem_manutencao,status_manutencao)
               VALUES (%s,'REVISAO','Revisão concluída','2026-11-01 09:00:00',
                       '2026-11-01 10:00:00',90,'CONCLUIDA')""",
            (self.rental["id_motocicleta"],),
        )
        execute_query(
            """INSERT INTO manutencao
               (id_motocicleta,tipo_manutencao,descricao_servico,
                data_inicio_manutencao,quilometragem_manutencao,status_manutencao)
               VALUES (%s,'REVISAO','Próxima revisão','2099-12-01 09:00:00',
                       1000,'AGENDADA')""",
            (self.rental["id_motocicleta"],),
        )
        self.call(
            "put",
            f"/contratos/locacoes/{self.rental['id_locacao']}/preparacao",
            {**CONDITIONS, "elegibilidade_conferida": True},
            self.staff_headers,
        )
        return self.call(
            "post",
            f"/contratos/locacoes/{self.rental['id_locacao']}/documento",
            {},
            self.customer_headers,
        )["documento"]

    def acceptance(self, doc):
        stream = BytesIO()
        Image.new("RGB", (320, 320), "#bc9876").save(stream, "JPEG")
        assinatura = BytesIO()
        Image.new("RGBA", (200, 80), (0, 0, 0, 255)).save(assinatura, "PNG")
        return {
            "sha256_documento": doc["sha256_documento"],
            "aceito": True,
            "senha": "F0rte!Senha2026",
            "foto_base64": base64.b64encode(stream.getvalue()).decode(),
            "assinatura_manuscrita_base64": base64.b64encode(assinatura.getvalue()).decode(),
            "localizacao": {
                "latitude": -7.12,
                "longitude": -34.88,
                "precisao_metros": 12.5,
                "capturada_em": utcnow().isoformat() + "Z",
            },
        }

    def signed(self):
        doc = self.document()
        signature = self.call(
            "post",
            f"/contratos/documentos/{doc['id_documento']}/assinar",
            self.acceptance(doc),
            self.customer_headers,
            202,
        )["assinatura"]
        self.call(
            "put",
            f"/contratos/assinaturas/{signature['id_assinatura']}/analise",
            {
                "aprovado": True,
                "comparacao_documento_confirmada": True,
                "motivo": "Identidade conferida com documento original",
            },
        )
        return doc, signature

    def test_dados_do_banco_e_snapshot_imutavel(self):
        doc = self.document()
        self.assertIn("Cliente Teste", doc["texto"])
        self.assertIn("Locadora Teste", doc["texto"])
        self.assertIn(str(self.rental["valor_base_locacao"]), doc["texto"])
        self.assertIn("01001000", doc["texto"])
        self.assertIn(f"CHASSI-{self.tag}", doc["texto"])
        self.assertIn("01/11/2026", doc["texto"])
        self.assertIn("01/12/2099", doc["texto"])
        self.assertNotIn(self.password_hash, doc["texto"])
        saved_row = fetch_one(
            "SELECT versao_template,documento_cifrado FROM contrato_documento WHERE id_documento=%s",
            (doc["id_documento"],),
        )
        self.assertEqual(saved_row["versao_template"], "2.0")
        saved = json.loads(
            unseal(doc["id_documento"], "documento", saved_row["documento_cifrado"])
        )
        self.assertIn("data:image/png;base64,", saved["html"])
        execute_query(
            "UPDATE cliente SET nome_cliente='Nome alterado depois' WHERE id_cliente=%s",
            (self.customer,),
        )
        again = self.call(
            "post",
            f"/contratos/locacoes/{self.rental['id_locacao']}/documento",
            {"nome": "forjado"},
            self.customer_headers,
        )["documento"]
        self.assertEqual(doc["texto"], again["texto"])
        self.assertEqual(doc["sha256_documento"], again["sha256_documento"])

    def test_falta_dado_real_bloqueia_emissao(self):
        rental = self.reserve()
        self.call(
            "post",
            f"/contratos/locacoes/{rental['id_locacao']}/documento",
            {},
            self.customer_headers,
            409,
        )
        self.call(
            "put",
            f"/contratos/locacoes/{rental['id_locacao']}/preparacao",
            CONDITIONS,
            self.staff_headers,
            400,
        )
        self.call("put", "/contratos/configuracao", COMPANY, self.customer_headers, 403)

    def test_senha_aceite_hash_e_titularidade(self):
        doc = self.document()
        route = f"/contratos/documentos/{doc['id_documento']}/assinar"
        data = self.acceptance(doc)
        self.call("post", route, {**data, "aceito": False}, self.customer_headers, 400)
        wrong_password = self.call(
            "post", route, {**data, "senha": "SenhaErrada"}, self.customer_headers, 422
        )
        self.assertEqual(
            wrong_password["error"], "Senha incorreta. Confira e tente novamente."
        )
        self.call("get", "/auth/sessao", None, self.customer_headers, 200)
        self.call(
            "post",
            route,
            {**data, "sha256_documento": "0" * 64},
            self.customer_headers,
            409,
        )
        self.call("post", route, data, self.other_headers, 404)
        self.call("post", route, data, self.staff_headers, 403)
        response = self.client.get(
            f"/contratos/documentos/{doc['id_documento']}/pdf",
            headers=self.other_headers,
        )
        self.assertEqual(response.status_code, 404)

    def test_assinatura_digitada_registra_nome_e_tipo(self):
        doc = self.document()
        self.assertEqual(doc["nome_assinante"], "Cliente Teste")
        route = f"/contratos/documentos/{doc['id_documento']}/assinar"
        data = self.acceptance(doc)
        self.call(
            "post",
            route,
            {**data, "tipo_assinatura": "DIGITADA", "nome_assinatura": "Maria123"},
            self.customer_headers,
            400,
        )
        self.call(
            "post",
            route,
            {**data, "tipo_assinatura": "DIGITADA", "nome_assinatura": "Maria da Silva"},
            self.customer_headers,
            422,
        )
        signature = self.call(
            "post",
            route,
            {**data, "tipo_assinatura": "DIGITADA", "nome_assinatura": "Cliente Teste"},
            self.customer_headers,
            202,
        )["assinatura"]
        row = fetch_one(
            "SELECT evidencia_cifrada FROM contrato_assinatura WHERE id_assinatura=%s",
            (signature["id_assinatura"],),
        )
        evidence = json.loads(
            unseal(signature["id_assinatura"], "evidencia", row["evidencia_cifrada"])
        )
        self.assertEqual(evidence["tipo_assinatura"], "DIGITADA")
        self.assertEqual(evidence["nome_assinatura"], "Cliente Teste")

    def test_documento_impresso_tem_linha_de_assinatura_fisica(self):
        doc = self.document()
        self.assertIn("Assinatura física do LOCATÁRIO/CONTRATANTE", doc["texto"])
        self.assertIn("____________________________________________________________", doc["texto"])
        self.assertIn("Cliente Teste", doc["texto"])
        response = self.client.get(
            f"/contratos/documentos/{doc['id_documento']}/pdf",
            headers=self.customer_headers,
        )
        self.assertEqual(response.status_code, 200)
        pdf_text = "\n".join(
            page.extract_text() or "" for page in PdfReader(BytesIO(response.data)).pages
        )
        self.assertIn("Assinatura física do LOCATÁRIO/CONTRATANTE", pdf_text)
        self.assertIn("________________", pdf_text)

    def test_foto_nao_e_aprovacao_e_acesso_e_restrito(self):
        doc = self.document()
        route = f"/contratos/documentos/{doc['id_documento']}/assinar"
        data = self.acceptance(doc)
        signature = self.call("post", route, data, self.customer_headers, 202)[
            "assinatura"
        ]
        self.assertEqual(signature["status"], "EM_ANALISE")
        self.assertEqual(
            self.call("post", route, data, self.customer_headers, 202)["assinatura"][
                "id_assinatura"
            ],
            signature["id_assinatura"],
        )
        row = fetch_one(
            "SELECT * FROM contrato_assinatura WHERE id_assinatura=%s",
            (signature["id_assinatura"],),
        )
        self.assertIsNone(row["pdf_cifrado"])
        self.assertNotIn(b"F0rte!Senha2026", row["evidencia_cifrada"])
        self.assertNotIn(b"\xff\xd8", row["foto_cifrada"])
        self.assertIsNone(
            fetch_one(
                "SELECT 1 FROM contrato_email WHERE id_assinatura=%s",
                (signature["id_assinatura"],),
            )
        )
        photo_route = f"/contratos/assinaturas/{signature['id_assinatura']}/foto"
        self.call(
            "post",
            photo_route,
            {"justificativa": "Verificar"},
            self.customer_headers,
            403,
        )
        self.call(
            "post", photo_route, {"justificativa": "Verificar"}, self.staff_headers, 403
        )
        self.call("post", photo_route, {}, status=400)
        image = self.client.post(
            photo_route,
            json={"justificativa": "Análise de identidade"},
            headers=self.admin_headers,
        )
        self.assertEqual(image.status_code, 200)
        self.assertIn("no-store", image.headers["Cache-Control"])
        self.assertTrue(image.data.startswith(b"\xff\xd8"))
        access = fetch_one(
            "SELECT * FROM contrato_acesso WHERE id_assinatura=%s AND acao='LER_FOTO'",
            (signature["id_assinatura"],),
        )
        self.assertEqual(access["id_usuario"], self.admin)

    def test_pdf_manifesto_e_validacao_publica_sem_dados_pessoais(self):
        doc, signature = self.signed()
        pdf = self.client.get(
            f"/contratos/documentos/{doc['id_documento']}/pdf?assinado=true",
            headers=self.customer_headers,
        )
        self.assertEqual(pdf.status_code, 200)
        self.assertIn("no-store", pdf.headers["Cache-Control"])
        reader = PdfReader(BytesIO(pdf.data))
        content = "\n".join(page.extract_text() for page in reader.pages)
        for expected in (
            "Cliente Teste",
            "01001000",
            "-7.12",
            "UTC",
            "Recibo",
            doc["sha256_documento"],
        ):
            self.assertIn(expected, content)
        self.assertNotIn("Ainda não assinado", content)
        self.assertNotIn(self.password_hash, content)
        raw = self.client.get(
            f"/contratos/documentos/{doc['id_documento']}/manifesto",
            headers=self.customer_headers,
        )
        receipt = json.loads(raw.data)
        self.assertTrue(verify_manifest(receipt))
        from scripts.verificar_contrato import verify

        public = self.client.get("/contratos/chaves-publicas").get_json()["chaves"]
        self.assertTrue(verify(pdf.data, receipt, public[receipt["dados"]["chave_id"]]))
        self.assertFalse(
            verify(
                pdf.data + b"adulterado", receipt, public[receipt["dados"]["chave_id"]]
            )
        )
        valid = self.call(
            "post",
            "/contratos/verificar",
            {
                "codigo": receipt["dados"]["codigo_validacao"],
                "sha256_pdf": receipt["dados"]["sha256_pdf"],
            },
        )
        self.assertEqual(valid, {"valido": True})
        self.assertEqual(
            self.call(
                "post",
                "/contratos/verificar",
                {
                    "codigo": "codigo-invalido",
                    "sha256_pdf": receipt["dados"]["sha256_pdf"],
                },
            ),
            {"valido": False},
        )
        receipt["dados"]["sha256_pdf"] = "0" * 64
        self.assertFalse(verify_manifest(receipt))
        self.call(
            "put",
            f"/contratos/assinaturas/{signature['id_assinatura']}/analise",
            {"aprovado": False, "motivo": "Tentar alterar assinatura concluída"},
            status=409,
        )

    def test_rejeicao_e_nova_captura_preservam_a_tentativa(self):
        doc = self.document()
        path = f"/contratos/documentos/{doc['id_documento']}/assinar"
        first = self.call(
            "post", path, self.acceptance(doc), self.customer_headers, 202
        )["assinatura"]
        self.call(
            "put",
            f"/contratos/assinaturas/{first['id_assinatura']}/analise",
            {"aprovado": True, "motivo": "Sem comparação"},
            status=400,
        )
        self.call(
            "put",
            f"/contratos/assinaturas/{first['id_assinatura']}/analise",
            {"aprovado": False, "motivo": "Imagem insuficiente"},
        )
        second = self.call(
            "post", path, self.acceptance(doc), self.customer_headers, 202
        )["assinatura"]
        self.assertNotEqual(first["id_assinatura"], second["id_assinatura"])
        self.assertEqual(
            fetch_one(
                "SELECT status FROM contrato_assinatura WHERE id_assinatura=%s",
                (first["id_assinatura"],),
            )["status"],
            "REJEITADA",
        )

    def test_retira_somente_com_assinatura_e_pagamento(self):
        doc = self.document(started=True)
        rental_id = self.rental["id_locacao"]
        self.call("put", f"/reservas/{rental_id}/aprovar", headers=self.staff_headers)
        path = f"/locacoes/{rental_id}/status"
        data = {"status": "EM_ANDAMENTO"}
        self.call("put", path, data, self.staff_headers, 409)
        sig = self.call(
            "post",
            f"/contratos/documentos/{doc['id_documento']}/assinar",
            self.acceptance(doc),
            self.customer_headers,
            202,
        )["assinatura"]
        self.call("put", path, data, self.staff_headers, 409)
        self.call(
            "put",
            f"/contratos/assinaturas/{sig['id_assinatura']}/analise",
            {
                "aprovado": True,
                "comparacao_documento_confirmada": True,
                "motivo": "Conferido",
            },
        )
        self.call("put", path, data, self.staff_headers, 409)
        _, event = self.confirmed_payment(self.rental)
        self.assertEqual(self.webhook(event).status_code, 200)
        self.call("put", path, data, self.staff_headers)

    def test_email_com_pdf_sem_foto_e_nova_tentativa(self):
        from services.envio_email_contrato import deliver_one

        doc, signature = self.signed()
        target = fetch_one(
            "SELECT id_email FROM contrato_email WHERE id_assinatura=%s",
            (signature["id_assinatura"],),
        )["id_email"]
        with (
            app.app_context(),
            patch(
                "services.envio_email_contrato._configuracao_recuperacao", return_value=MAIL
            ),
        ):
            with patch(
                "services.envio_email_contrato.smtplib.SMTP",
                side_effect=OSError("Falha SMTP de teste"),
            ):
                self.assertFalse(deliver_one(target))
            job = fetch_one(
                "SELECT * FROM contrato_email WHERE id_assinatura=%s",
                (signature["id_assinatura"],),
            )
            self.assertEqual(job["status"], "PENDENTE")
            execute_query(
                "UPDATE contrato_email SET proxima_tentativa=UTC_TIMESTAMP() WHERE id_email=%s",
                (job["id_email"],),
            )
            transport = MagicMock()
            with patch("services.envio_email_contrato.smtplib.SMTP", return_value=transport):
                self.assertTrue(deliver_one(target))
            message = transport.__enter__.return_value.send_message.call_args.args[0]
            self.assertEqual(
                {item.get_content_type() for item in message.iter_attachments()},
                {"application/pdf", "application/json"},
            )
            self.assertEqual(
                fetch_one(
                    "SELECT status FROM contrato_email WHERE id_email=%s",
                    (job["id_email"],),
                )["status"],
                "ENVIADO",
            )
            transport.__enter__.return_value.starttls.assert_called_once()

    def test_cifra_adulterada_nao_e_lida(self):
        doc, signature = self.signed()
        row = fetch_one(
            "SELECT foto_cifrada FROM contrato_assinatura WHERE id_assinatura=%s",
            (signature["id_assinatura"],),
        )
        from config import ConfigurationError

        with self.assertRaises(ConfigurationError):
            unseal("0" * 32, "foto", row["foto_cifrada"])
        execute_query(
            "UPDATE contrato_assinatura SET pdf_cifrado='alterado' WHERE id_assinatura=%s",
            (signature["id_assinatura"],),
        )
        self.assertEqual(
            self.client.get(
                f"/contratos/documentos/{doc['id_documento']}/pdf?assinado=true",
                headers=self.customer_headers,
            ).status_code,
            503,
        )

    def test_foto_e_localizacao_invalidas_nao_sao_persistidas(self):
        doc = self.document()
        data = self.acceptance(doc)
        route = f"/contratos/documentos/{doc['id_documento']}/assinar"
        self.call(
            "post",
            route,
            {**data, "foto_base64": "não é imagem"},
            self.customer_headers,
            400,
        )
        self.call(
            "post",
            route,
            {**data, "localizacao": {**data["localizacao"], "latitude": 200}},
            self.customer_headers,
            400,
        )
        self.assertIsNone(
            fetch_one(
                "SELECT 1 FROM contrato_assinatura WHERE id_documento=%s",
                (doc["id_documento"],),
            )
        )

    def test_locacao_alterada_nao_aproveita_aceite_anterior(self):
        doc = self.document()
        signature = self.call(
            "post",
            f"/contratos/documentos/{doc['id_documento']}/assinar",
            self.acceptance(doc),
            self.customer_headers,
            202,
        )["assinatura"]
        execute_query(
            "UPDATE locacao SET valor_base_locacao=valor_base_locacao+10 WHERE id_locacao=%s",
            (self.rental["id_locacao"],),
        )
        self.call(
            "put",
            f"/contratos/assinaturas/{signature['id_assinatura']}/analise",
            {
                "aprovado": True,
                "comparacao_documento_confirmada": True,
                "motivo": "Conferido",
            },
            status=409,
        )

    def test_assinatura_nao_pode_ser_transferida_para_outro_documento(self):
        original, signature = self.signed()
        self.tag = secrets.token_hex(5)
        other = self.document()
        execute_query(
            "UPDATE contrato_assinatura SET id_documento=%s WHERE id_assinatura=%s",
            (other["id_documento"], signature["id_assinatura"]),
        )
        response = self.client.get(
            f"/contratos/documentos/{other['id_documento']}/pdf?assinado=true",
            headers=self.customer_headers,
        )
        self.assertEqual(response.status_code, 409)

    def test_falha_ao_concluir_faz_rollback_da_assinatura_e_email(self):
        doc = self.document()
        signature = self.call(
            "post",
            f"/contratos/documentos/{doc['id_documento']}/assinar",
            self.acceptance(doc),
            self.customer_headers,
            202,
        )["assinatura"]
        with patch(
            "services.contratos.access",
            side_effect=RuntimeError("Falha após criação do job"),
        ):
            self.call(
                "put",
                f"/contratos/assinaturas/{signature['id_assinatura']}/analise",
                {
                    "aprovado": True,
                    "comparacao_documento_confirmada": True,
                    "motivo": "Conferido",
                },
                status=500,
            )
        self.assertEqual(
            fetch_one(
                "SELECT status FROM contrato_assinatura WHERE id_assinatura=%s",
                (signature["id_assinatura"],),
            )["status"],
            "EM_ANALISE",
        )
        self.assertIsNone(
            fetch_one(
                "SELECT 1 FROM contrato_email WHERE id_assinatura=%s",
                (signature["id_assinatura"],),
            )
        )

    def test_senha_limita_tentativas_por_conta_mesmo_trocando_ip(self):
        doc = self.document()
        data = {**self.acceptance(doc), "senha": "SenhaErrada"}
        with patch.dict(app.config, {"TEST_RATE_LIMIT": True}):
            for index in range(6):
                response = self.client.post(
                    f"/contratos/documentos/{doc['id_documento']}/assinar",
                    json=data,
                    headers=self.customer_headers,
                    environ_overrides={"REMOTE_ADDR": f"192.0.2.{index + 1}"},
                )
                self.assertEqual(response.status_code, 422 if index < 5 else 429)
