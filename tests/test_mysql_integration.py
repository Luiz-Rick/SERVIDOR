from api import utcnow

"""Queries reais contra esquema migrado. Só roda com LOCAJA_MYSQL_TESTS=1."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

import pymysql
from PIL import Image
from werkzeug.security import generate_password_hash

from database import execute_query, fetch_one, transaction
from routes.jwt_auth import criar_token_acesso, criar_token_upload_cadastro
from tests import app


@unittest.skipUnless(
    os.getenv("LOCAJA_MYSQL_TESTS") == "1",
    "MySQL isolado não solicitado; use scripts/run_mysql_tests.py",
)
class MySQLIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ["DB_NAME"].endswith("_test"):
            raise RuntimeError("Banco não é de teste.")
        cls.password_hash = generate_password_hash("F0rte!Senha2026")

    def setUp(self):
        self.client = app.test_client()
        self.tag = secrets.token_hex(5)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.old_folder = app.config.get("UPLOAD_FOLDER")
        app.config["UPLOAD_FOLDER"] = self.temp.name
        self.addCleanup(lambda: app.config.update(UPLOAD_FOLDER=self.old_folder))
        for target in (
            "routes.fotos_cadastro._agendar_email_cadastro",
            "routes.admin._agendar_email_aprovacao",
        ):
            p = patch(target)
            p.start()
            self.addCleanup(p.stop)
        self.customer = self.new_customer()
        self.other = self.new_customer()
        self.admin = self.new_employee("ADMINISTRADOR")
        self.staff = self.new_employee("FUNCIONARIO")
        self.admin_headers = self.headers(self.admin, "funcionario")
        self.staff_headers = self.headers(self.staff, "funcionario")
        self.customer_headers = self.headers(self.customer, "cliente")
        self.other_headers = self.headers(self.other, "cliente")

    def new_customer(self, status="APROVADO"):
        suffix = secrets.token_hex(8)
        digits = str(secrets.randbelow(90_000_000_000) + 10_000_000_000)
        return execute_query(
            """INSERT INTO cliente (nome_cliente,cpf,rg,cnh_numero,cnh_validade,cnh_categoria,
          data_nascimento,telefone,email,senha_hash,cep,logradouro,numero_endereco,cidade,uf,status_cliente)
          VALUES ('Cliente Teste',%s,'RG',%s,'2099-12-31','A','1990-01-01','11999999999',%s,%s,
          '01001000','Rua Teste','1','Sao Paulo','SP',%s)""",
            (digits, digits, suffix + "@example.test", self.password_hash, status),
        )

    def new_employee(self, perfil):
        return execute_query(
            """INSERT INTO funcionario (nome_funcionario,cpf,email,senha_hash,perfil,nivel_acesso_admin)
          VALUES ('Equipe Teste',%s,%s,%s,%s,%s)""",
            (
                str(secrets.randbelow(90_000_000_000) + 10_000_000_000),
                secrets.token_hex(8) + "@example.test",
                self.password_hash,
                perfil,
                "TOTAL" if perfil == "ADMINISTRADOR" else "NENHUM",
            ),
        )

    def headers(self, id, tipo="cliente", upload=False):
        with app.app_context():
            token = (
                criar_token_upload_cadastro(id)
                if upload
                else criar_token_acesso(id, tipo)
            )
        return {"Authorization": "Bearer " + token}

    def call(self, method, path, data=None, headers=None, status=200):
        kwargs = {"headers": headers or self.admin_headers}
        if data is not None:
            kwargs["json"] = data
        response = getattr(self.client, method)(path, **kwargs)
        self.assertEqual(response.status_code, status, (path, response.text))
        return response.get_json()

    def fleet(self):
        m = self.call(
            "post",
            "/modelos",
            {
                "marca": "Marca",
                "modelo": self.tag,
                "categoria": "Urbana",
                "cilindrada": "160cc",
                "ano_modelo": 2030,
                "valor_diaria": "79.90",
            },
            status=201,
        )["id_modelo"]
        moto = self.call(
            "post",
            "/motocicletas",
            {
                "id_modelo": m,
                "placa": self.tag,
                "ano_fabricacao": 2030,
                "valor_diaria_padrao": "79.90",
                "valor_franquia_padrao": "500.00",
                "quilometragem_atual": "100.0",
            },
            status=201,
        )["id_motocicleta"]
        self.anuncio = {
            "id": self.tag,
            "nome": self.tag,
            "categoria": "Urbana",
            "cilindrada": "160cc",
            "cambio": "Manual",
            "consumo": "40 km/l",
            "precoDia": "79.90",
            "imagem": "assets/images/cg160.jpg",
            "anoFabricacao": 2030,
            "descricao": "Moto revisada",
            "indicacao": "Uso urbano",
            "id_modelo": m,
        }
        self.call("post", "/catalogo-motos", self.anuncio, status=201)
        return moto

    def payload(self, moto=None):
        start = utcnow() + timedelta(days=1)
        data = {
            "data_hora_inicio": start.isoformat(),
            "data_hora_devolucao_prevista": (start + timedelta(days=2)).isoformat(),
        }
        data["id_motocicleta" if moto else "id_anuncio"] = moto or self.tag
        return data

    def reserve(self):
        self.fleet()
        return self.call(
            "post", "/reservas", self.payload(), self.customer_headers, 201
        )["reserva"]

    def confirmed_payment(self, contract):
        payment = self.call(
            "post",
            "/pagamentos",
            {
                "id_locacao": contract["id_locacao"],
                "valor": contract["valor_base_locacao"],
                "forma_pagamento": "PIX",
                "chave_idempotencia": self.tag,
            },
            self.customer_headers,
            201,
        )
        event = {
            "id_pagamento": payment["id_pagamento"],
            "valor": contract["valor_base_locacao"],
            "moeda": "BRL",
            "status": "CONFIRMADO",
            "codigo_transacao": self.tag,
        }
        return payment, event

    def webhook(self, event):
        raw = json.dumps(event).encode()
        secret = "test-webhook-secret-at-least-32-bytes"
        with patch.dict(app.config, {"PAYMENTS_WEBHOOK_SECRET": secret}):
            return self.client.post(
                "/pagamentos/webhook",
                data=raw,
                content_type="application/json",
                headers={
                    "X-Payment-Signature": hmac.new(
                        secret.encode(), raw, hashlib.sha256
                    ).hexdigest()
                },
            )

    def running_contract(self):
        contract = self.reserve()
        id = contract["id_locacao"]
        self.call("put", f"/reservas/{id}/aprovar", headers=self.staff_headers)
        _, event = self.confirmed_payment(contract)
        self.assertEqual(self.webhook(event).status_code, 200)
        # Ajusta apenas o relógio da fixture para testar retirada/devolução sem esperar dias.
        execute_query(
            "UPDATE locacao SET data_hora_inicio=DATE_SUB(UTC_TIMESTAMP(),INTERVAL 5 MINUTE),data_hora_devolucao_prevista=DATE_ADD(UTC_TIMESTAMP(),INTERVAL 2 DAY) WHERE id_locacao=%s",
            (id,),
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": "EM_ANDAMENTO", "quilometragem_inicial": "100.0"},
            self.staff_headers,
        )
        return contract

    def test_01_cadastro_upload_aprovacao_login_perfil_edicao(self):
        base = str(secrets.randbelow(900_000_000) + 100_000_000)

        def cpf_digit(value):
            return (
                (sum(int(n) * (len(value) + 1 - i) for i, n in enumerate(value)) * 10)
                % 11
                % 10
            )

        digits = base + str(cpf_digit(base))
        digits += str(cpf_digit(digits))
        first = sum(int(n) * (9 - i) for i, n in enumerate(base)) % 11
        discount = 2 if first == 10 else 0
        first = 0 if first == 10 else first
        second = (
            sum(int(n) * (i + 1) for i, n in enumerate(base)) % 11 - discount
        ) % 11
        second = 0 if second == 10 else second
        cnh = base + str(first) + str(second)
        data = {
            "nome": "Nova Cliente",
            "cpf": digits,
            "rg": "RG",
            "data_nascimento": "1990-01-01",
            "telefone": "11999990000",
            "email": self.tag + "@example.test",
            "senha": "F0rte!Senha2026",
            "endereco": {
                "cep": "01001000",
                "logradouro": "Rua Teste",
                "numero": "2",
                "cidade": "Sao Paulo",
                "uf": "SP",
            },
            "registro_habilitacao": {
                "numero_registro": cnh,
                "categoria": "AB",
                "data_validade": "2099-12-31",
            },
        }
        result = self.call("post", "/auth/cadastro", data, status=201)
        id = result["id_cliente"]
        self.assertEqual(self.call("post", "/auth/cadastro", data)["id_cliente"], id)
        self.call(
            "post",
            "/auth/login",
            {"email": data["email"], "senha": data["senha"]},
            status=401,
        )
        self.call(
            "put", f"/admin/cadastros/{id}/status", {"status": "aprovado"}, status=409
        )
        image = BytesIO()
        Image.new("RGB", (4, 4), "white").save(image, "PNG")
        response = self.client.post(
            f"/auth/fotos/{id}",
            headers={"Authorization": "Bearer " + result["upload_token"]},
            data={
                key: (BytesIO(image.getvalue()), "image.png")
                for key in ("foto_frente_cnh", "foto_verso_cnh", "foto_rosto")
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        self.call("put", f"/admin/cadastros/{id}/status", {"status": "aprovado"})
        photo = self.client.get(
            f"/admin/cadastros/{id}/documentos/frente_cnh", headers=self.admin_headers
        )
        self.assertEqual(photo.status_code, 200)
        photo.close()
        login = self.call(
            "post", "/auth/login", {"email": data["email"], "senha": data["senha"]}
        )
        h = {"Authorization": "Bearer " + login["access_token"]}
        self.assertEqual(
            self.call("get", "/auth/me", headers=h)["nome"], "Nova Cliente"
        )
        self.call(
            "put",
            f"/clientes/{id}",
            {"nome": "Nome Atualizado", "endereco": {"cidade": "Campinas"}},
            h,
        )
        perfil = self.call("get", "/auth/me", headers=h)
        self.assertEqual(perfil["endereco"]["cidade"], "Campinas")
        self.assertEqual(perfil["nome"], "Nome Atualizado")
        self.assertEqual(
            self.call("get", f"/clientes/{id}", headers=h)[0]["registro_habilitacao"][
                "categoria"
            ],
            "AB",
        )

    def test_02_retomar_cadastro_pendente(self):
        id = self.new_customer("PENDENTE")
        address = fetch_one("SELECT email FROM cliente WHERE id_cliente=%s", (id,))[
            "email"
        ]
        result = self.call(
            "post",
            "/auth/cadastro/retomar",
            {"email": address, "senha": "F0rte!Senha2026"},
        )
        self.assertEqual(result["id_cliente"], id)
        h = {"Authorization": "Bearer " + result["upload_token"]}
        self.call("get", "/locacoes", headers=h, status=403)

    def test_03_recuperacao_consume_token_e_revoga_jwt(self):
        address = fetch_one(
            "SELECT email FROM cliente WHERE id_cliente=%s", (self.customer,)
        )["email"]
        with (
            patch(
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"configured": True},
            ),
            patch("routes.autenticacao._enviar_email_recuperacao") as send,
        ):
            self.call("post", "/auth/recuperacao", {"email": address})
            code = send.call_args.args[1]
        data = {"email": address, "token": code}
        self.call("post", "/auth/recuperacao/validar", data)
        self.call(
            "post",
            "/auth/recuperacao/validar",
            {"email": "other@example.test", "token": code},
            status=400,
        )
        self.call(
            "post",
            "/auth/recuperacao/confirmar",
            {**data, "nova_senha": "NovaSenha!4567"},
        )
        self.call(
            "post",
            "/auth/recuperacao/confirmar",
            {**data, "nova_senha": "OutraSenha!7890"},
            status=400,
        )
        self.call("get", "/auth/me", headers=self.customer_headers, status=401)
        self.call(
            "post",
            "/auth/login",
            {"email": address, "senha": "F0rte!Senha2026"},
            status=401,
        )
        self.call("post", "/auth/login", {"email": address, "senha": "NovaSenha!4567"})

    def test_04_alteracao_senha_revoga_acesso(self):
        self.call(
            "post",
            "/auth/senha",
            {"senha_atual": "F0rte!Senha2026", "nova_senha": "NovaSenha!4567"},
            self.customer_headers,
        )
        self.call("get", "/auth/me", headers=self.customer_headers, status=401)

    def test_05_logout_revoga_token(self):
        self.call("post", "/auth/logout", headers=self.customer_headers)
        self.call("get", "/auth/me", headers=self.customer_headers, status=401)

    def test_06_bloqueio_e_permissoes(self):
        for path in (
            "/funcionarios",
            "/manutencoes",
            "/motocicletas",
            "/admin/dashboard",
        ):
            self.call("get", path, headers=self.customer_headers, status=403)
        self.call("get", "/admin/dashboard", headers=self.staff_headers, status=403)
        execute_query(
            "UPDATE cliente SET status_cliente='BLOQUEADO' WHERE id_cliente=%s",
            (self.customer,),
        )
        self.call("get", "/auth/me", headers=self.customer_headers, status=401)

    def test_07_modelo_moto_catalogo_e_galeria(self):
        id = self.fleet()
        self.assertEqual(
            self.call("get", f"/motocicletas/{id}", headers=self.staff_headers)[
                "modelo"
            ],
            self.tag,
        )
        response = self.call("get", "/modelos")
        self.assertTrue(any(m["modelo"] == self.tag for m in response))
        image = BytesIO()
        Image.new("RGB", (2, 2)).save(image, "JPEG")
        self.anuncio["fotos"] = [base64.b64encode(image.getvalue()).decode()]
        self.call("post", "/catalogo-motos", self.anuncio, status=201)
        anuncios = self.call("get", "/catalogo-motos")["anuncios"]
        self.assertEqual(
            next(m for m in anuncios if m["id"] == self.tag)["fotos"],
            self.anuncio["fotos"],
        )

    def test_08_reserva_calcula_e_ignora_preco_forjado(self):
        self.fleet()
        payload = {
            **self.payload(),
            "valor_diaria": "0.01",
            "valor_total_previsto": "0.01",
            "quantidade_diarias": 1,
        }
        result = self.call("post", "/reservas", payload, self.customer_headers, 201)[
            "reserva"
        ]
        self.assertEqual(result["valor_base_locacao"], "159.80")
        self.assertEqual(result["quantidade_diarias"], 2)
        self.assertEqual(result["id_cliente"], self.customer)

    def test_09_conflito_e_intervalo_adjacente(self):
        moto = self.fleet()
        p = self.payload(moto)
        self.call("post", "/reservas", p, self.customer_headers, 201)
        self.call("post", "/reservas", p, self.other_headers, 409)
        future = datetime.fromisoformat(p["data_hora_devolucao_prevista"])
        self.call(
            "post",
            "/reservas",
            {
                **p,
                "data_hora_inicio": future.isoformat(),
                "data_hora_devolucao_prevista": (
                    future + timedelta(days=1)
                ).isoformat(),
            },
            self.other_headers,
            201,
        )

    def test_10_reservas_concorrentes_mesma_unidade(self):
        moto = self.fleet()
        p = self.payload(moto)
        barrier = threading.Barrier(2)

        def reserve(headers):
            with app.test_client() as client:
                barrier.wait(timeout=5)
                return client.post("/reservas", json=p, headers=headers).status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(reserve, [self.customer_headers, self.other_headers])
            )
        self.assertEqual(sorted(results), [201, 409])

    def test_11_cliente_nao_consulta_ou_cancela_contrato_alheio(self):
        c = self.reserve()
        id = c["id_locacao"]
        self.call("get", f"/locacoes/{id}", headers=self.other_headers, status=404)
        self.call(
            "put", f"/reservas/{id}/cancelar", headers=self.other_headers, status=404
        )
        self.assertFalse(
            any(
                x["id_locacao"] == id
                for x in self.call("get", "/locacoes", headers=self.other_headers)[
                    "locacoes"
                ]
            )
        )

    def test_12_conversao_reserva_contrato_sem_duplicacao(self):
        c = self.reserve()
        id = c["id_locacao"]
        result = self.call("post", "/locacoes", {"id_reserva": id}, self.staff_headers)
        self.assertEqual(result["locacao"]["id_locacao"], id)
        self.assertEqual(result["locacao"]["status_locacao"], "RESERVA_CONFIRMADA")
        self.call(
            "post", "/locacoes", {"id_reserva": id}, self.staff_headers, status=409
        )

    def test_13_cancelamento_libera_periodo(self):
        c = self.reserve()
        self.call(
            "put",
            f"/reservas/{c['id_locacao']}/cancelar",
            headers=self.customer_headers,
        )
        self.call("post", "/reservas", self.payload(), self.other_headers, 201)

    def test_14_pagamento_idempotente_e_sem_aprovacao_automatica(self):
        c = self.reserve()
        p = {
            "id_locacao": c["id_locacao"],
            "valor": "100.00",
            "forma_pagamento": "PIX",
            "chave_idempotencia": self.tag,
            "status": "CONFIRMADO",
        }
        a = self.call("post", "/pagamentos", p, self.customer_headers, 201)
        b = self.call("post", "/pagamentos", p, self.customer_headers)
        self.assertEqual(a["id_pagamento"], b["id_pagamento"])
        self.assertEqual(b["pagamento"]["status"], "PENDENTE")
        self.call(
            "post", "/pagamentos", {**p, "valor": "99.99"}, self.customer_headers, 409
        )
        self.call(
            "post",
            "/pagamentos",
            {**p, "chave_idempotencia": "second", "valor": "60.00"},
            self.customer_headers,
            409,
        )

    def test_15_webhook_assinatura_valor_e_replay(self):
        c = self.reserve()
        _, event = self.confirmed_payment(c)
        self.assertEqual(
            self.client.post("/pagamentos/webhook", json=event).status_code, 503
        )
        self.assertEqual(self.webhook({**event, "valor": "0.01"}).status_code, 409)
        self.assertEqual(self.webhook(event).status_code, 200)
        self.assertEqual(self.webhook(event).status_code, 200)
        self.call(
            "put",
            f"/reservas/{c['id_locacao']}/cancelar",
            headers=self.customer_headers,
            status=409,
        )

    def test_16_fluxo_retirada_sinistro_devolucao_conclusao(self):
        c = self.running_contract()
        id = c["id_locacao"]
        self.call(
            "post",
            "/sinistros",
            {
                "id_locacao": id,
                "tipo_sinistro": "AVARIA",
                "descricao": "Relato do cliente",
            },
            self.customer_headers,
            201,
        )
        self.call(
            "post",
            "/devolucoes",
            {"id_locacao": id, "quilometragem_final": "90"},
            self.staff_headers,
            409,
        )
        self.call(
            "post",
            "/devolucoes",
            {"id_locacao": id, "quilometragem_final": "130.0"},
            self.staff_headers,
            201,
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": "FINALIZADA"},
            self.staff_headers,
        )
        moto = fetch_one(
            "SELECT * FROM motocicleta WHERE id_motocicleta=%s", (c["id_motocicleta"],)
        )
        self.assertEqual(moto["status_motocicleta"], "DISPONIVEL")
        self.assertEqual(moto["quilometragem_atual"], Decimal("130.0"))
        self.assertTrue(
            self.call("get", "/devolucoes", headers=self.customer_headers)["devolucoes"]
        )

    def test_17_manutencao_fluxo_e_bloqueio_reserva(self):
        moto = self.fleet()
        result = self.call(
            "post",
            "/manutencoes",
            {
                "id_motocicleta": moto,
                "tipo_manutencao": "REVISAO",
                "descricao": "Troca de óleo",
                "data_inicio": utcnow().isoformat(),
                "quilometragem": "100",
                "valor": "25.90",
            },
            self.staff_headers,
            201,
        )
        self.call("post", "/reservas", self.payload(moto), self.customer_headers, 409)
        id = result["id_manutencao"]
        self.call(
            "put",
            f"/manutencoes/{id}/status",
            {"status": "EM_ANDAMENTO"},
            self.staff_headers,
        )
        self.call(
            "put",
            f"/manutencoes/{id}/status",
            {
                "status": "CONCLUIDA",
                "data_conclusao_manutencao": utcnow().isoformat(),
            },
            self.staff_headers,
        )
        self.call("post", "/reservas", self.payload(moto), self.customer_headers, 201)

    def test_18_rollback_sql_real_e_integridade(self):
        before = fetch_one(
            "SELECT telefone FROM cliente WHERE id_cliente=%s", (self.customer,)
        )["telefone"]
        with self.assertRaises(pymysql.IntegrityError):
            with transaction() as cur:
                cur.execute(
                    "UPDATE cliente SET telefone='changed' WHERE id_cliente=%s",
                    (self.customer,),
                )
                cur.execute(
                    "INSERT INTO pagamento (id_locacao,valor,forma_pagamento,chave_idempotencia) VALUES (2147483647,1,'PIX','orphan')"
                )
        after = fetch_one(
            "SELECT telefone FROM cliente WHERE id_cliente=%s", (self.customer,)
        )["telefone"]
        self.assertEqual(before, after)

    def test_19_erro_real_unicidade_moto_nao_expoe_sql(self):
        moto = self.fleet()
        model = fetch_one(
            "SELECT id_modelo FROM motocicleta WHERE id_motocicleta=%s", (moto,)
        )["id_modelo"]
        response = self.client.post(
            "/motocicletas",
            json={"id_modelo": model, "placa": self.tag, "ano_fabricacao": 2030},
            headers=self.admin_headers,
        )
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("INSERT", response.text)

    def test_20_rate_limit_compartilhado_no_banco(self):
        with patch.dict(app.config, {"TEST_RATE_LIMIT": True}):
            for n in range(11):
                r = self.client.post(
                    "/auth/login",
                    json={"email": self.tag + "@none.test", "senha": "wrong"},
                    environ_overrides={"REMOTE_ADDR": self.tag},
                )
            self.assertEqual(r.status_code, 429)

    def test_21_migracao_reexecutavel_preserva_dados(self):
        from config import get_db_config
        from migrate import migrate

        conn = pymysql.connect(
            **get_db_config(), cursorclass=pymysql.cursors.DictCursor
        )
        try:
            migrate(conn)
        finally:
            conn.close()
        self.assertIsNotNone(
            fetch_one(
                "SELECT id_cliente FROM cliente WHERE id_cliente=%s", (self.customer,)
            )
        )

    def test_22_funcionarios_hash_nao_e_exposto(self):
        data = {
            "nome": "Novo Funcionario",
            "cpf": "52998224725",
            "email": self.tag + "@staff.test",
            "senha": "F0rt3!Equipe2026",
        }
        id = self.call("post", "/funcionarios", data, status=201)["id_funcionario"]
        self.assertNotIn("senha_hash", self.call("get", f"/funcionarios/{id}"))
        self.call("get", "/funcionarios", headers=self.staff_headers, status=403)

    def test_23_dashboard_fila_e_inativacao_preservam_historico(self):
        antes = fetch_one(
            """SELECT
                 COUNT(CASE WHEN status_motocicleta <> 'INATIVA' THEN 1 END) AS total,
                 COUNT(CASE WHEN status_motocicleta = 'DISPONIVEL' THEN 1 END) AS disponiveis,
                 COUNT(CASE WHEN status_motocicleta = 'RESERVADA' THEN 1 END) AS reservadas,
                 COUNT(CASE WHEN status_motocicleta = 'LOCADA' THEN 1 END) AS locadas
               FROM motocicleta"""
        )
        self.fleet()
        dashboard = self.call("get", "/admin/dashboard")
        self.assertEqual(
            dashboard["motos_cadastradas"], (antes["total"] or 0) + 1
        )
        self.assertEqual(
            dashboard["motos_disponiveis"], (antes["disponiveis"] or 0) + 1
        )
        self.assertEqual(dashboard["motos_reservadas"], antes["reservadas"] or 0)
        self.assertEqual(dashboard["motos_locadas"], antes["locadas"] or 0)
        pending = self.new_customer("PENDENTE")
        self.assertTrue(
            any(
                row["id"] == pending
                for row in self.call("get", "/admin/cadastros")["cadastros"]
            )
        )
        self.call("delete", f"/clientes/{self.customer}", headers=self.customer_headers)
        self.assertIsNotNone(
            fetch_one(
                "SELECT id_cliente FROM cliente WHERE id_cliente=%s", (self.customer,)
            )
        )
        self.call("get", "/auth/me", headers=self.customer_headers, status=401)

    def test_24_remover_anuncio_fixo_e_idempotente(self):
        id = "static-" + self.tag
        self.call("delete", "/catalogo-motos/" + id)
        self.call("delete", "/catalogo-motos/" + id)
        self.assertFalse(
            next(
                row
                for row in self.call("get", "/catalogo-motos")["anuncios"]
                if row["id"] == id
            )["ativo"]
        )

    def test_25_disponibilidade_publica_nao_expoe_placas(self):
        self.fleet()
        from urllib.parse import urlencode

        query = urlencode(self.payload())
        result = self.client.get(f"/catalogo-motos/{self.tag}/disponibilidade?" + query)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json, {"disponiveis": 1})
        anuncio = next(
            row
            for row in self.call("get", "/catalogo-motos")["anuncios"]
            if row["id"] == self.tag
        )
        self.assertEqual(anuncio["quantidadeTotal"], 1)
        self.assertEqual(anuncio["quantidadeDisponivel"], 1)
        self.call("post", "/reservas", self.payload(), self.customer_headers, 201)
        self.assertEqual(
            self.client.get(
                f"/catalogo-motos/{self.tag}/disponibilidade?" + query
            ).json,
            {"disponiveis": 0},
        )
        anuncio = next(
            row
            for row in self.call("get", "/catalogo-motos")["anuncios"]
            if row["id"] == self.tag
        )
        self.assertEqual(anuncio["quantidadeDisponivel"], 0)
        self.assertEqual(anuncio["quantidadeReservada"], 1)

    def test_26_falha_apos_insert_reserva_faz_rollback_completo(self):
        moto = self.fleet()
        with patch(
            "services.locacao.audit", side_effect=RuntimeError("forced-after-insert")
        ):
            self.call("post", "/reservas", self.payload(), self.customer_headers, 500)
        self.assertEqual(
            fetch_one(
                "SELECT COUNT(*) AS n FROM locacao WHERE id_motocicleta=%s", (moto,)
            )["n"],
            0,
        )
        self.assertEqual(
            fetch_one(
                "SELECT status_motocicleta AS status FROM motocicleta WHERE id_motocicleta=%s",
                (moto,),
            )["status"],
            "DISPONIVEL",
        )

    def test_27_cnh_invalidada_impede_reserva(self):
        self.fleet()
        execute_query(
            "UPDATE cliente SET cnh_validade='2000-01-01' WHERE id_cliente=%s",
            (self.customer,),
        )
        self.call("post", "/reservas", self.payload(), self.customer_headers, 409)

    def test_28_retirada_sem_pagamento_e_status_malformado(self):
        c = self.reserve()
        id = c["id_locacao"]
        self.call("put", f"/reservas/{id}/aprovar", headers=self.staff_headers)
        execute_query(
            "UPDATE locacao SET data_hora_inicio=DATE_SUB(UTC_TIMESTAMP(),INTERVAL 5 MINUTE) WHERE id_locacao=%s",
            (id,),
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": "EM_ANDAMENTO"},
            self.staff_headers,
            409,
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": ["FINALIZADA"]},
            self.staff_headers,
            400,
        )

    def test_29_codigo_recuperacao_bloqueia_apos_cinco_erros_na_conta(self):
        address = fetch_one(
            "SELECT email FROM cliente WHERE id_cliente=%s", (self.customer,)
        )["email"]
        with (
            patch(
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"configured": True},
            ),
            patch("routes.autenticacao._enviar_email_recuperacao") as send,
        ):
            self.call("post", "/auth/recuperacao", {"email": address})
            code = send.call_args.args[1]
        invalid = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.call(
                "post",
                "/auth/recuperacao/validar",
                {"email": address, "token": invalid},
                status=400,
            )
        self.call(
            "post",
            "/auth/recuperacao/confirmar",
            {"email": address, "token": code, "nova_senha": "R3def!nirSenha2026"},
            status=400,
        )

    def test_30_recuperacao_funcionario_e_falha_smtp(self):
        address = fetch_one(
            "SELECT email FROM funcionario WHERE id_funcionario=%s", (self.staff,)
        )["email"]
        with (
            patch(
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"configured": True},
            ),
            patch("routes.autenticacao._enviar_email_recuperacao") as send,
        ):
            self.call("post", "/auth/recuperacao", {"email": address})
            code = send.call_args.args[1]
        self.call(
            "post",
            "/auth/recuperacao/confirmar",
            {"email": address, "token": code, "nova_senha": "R3def!nirSenha2026"},
        )
        self.call("get", "/motocicletas", headers=self.staff_headers, status=401)
        with (
            patch(
                "routes.autenticacao._configuracao_recuperacao",
                return_value={"configured": True},
            ),
            patch(
                "routes.autenticacao._enviar_email_recuperacao", side_effect=RuntimeError("SMTP")
            ),
        ):
            self.call("post", "/auth/recuperacao", {"email": address})
        self.assertEqual(
            fetch_one(
                "SELECT COUNT(*) AS n FROM token_recuperacao WHERE id_funcionario=%s AND utilizado_em IS NULL",
                (self.staff,),
            )["n"],
            0,
        )

    def test_31_manutencao_recusa_unidade_reservada_e_cancelamento_libera(self):
        c = self.reserve()
        data = {
            "id_motocicleta": c["id_motocicleta"],
            "tipo_manutencao": "PREVENTIVA",
            "descricao": "Revisão",
            "data_inicio": utcnow().isoformat(),
            "quilometragem": "100",
        }
        self.call("post", "/manutencoes", data, self.staff_headers, 409)
        self.call(
            "put",
            f"/reservas/{c['id_locacao']}/cancelar",
            headers=self.customer_headers,
        )
        id = self.call("post", "/manutencoes", data, self.staff_headers, 201)[
            "id_manutencao"
        ]
        self.call(
            "put",
            f"/manutencoes/{id}/status",
            {"status": "CANCELADA"},
            self.staff_headers,
        )
        self.call("post", "/reservas", self.payload(), self.customer_headers, 201)

    def test_32_encargo_documentado_exige_quitacao_antes_finalizar(self):
        c = self.running_contract()
        id = c["id_locacao"]
        self.call(
            "post",
            "/devolucoes",
            {"id_locacao": id, "quilometragem_final": "150", "valor_avarias": "10.50"},
            self.staff_headers,
            400,
        )
        self.call(
            "post",
            "/devolucoes",
            {
                "id_locacao": id,
                "quilometragem_final": "150",
                "valor_avarias": "10.50",
                "observacoes": "Retrovisor avariado",
            },
            self.staff_headers,
            201,
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": "FINALIZADA"},
            self.staff_headers,
            409,
        )
        self.call(
            "put",
            f"/locacoes/{id}/status",
            {"status": "COM_PENDENCIA_FINANCEIRA"},
            self.staff_headers,
        )

    def test_33_historico_modelo_sem_vinculo_pode_ser_reconciliado(self):
        moto = self.fleet()
        model = fetch_one(
            "SELECT id_modelo FROM motocicleta WHERE id_motocicleta=%s", (moto,)
        )["id_modelo"]
        execute_query(
            "UPDATE motocicleta SET id_modelo=NULL WHERE id_motocicleta=%s", (moto,)
        )
        self.call("put", f"/motocicletas/{moto}/modelo", {"id_modelo": model})
        self.assertEqual(
            fetch_one(
                "SELECT id_modelo FROM motocicleta WHERE id_motocicleta=%s", (moto,)
            )["id_modelo"],
            model,
        )

    def test_34_sinistro_e_pagamento_respeitam_titularidade(self):
        c = self.running_contract()
        id = c["id_locacao"]
        self.call(
            "post",
            "/sinistros",
            {"id_locacao": id, "tipo_sinistro": "AVARIA", "descricao": "Teste"},
            self.other_headers,
            404,
        )
        self.call(
            "post",
            "/pagamentos",
            {
                "id_locacao": id,
                "valor": "1.00",
                "forma_pagamento": "PIX",
                "chave_idempotencia": "not-owner",
            },
            self.other_headers,
            404,
        )
        self.call(
            "post",
            "/sinistros",
            {
                "id_locacao": id,
                "tipo_sinistro": "AVARIA",
                "descricao": "Teste",
                "valor_prejuizo": "1.00",
            },
            self.customer_headers,
            403,
        )

    def test_35_locacao_direta_e_sessoes_da_conta(self):
        self.call("get", "/api/status")
        moto = self.fleet()
        data = {**self.payload(moto), "id_cliente": self.customer}
        result = self.call("post", "/locacoes", data, self.staff_headers, 201)[
            "locacao"
        ]
        self.assertEqual(result["id_cliente"], self.customer)
        self.call("post", "/locacoes", data, self.customer_headers, 403)
        self.assertEqual(
            len(
                self.call("get", "/auth/sessoes", headers=self.customer_headers)[
                    "sessoes"
                ]
            ),
            1,
        )

    def test_35a_usuario_vendedor_legado_nao_pode_entrar(self):
        row = fetch_one(
            "SELECT email FROM funcionario WHERE id_funcionario=%s", (self.staff,)
        )
        execute_query(
            "UPDATE funcionario SET cargo='Vendedor' WHERE id_funcionario=%s",
            (self.staff,),
        )
        self.call(
            "post",
            "/auth/login",
            {"email": row["email"], "senha": "F0rte!Senha2026"},
            status=401,
        )
        self.call("get", "/funcionarios/frota", headers=self.staff_headers, status=401)

    def test_35b_frota_multiplas_unidades_paginacao_edicao(self):
        self.fleet()
        base = {
            "id_anuncio": self.tag,
            "marca": "Marca",
            "modelo": self.tag,
            "ano_fabricacao": 2030,
            "valor_franquia_padrao": "500.00",
        }
        primeira = {**base, "placa": "X" + self.tag[:9], "renavam": self.tag + "01"}
        segunda = {**base, "placa": "Y" + self.tag[:9], "renavam": self.tag + "02"}
        a = self.call("post", "/admin/frota", primeira, status=201)["id_motocicleta"]
        b = self.call("post", "/admin/frota", segunda, status=201)["id_motocicleta"]
        self.call("post", "/admin/frota", {**segunda, "placa": "Z" + self.tag[:9]}, status=409)
        pagina = self.call("get", "/admin/frota?limite=1&deslocamento=0")["motos"]
        self.assertEqual([item["id_motocicleta"] for item in pagina], [b])
        pagina = self.call("get", "/admin/frota?limite=1&deslocamento=1")["motos"]
        self.assertEqual([item["id_motocicleta"] for item in pagina], [a])
        self.call("get", "/admin/frota?limite=501", status=400)
        self.call("patch", f"/admin/frota/{a}", {"cor": "Azul", "ano_fabricacao": 2031})
        self.assertEqual(fetch_one("SELECT cor FROM motocicleta WHERE id_motocicleta=%s", (a,))["cor"], "Azul")
        self.call("patch", f"/admin/frota/{a}", {"status_motocicleta": "INATIVA"}, status=400)

        self.call("post", "/reservas", self.payload(a), self.customer_headers, 201)
        self.call("patch", f"/admin/frota/{a}", {"cor": "Verde"}, status=409)

    def test_36_migracao_em_base_consolidada_preserva_registro_preexistente(self):
        from config import get_db_config
        from migrate import BASE, migrate, statements

        config = get_db_config()
        config.pop("database")
        connection = pymysql.connect(**config, cursorclass=pymysql.cursors.DictCursor)
        # Nome gerado aqui, sem input externo; esse banco só contém esta fixture.
        schema = "locaja_migration_" + secrets.token_hex(6) + "_test"
        created = False
        try:
            with connection.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE `{schema}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
                created = True
                connection.select_db(schema)
                statements(cur, (BASE / "loca_ja.sql").read_text(encoding="utf-8"))
                cur.execute(
                    """INSERT INTO cliente (nome_cliente,cpf,rg,data_nascimento,telefone,email,senha_hash,
                  cep,logradouro,numero_endereco,cidade,uf,status_cliente) VALUES
                  ('Histórico preservado','12345678909','RG','1990-01-01','11999999999',
                   'historico@example.test',%s,'01001000','Rua','1','Cidade','SP','ATIVO')""",
                    (self.password_hash,),
                )
                original_id = cur.lastrowid
                connection.commit()
            migrate(connection)
            migrate(connection)
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT nome_cliente,cpf,versao_token,cnh_categoria FROM cliente WHERE id_cliente=%s",
                    (original_id,),
                )
                self.assertEqual(
                    cur.fetchone(),
                    {
                        "nome_cliente": "Histórico preservado",
                        "cpf": "12345678909",
                        "versao_token": 0,
                        "cnh_categoria": None,
                    },
                )
        finally:
            if created:
                with connection.cursor() as cur:
                    cur.execute(f"DROP DATABASE `{schema}`")
            connection.close()
