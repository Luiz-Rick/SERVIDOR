from flask import Blueprint, g, jsonify
from werkzeug.security import generate_password_hash

from api import ApiError, audit, body, documento, email, password, text
from database import fetch_all, fetch_one, transaction
from routes.admin import administrador_obrigatorio
from routes.jwt_auth import jwt_permitido

funcionarios_bp = Blueprint("funcionarios", __name__, url_prefix="/funcionarios")
COLUNAS = "id_funcionario,nome_funcionario AS nome,cpf,email,telefone,cargo,perfil,nivel_acesso_admin,status_funcionario"


@funcionarios_bp.get('/frota')
@jwt_permitido('funcionario')
def consultar_frota():
    return jsonify(motos=fetch_all(
        'SELECT id_motocicleta,marca,modelo,placa,status_motocicleta '
        'FROM motocicleta ORDER BY id_motocicleta DESC LIMIT 500'
    ))


@funcionarios_bp.get('/reservas')
@jwt_permitido('funcionario')
def consultar_reservas():
    return jsonify(reservas=fetch_all(
        'SELECT id_locacao,id_motocicleta,status_locacao,data_hora_inicio,'
        'data_hora_devolucao_prevista FROM locacao '
        "WHERE status_locacao IN ('RESERVA_PENDENTE','RESERVA_CONFIRMADA') "
        'ORDER BY id_locacao DESC LIMIT 500'
    ))


@funcionarios_bp.get("")
@administrador_obrigatorio
def listar_funcionarios():
    return jsonify(
        fetch_all(
            f"SELECT {COLUNAS} FROM funcionario ORDER BY id_funcionario DESC LIMIT 500"
        )
    )


@funcionarios_bp.get("/<int:id>")
@administrador_obrigatorio
def buscar_funcionario(id):
    row = fetch_one(f"SELECT {COLUNAS} FROM funcionario WHERE id_funcionario=%s", (id,))
    if not row:
        raise ApiError("Funcionário não encontrado.", 404)
    return jsonify(row)


@funcionarios_bp.post("")
@administrador_obrigatorio
def criar_funcionario():
    data = body()
    nome = text(data.get("nome"), "nome")
    cpf = documento(data.get("cpf"), "CPF")
    address = email(data.get("email"))
    senha = password(
        data.get("senha"),
        minimum=12,
        strong=True,
        personal_values=(nome, cpf, address),
    )
    perfil = data.get("perfil", "FUNCIONARIO")
    if perfil not in ("FUNCIONARIO", "ADMINISTRADOR"):
        raise ApiError("Perfil inválido.")
    nivel = data.get(
        "nivel_acesso_admin", "GERENCIAL" if perfil == "ADMINISTRADOR" else "NENHUM"
    )
    if nivel not in (
        ("GERENCIAL", "TOTAL") if perfil == "ADMINISTRADOR" else ("NENHUM",)
    ):
        raise ApiError("Nível inválido.")
    with transaction() as cur:
        if perfil == 'ADMINISTRADOR':
            cur.execute('SELECT nivel_acesso_admin FROM funcionario WHERE id_funcionario=%s FOR UPDATE', (g.identidade_jwt['id'],))
            gestor = cur.fetchone()
            if not gestor or gestor['nivel_acesso_admin'] != 'TOTAL':
                raise ApiError('Somente administrador com acesso total pode criar administradores.', 403)
        cur.execute("SELECT 1 FROM cliente WHERE email=%s", (address,))
        if cur.fetchone():
            raise ApiError("E-mail já cadastrado.", 409)
        cur.execute(
            """INSERT INTO funcionario (nome_funcionario,cpf,email,senha_hash,telefone,cargo,perfil,nivel_acesso_admin)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                nome,
                cpf,
                address,
                generate_password_hash(senha),
                text(data.get("telefone"), "telefone", 20, True),
                text(data.get("cargo"), "cargo", 80, True),
                perfil,
                nivel,
            ),
        )
        id = cur.lastrowid
        audit(cur, "CRIAR_FUNCIONARIO", "funcionario", id)
    return jsonify(id_funcionario=id, message="Funcionário cadastrado"), 201
