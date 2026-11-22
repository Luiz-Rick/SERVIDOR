from flask import Blueprint, g, jsonify

from api import ApiError, audit, body, day, documento, text
from database import fetch_all, fetch_one, transaction
from routes.jwt_auth import jwt_obrigatorio

clientes_bp = Blueprint("clientes", __name__, url_prefix="/clientes")
COLUNAS = (
    "id_cliente,nome_cliente AS nome,cpf,rg,data_nascimento,telefone,email,"
    "status_cliente AS status,data_cadastro,cep,logradouro,numero_endereco AS numero,"
    "complemento,cidade,uf,cnh_numero AS numero_registro,cnh_categoria AS categoria,cnh_validade AS data_validade"
)


def _serializar_cliente(row):
    personal = {
        k: row[k]
        for k in (
            "id_cliente",
            "nome",
            "cpf",
            "rg",
            "data_nascimento",
            "telefone",
            "email",
            "status",
            "data_cadastro",
        )
    }
    personal["endereco"] = {
        k: row[k]
        for k in ("cep", "logradouro", "numero", "complemento", "cidade", "uf")
    }
    personal["registro_habilitacao"] = {
        k: row[k] for k in ("numero_registro", "categoria", "data_validade")
    }
    return personal


def _check(id):
    identity = g.identidade_jwt
    if identity["tipo_usuario"] == "cliente" and identity["id"] != id:
        raise ApiError("Cliente não encontrado.", 404)


@clientes_bp.get("")
@jwt_obrigatorio
def listar_clientes():
    filtro = " WHERE id_cliente=%s" if g.identidade_jwt["tipo_usuario"] == "cliente" else ""
    params = (g.identidade_jwt["id"],) if filtro else ()
    return jsonify(
        [
            _serializar_cliente(row)
            for row in fetch_all(
                f"SELECT {COLUNAS} FROM cliente"
                + filtro
                + " ORDER BY id_cliente DESC LIMIT 500",
                params,
            )
        ]
    )


@clientes_bp.get("/<int:id>")
@jwt_obrigatorio
def buscar_cliente(id):
    _check(id)
    row = fetch_one(f"SELECT {COLUNAS} FROM cliente WHERE id_cliente=%s", (id,))
    if not row:
        raise ApiError("Cliente não encontrado.", 404)
    return jsonify([_serializar_cliente(row)])


@clientes_bp.put("/<int:id>")
@jwt_obrigatorio
def atualizar_cliente(id):
    _check(id)
    data = body()
    allowed = {
        "nome",
        "rg",
        "telefone",
        "email",
        "endereco",
        "registro_habilitacao",
        "cpf",
        "data_nascimento",
    }
    if not data or set(data) - allowed:
        raise ApiError("Campos não permitidos. Status é controlado pela administração.")
    if {"cpf", "rg", "data_nascimento", "registro_habilitacao"} & set(
        data
    ) and g.identidade_jwt.get("perfil") != "ADMINISTRADOR":
        raise ApiError(
            "Alteração de identidade ou CNH exige revisão administrativa.", 403
        )
    values = {}
    for source, target, maximum in [
        ("nome", "nome_cliente", 150),
        ("rg", "rg", 20),
        ("telefone", "telefone", 20),
        ("cpf", "cpf", 11),
    ]:
        if source in data:
            values[target] = text(data[source], source, maximum)
    if "cpf" in values:
        values["cpf"] = documento(values["cpf"], "CPF")
    if "email" in data:
        raise ApiError("O e-mail não pode ser alterado por este endpoint.", 400)
    if "data_nascimento" in data:
        values["data_nascimento"] = day(data["data_nascimento"], "data_nascimento")
    if "endereco" in data:
        address = data["endereco"]
        mapping = {
            "cep": ("cep", 9),
            "logradouro": ("logradouro", 150),
            "numero": ("numero_endereco", 10),
            "complemento": ("complemento", 100),
            "cidade": ("cidade", 100),
            "uf": ("uf", 2),
        }
        if not isinstance(address, dict) or set(address) - set(mapping):
            raise ApiError("Endereço inválido.")
        for k, (column, maximum) in mapping.items():
            if k in address:
                values[column] = text(
                    address[k], k, maximum, optional=k == "complemento"
                )
        if "uf" in values:
            values["uf"] = values["uf"].upper()
            if len(values["uf"]) != 2 or not values["uf"].isalpha():
                raise ApiError("UF inválida.")
    if "registro_habilitacao" in data:
        h = data["registro_habilitacao"]
        if not isinstance(h, dict) or set(h) - {
            "numero_registro",
            "categoria",
            "data_validade",
        }:
            raise ApiError("Habilitação inválida.")
        if "numero_registro" in h:
            values["cnh_numero"] = documento(h["numero_registro"], "CNH")
        if "categoria" in h:
            values["cnh_categoria"] = text(h["categoria"], "categoria", 4).upper()
            if values["cnh_categoria"] not in ("A", "AB", "AC", "AD", "AE"):
                raise ApiError("Categoria incompatível.")
        if "data_validade" in h:
            values["cnh_validade"] = day(h["data_validade"], "data_validade")
    if not values:
        raise ApiError("Nenhum campo válido para atualizar.")
    with transaction() as cur:
        cur.execute(
            "SELECT id_cliente FROM cliente WHERE id_cliente=%s FOR UPDATE", (id,)
        )
        if not cur.fetchone():
            raise ApiError("Cliente não encontrado.", 404)
        assignments = ",".join(f"{column}=%s" for column in values)
        cur.execute(
            f"UPDATE cliente SET {assignments} WHERE id_cliente=%s",
            (*values.values(), id),
        )
        audit(cur, "EDITAR_CLIENTE", "cliente", id)
    return jsonify(message="Cliente atualizado com sucesso")


@clientes_bp.delete("/<int:id>")
@jwt_obrigatorio
def excluir_cliente(id):
    _check(id)
    with transaction() as cur:
        cur.execute(
            "SELECT id_cliente FROM cliente WHERE id_cliente=%s FOR UPDATE", (id,)
        )
        if not cur.fetchone():
            raise ApiError("Cliente não encontrado.", 404)
        cur.execute(
            "UPDATE cliente SET status_cliente='INATIVO',versao_token=versao_token+1 WHERE id_cliente=%s",
            (id,),
        )
        audit(cur, "INATIVAR_CLIENTE", "cliente", id)
    return jsonify(message="Cliente inativado; histórico preservado")
