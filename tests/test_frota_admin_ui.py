import unittest
from contextlib import contextmanager
from unittest.mock import patch

from tests import app
from routes.jwt_auth import criar_token_acesso


class Cursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.lastrowid = 42
        self.queries = []

    def execute(self, sql, params=()):
        self.queries.append(sql)

    def fetchone(self):
        return next(self.rows)


class FrotaAdminUITests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        with app.app_context():
            self.token = criar_token_acesso(1, 'funcionario', 0)
        self.headers = {'Authorization': 'Bearer ' + self.token}
        self.identity = {'id': 1, 'status': 'ATIVO', 'versao_token': 0, 'perfil': 'ADMINISTRADOR'}

    def test_admin_gerencial_nao_cria_outro_administrador(self):
        cursor = Cursor([{'nivel_acesso_admin': 'GERENCIAL'}])
        @contextmanager
        def transaction():
            yield cursor
        with patch('routes.jwt_auth.fetch_one', return_value=self.identity), patch('routes.funcionarios.transaction', transaction):
            response = self.client.post(
                '/funcionarios',
                headers=self.headers,
                json={
                    'nome': 'Teste Admin',
                    'cpf': '52998224725',
                    'email': 'teste@example.com',
                    'senha': 'Senha!Teste123',
                    'perfil': 'ADMINISTRADOR',
                    'nivel_acesso_admin': 'TOTAL',
                },
            )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(any('INSERT INTO funcionario' in sql for sql in cursor.queries))

    def test_unidade_exige_anuncio_ativo(self):
        cursor = Cursor([None])
        @contextmanager
        def transaction():
            yield cursor
        with patch('routes.jwt_auth.fetch_one', return_value=self.identity), patch('routes.admin.transaction', transaction):
            response = self.client.post('/admin/frota', headers=self.headers, json={'id_anuncio':'inexistente','marca':'Honda','modelo':'CG','placa':'TESTE01','renavam':'123','ano_fabricacao':2025})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(any('INSERT INTO motocicleta' in sql for sql in cursor.queries))

    def test_cliente_nao_cadastra_unidades(self):
        with app.app_context():
            token = criar_token_acesso(2, 'cliente', 0)
        cliente = {'id': 2, 'status': 'ATIVO', 'versao_token': 0}
        with patch('routes.jwt_auth.fetch_one', return_value=cliente):
            response = self.client.post('/admin/frota', headers={'Authorization':'Bearer '+token}, json={})
        self.assertEqual(response.status_code, 403)

    def test_unidade_cria_modelo_e_vincula_anuncio(self):
        anuncio = {'ativo': 1, 'disponivel_para_aluguel': 1, 'id_modelo': None,
                   'ano_fabricacao': 2025, 'categoria': 'Urbana', 'cilindrada': '160cc', 'preco_dia': 79}
        cursor = Cursor([anuncio, None])
        @contextmanager
        def transaction():
            yield cursor
        with patch('routes.jwt_auth.fetch_one', return_value=self.identity), patch('routes.admin.transaction', transaction):
            response = self.client.post('/admin/frota', headers=self.headers, json={'id_anuncio':'cg-160','marca':'Honda','modelo':'CG','placa':'TESTE01','renavam':'123','ano_fabricacao':2025})
        self.assertEqual(response.status_code, 201)
        self.assertTrue(any('UPDATE anuncio_moto SET id_modelo' in sql for sql in cursor.queries))
        self.assertTrue(any('INSERT INTO motocicleta' in sql for sql in cursor.queries))


if __name__ == '__main__':
    unittest.main()
