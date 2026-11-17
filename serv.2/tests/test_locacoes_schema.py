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
            "routes.anuncios_motos.fetch_all",
            side_effect=pymysql.ProgrammingError(1146, "secret_schema.table_missing"),
        ):
            response = app.test_client().get("/catalogo-motos")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret_schema", response.text)
