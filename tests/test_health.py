import unittest
from unittest.mock import patch

from tests import app
from production_schema import REQUIRED_VERSIONS


class HealthCheckTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    @patch(
        "app.fetch_one",
        side_effect=[
            {"health": 1},
            {"total": len(REQUIRED_VERSIONS)},
        ],
    )
    def test_health_check_validates_database(self, fetch_one_mock):
        resposta = self.client.get("/api/status")

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json, {"status": "ok", "database": "ok"})
        self.assertEqual(fetch_one_mock.call_count, 2)

    def test_schema_sem_migracao_nao_fica_pronto(self):
        for result in (None, {"total": 0}, {"total": 1}, {"total": 2}):
            with self.subTest(result=result):
                with patch("app.fetch_one", side_effect=[{"health": 1}, result]):
                    self.assertEqual(self.client.get("/api/status").status_code, 503)

    @patch("app.fetch_one", side_effect=RuntimeError("database unavailable"))
    def test_health_check_reports_database_failure(self, _fetch_one_mock):
        resposta = self.client.get("/api/status")

        self.assertEqual(resposta.status_code, 503)
        self.assertEqual(resposta.json["database"], "unavailable")


if __name__ == "__main__":
    unittest.main()
