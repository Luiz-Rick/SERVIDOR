import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import jwt

from api import ApiError, day, instant, integer, money, password
from database import execute_query, transaction
from routes.jwt_auth import criar_token_acesso, criar_token_upload_cadastro
from tests import app


class ValidationTests(unittest.TestCase):
    def test_senha_forte_exigida_para_funcionarios(self):
        for value in ("12345678", "SenhaTeste123", "admin123", "123456789012"):
            with self.subTest(value=value), self.assertRaises(ApiError):
                password(value, strong=True, personal_values=("admin@example.test",))
        self.assertEqual(
            password("LocaJa@2026Segura", strong=True), "LocaJa@2026Segura"
        )

    def test_cpf_e_cnh_validam_verificadores(self):
        from api import documento

        self.assertEqual(documento("529.982.247-25", "CPF"), "52998224725")
        for kind, value in [("CPF", "12345678901"), ("CNH", "11111111111")]:
            with self.assertRaises(ApiError):
                documento(value, kind)

    def test_financeiro_rejeita_nan_expoente_negativo_precisao(self):
        for value in ("NaN", "Infinity", "-1", "0.001", True, {}, None, "100000000"):
            with self.subTest(value=value), self.assertRaises(ApiError):
                money(value)
        self.assertEqual(money("19.90"), Decimal("19.90"))

    def test_id_nao_aceita_booleano_string_zero(self):
        for value in (True, "1", 0, -1, 1.5):
            with self.subTest(value=value), self.assertRaises(ApiError):
                integer(value, "id")

    def test_datas_normalizam_utc_e_rejeitam_inexistentes(self):
        self.assertEqual(instant("2030-01-01T09:00:00-03:00", "inicio").hour, 12)
        with self.assertRaises(ApiError):
            day("2030-02-30", "data")

    def test_payloads_malformados_retornam_400(self):
        for path in ("/auth/login", "/auth/cadastro", "/auth/recuperacao"):
            for value in (["item"], 42, "string", {}):
                with self.subTest(path=path, value=value):
                    self.assertEqual(
                        app.test_client().post(path, json=value).status_code, 400
                    )

    def test_cadastro_sem_chave_nao_escreve(self):
        with (
            patch.dict(app.config, {"JWT_SECRET_KEY": None}),
            patch.dict("os.environ", {"JWT_SECRET_KEY": ""}),
            patch("routes.autenticacao.transaction") as tx,
        ):
            self.assertEqual(
                app.test_client().post("/auth/cadastro", json={}).status_code, 503
            )
            tx.assert_not_called()


class JWTTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        with app.app_context():
            self.token = criar_token_acesso(41, "cliente")
            self.upload = criar_token_upload_cadastro(41)

    def test_todas_operacoes_privadas_exigem_token(self):
        for path in (
            "/clientes",
            "/motocicletas",
            "/modelos",
            "/locacoes",
            "/reservas",
            "/pagamentos",
            "/devolucoes",
            "/manutencoes",
            "/sinistros",
            "/funcionarios",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)

    def test_upload_nao_acessa_rota_normal(self):
        with patch("routes.jwt_auth.fetch_one") as db:
            self.assertEqual(
                self.client.get(
                    "/locacoes", headers={"Authorization": "Bearer " + self.upload}
                ).status_code,
                403,
            )
            db.assert_not_called()

    def test_acesso_nao_pode_enviar_fotos(self):
        self.assertEqual(
            self.client.post(
                "/auth/fotos/41", headers={"Authorization": "Bearer " + self.token}
            ).status_code,
            403,
        )

    def test_usuario_bloqueado_ou_revogado_rejeitado(self):
        for row in (
            None,
            {"status": "BLOQUEADO", "versao_token": 0},
            {"status": "ATIVO", "versao_token": 1},
        ):
            with patch("routes.jwt_auth.fetch_one", return_value=row):
                self.assertEqual(
                    self.client.get(
                        "/locacoes", headers={"Authorization": "Bearer " + self.token}
                    ).status_code,
                    401,
                )

    def test_cliente_nao_pode_mudar_proprio_status(self):
        with patch(
            "routes.jwt_auth.fetch_one",
            return_value={"status": "APROVADO", "versao_token": 0},
        ):
            self.assertEqual(
                self.client.put(
                    "/clientes/41",
                    json={"status": "ATIVO"},
                    headers={"Authorization": "Bearer " + self.token},
                ).status_code,
                400,
            )

    def test_cliente_nao_pode_alterar_email_no_perfil(self):
        with (
            patch(
                "routes.jwt_auth.fetch_one",
                return_value={"status": "ATIVO", "versao_token": 0},
            ),
            patch("routes.clientes.fetch_one", return_value={"id_cliente": 41}),
            patch("routes.clientes.transaction") as tx,
        ):
            resposta = self.client.put(
                "/clientes/41",
                json={"email": "novo@example.test"},
                headers={"Authorization": "Bearer " + self.token},
            )
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("e-mail não pode ser alterado", resposta.json["error"])
        tx.assert_not_called()

    def test_cliente_nao_pode_ver_outro_cliente(self):
        with (
            patch(
                "routes.jwt_auth.fetch_one",
                return_value={"status": "ATIVO", "versao_token": 0},
            ),
            patch("routes.clientes.fetch_one") as query,
        ):
            self.assertEqual(
                self.client.get(
                    "/clientes/42", headers={"Authorization": "Bearer " + self.token}
                ).status_code,
                404,
            )
            query.assert_not_called()

    def test_claims_ausentes_nao_geram_500(self):
        with app.app_context():
            token = jwt.encode(
                {
                    "sub": "41",
                    "tipo_usuario": "cliente",
                    "iat": datetime.now(timezone.utc),
                    "exp": datetime.now(timezone.utc) + timedelta(hours=1),
                },
                app.config["JWT_SECRET_KEY"],
                algorithm="HS256",
            )
        self.assertEqual(
            self.client.get(
                "/locacoes", headers={"Authorization": "Bearer " + token}
            ).status_code,
            401,
        )


class PoolTests(unittest.TestCase):
    def test_transaction_rollback(self):
        conn = MagicMock()
        with patch("database.get_db_connection", return_value=conn):
            with self.assertRaises(RuntimeError):
                with transaction():
                    raise RuntimeError("forced")
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()
        conn.close.assert_called_once()

    def test_execute_query_rollback(self):
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value.execute.side_effect = (
            RuntimeError("forced")
        )
        with (
            patch("database.get_db_connection", return_value=conn),
            self.assertRaises(RuntimeError),
        ):
            execute_query("not SQL")
        conn.rollback.assert_called_once()
