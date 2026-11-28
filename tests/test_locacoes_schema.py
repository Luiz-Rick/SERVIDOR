import unittest
from decimal import Decimal
from unittest.mock import patch

from api import utcnow
from services.locacao import period
from tests import app


class LocacaoContractTests(unittest.TestCase):
    def test_decimal_e_data_tem_transporte_estavel(self):
        from datetime import datetime

        self.assertEqual(
            app.json.loads(
                app.json.dumps(
                    {"valor": Decimal("123.45"), "data": datetime(2030, 1, 1)}
                )
            ),
            {"valor": "123.45", "data": "2030-01-01T00:00:00"},
        )

    def test_periodo_rejeita_passado_inversao_e_mais_de_90_dias(self):
        from datetime import timedelta

        from api import ApiError

        future = utcnow() + timedelta(days=1)
        for start, end in [
            (future, future),
            (future, future - timedelta(days=1)),
            (future, future + timedelta(days=91)),
            (future - timedelta(days=2), future),
        ]:
            with self.assertRaises(ApiError):
                period(
                    {
                        "data_hora_inicio": start.isoformat(),
                        "data_hora_devolucao_prevista": end.isoformat(),
                    }
                )

    def test_erro_sql_nao_expoe_informacoes_internas(self):
        import pymysql

        with patch(
            "routes.anuncios_motos.transaction",
            side_effect=pymysql.ProgrammingError(1146, "secret_schema.table_missing"),
        ):
            response = app.test_client().get("/catalogo-motos")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret_schema", response.text)

    def test_catalogo_preserva_ordem_e_dados_completos(self):
        def anuncio(id, nome):
            return {
                "id_anuncio": id, "nome": nome, "categoria": "Urbana",
                "cilindrada": "160cc", "cambio": "Manual", "consumo": "40km/l",
                "preco_dia": Decimal("79.90"), "imagem": "moto.jpg",
                "ano_fabricacao": 2026, "descricao": "Descricao completa",
                "indicacao": "Cidade", "destaque": None,
                "disponivel_para_aluguel": 1, "ativo": 1,
                "id_modelo": None, "fotos_json": "[]",
            }

        with patch("routes.anuncios_motos.transaction") as tx:
            cursor = tx.return_value.__enter__.return_value
            cursor.fetchall.side_effect = (
                [{"id_anuncio": "b"}, {"id_anuncio": "a"}],
                [anuncio("a", "Zebra"), anuncio("b", "Alfa")],
            )
            response = app.test_client().get("/catalogo-motos")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json["anuncios"]], ["b", "a"]
        )
        self.assertEqual(
            response.json["anuncios"][0]["descricao"], "Descricao completa"
        )
        self.assertEqual(response.json["anuncios"][0]["quantidadeTotal"], 0)
        self.assertEqual(response.json["anuncios"][0]["quantidadeDisponivel"], 0)
