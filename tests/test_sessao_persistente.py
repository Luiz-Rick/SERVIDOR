import unittest
from unittest.mock import patch
import jwt
from tests import app
from routes.jwt_auth import ACCESS_TOKEN_SECONDS, criar_token_acesso, criar_token_upload_cadastro


class SessaoPersistenteTests(unittest.TestCase):
    def test_validade_de_acesso_e_upload(self):
        with app.app_context():
            for token, expected in ((criar_token_acesso(1, 'cliente'), ACCESS_TOKEN_SECONDS), (criar_token_upload_cadastro(1), 900)):
                dados = jwt.decode(token, app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
                self.assertEqual(dados['exp'] - dados['iat'], expected)

    def test_sessao_de_administrador_validada_no_servidor(self):
        with app.app_context():
            token = criar_token_acesso(1, 'funcionario')
        identidade = {'id': 1, 'status': 'ATIVO', 'versao_token': 0, 'perfil': 'ADMINISTRADOR'}
        with patch('routes.jwt_auth.fetch_one', return_value=identidade), patch('routes.autenticacao.fetch_one', return_value={'id': 1, 'nome': 'Admin', 'email': 'admin@example.test'}):
            r = app.test_client().get('/auth/sessao', headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json['usuario']['perfil'], 'ADMINISTRADOR')

    def test_token_revogado_nao_restaura_sessao(self):
        with app.app_context():
            token = criar_token_acesso(1, 'cliente')
        with patch('routes.jwt_auth.fetch_one', return_value=None):
            r = app.test_client().get('/auth/sessao', headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, 401)
