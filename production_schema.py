"""Compatibilidade aditiva com o esquema Railway fornecido, sem dados pessoais."""

import hashlib
import re
from pathlib import Path

BASE = Path(__file__).parent / "database"
BRIDGE_VERSION = "000_compatibilidade_producao"
REQUIRED_VERSIONS = (
    BRIDGE_VERSION,
    "001_operacional",
    "002_contratos_assinados",
    "003_motivo_rejeicao",
    "004_pagamentos_financeiro",
    "005_extras_locacao",
    "006_reparo_pagamentos_checkout",
    "007_preferencia_pagamento",
    "008_fotos_equipamentos",
)
CUSTOMER_STATES = ("PENDENTE", "APROVADO", "REJEITADO", "ATIVO", "INATIVO", "BLOQUEADO")
BRIDGE_COLUMNS = (
    ("data_analise", "DATETIME NULL"),
    ("id_funcionario_analise", "INT NULL"),
)


def columns(cursor):
    cursor.execute(
        "SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name, "
        "COLUMN_TYPE AS column_type, COLUMN_DEFAULT AS column_default "
        "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()"
    )
    result = {}
    for row in cursor.fetchall():
        result.setdefault(row["table_name"], {})[row["column_name"]] = row
    return result


def baseline_columns():
    script = (BASE / "loca_ja.sql").read_text(encoding="utf-8")
    return {
        match[1]: set(re.findall(r"^\s*`([^`]+)`\s", match[2], re.MULTILINE))
        for match in re.finditer(
            r"CREATE TABLE(?: IF NOT EXISTS)? `([^`]+)`\s*\(([\s\S]*?)\) ENGINE=",
            script,
        )
    }


def preflight(cursor):
    """Somente leitura; recusa esquemas diferentes sem fazer reparos destrutivos."""
    current = columns(cursor)
    required = baseline_columns()
    for table, names in required.items():
        if table == "anuncio_moto" and table not in current:
            continue
        if table == "cliente":
            names = names - {name for name, _ in BRIDGE_COLUMNS} - {"motivo_rejeicao"}
        missing = names - set(current.get(table, {}))
        if missing:
            raise RuntimeError(
                f"Estrutura não suportada: faltam colunas em {table}: {', '.join(sorted(missing))}. "
                "Nenhum dado será convertido automaticamente."
            )
    status = current["cliente"]["status_cliente"]
    if not status["column_type"].lower().startswith("enum("):
        raise RuntimeError(
            "cliente.status_cliente deve ser ENUM; exige revisão prévia."
        )
    states = re.findall(r"'([^']+)'", status["column_type"])
    if not states or set(states) - set(CUSTOMER_STATES):
        raise RuntimeError("Estados cadastrais não reconhecidos; exige revisão prévia.")
    # Cada alteração representa uma etapa reentrante; não reorganizar valores ENUM.
    changes = []
    if "anuncio_moto" not in current:
        changes.append("Criar anuncio_moto sem inserir anúncios ou contas")
    for name, _ in BRIDGE_COLUMNS:
        if name not in current["cliente"]:
            changes.append(f"Adicionar cliente.{name}")
    if set(CUSTOMER_STATES) - set(states) or status["column_default"] != "PENDENTE":
        changes.append(
            "Ampliar status_cliente e definir padrão PENDENTE, preservando estados existentes"
        )
    return current, states, changes


def prepare(cursor, execute_script):
    """Executada dentro do lock global do runner, antes da migração 001."""
    current, states, changes = preflight(cursor)
    script = (BASE / "migrations/000_compatibilidade_producao.sql").read_text(
        encoding="utf-8"
    )
    checksum = hashlib.sha256(
        (script + repr(BRIDGE_COLUMNS) + repr(CUSTOMER_STATES)).encode()
    ).hexdigest()
    cursor.execute(
        "SELECT checksum FROM schema_migration WHERE version=%s", (BRIDGE_VERSION,)
    )
    previous = cursor.fetchone()
    if previous:
        if previous["checksum"] != checksum:
            raise RuntimeError("Checksum divergente na compatibilidade de produção.")
        if changes:
            raise RuntimeError(
                "Migração de produção registrada, mas a estrutura foi alterada; revise o banco."
            )
        return
    execute_script(cursor, script)
    for name, definition in BRIDGE_COLUMNS:
        if name not in current["cliente"]:
            cursor.execute(f"ALTER TABLE cliente ADD COLUMN `{name}` {definition}")
    expanded = states + [state for state in CUSTOMER_STATES if state not in states]
    if (
        expanded != states
        or current["cliente"]["status_cliente"]["column_default"] != "PENDENTE"
    ):
        values = ",".join(f"'{state}'" for state in expanded)
        cursor.execute(
            f"ALTER TABLE cliente MODIFY COLUMN status_cliente ENUM({values}) NOT NULL DEFAULT 'PENDENTE'"
        )
    cursor.execute("SHOW INDEX FROM cliente WHERE Key_name='idx_cliente_analise'")
    if not cursor.fetchone():
        cursor.execute(
            "CREATE INDEX idx_cliente_analise ON cliente (id_funcionario_analise)"
        )
    cursor.execute(
        "INSERT INTO schema_migration (version,checksum) VALUES (%s,%s)",
        (BRIDGE_VERSION, checksum),
    )


def required_columns():
    required = baseline_columns()
    required.update(
        {
            "modelo_motocicleta": {
                "id_modelo",
                "marca",
                "modelo",
                "categoria",
                "cilindrada",
                "ano_modelo",
                "valor_diaria",
                "status",
            },
            "pagamento": {
                "id_pagamento",
                "id_locacao",
                "valor",
                "forma_pagamento",
                "status",
                "chave_idempotencia",
                "codigo_transacao",
                "descricao",
                "criado_em",
                "confirmado_em",
                "ambiente",
                "status_externo",
                "valor_aprovado",
                "moeda",
                "taxa",
                "data_criacao",
                "data_atualizacao",
                "preferencia_id",
            },
            "sinistro": {
                "id_sinistro",
                "id_locacao",
                "tipo_sinistro",
                "descricao",
                "local_ocorrencia",
                "valor_prejuizo",
                "valor_franquia",
                "status",
                "observacoes",
                "criado_em",
            },
            "token_recuperacao": {
                "id_token",
                "id_cliente",
                "id_funcionario",
                "token_hash",
                "criado_em",
                "expira_em",
                "utilizado_em",
                "tentativas",
            },
            "sessao_revogada": {"jti", "expira_em"},
            "limite_requisicao": {"chave", "janela", "tentativas"},
            "equipamento_extra": {
                "id_extra", "codigo", "nome", "descricao", "valor_diaria",
                "quantidade_total", "ativo", "criado_em", "atualizado_em", "fotos_json",
            },
            "locacao_extra": {
                "id_locacao", "id_extra", "quantidade", "valor_diaria", "valor_total",
            },
            "schema_migration": {"version", "checksum", "applied_at"},
        }
    )
    for table, additions in {
        "cliente": {"versao_token", "documentos_enviados", "cnh_categoria"},
        "funcionario": {"versao_token"},
        "motocicleta": {"id_modelo"},
        "anuncio_moto": {"id_modelo", "fotos_json"},
        "locacao": {"id_anuncio"},
    }.items():
        required[table] |= additions
    script = (BASE / "migrations/002_contratos_assinados.sql").read_text(
        encoding="utf-8"
    )
    for match in re.finditer(
        r"CREATE TABLE IF NOT EXISTS (\w+) \(([\s\S]*?)\n\) ENGINE=", script
    ):
        required[match[1]] = set(
            re.findall(
                r"^ (\w+) (?:CHAR|VARCHAR|INT|BIGINT|ENUM|DATETIME|LONGBLOB)\b",
                match[2],
                re.MULTILINE,
            )
        )
    return required


def migration_plan(cursor):
    """Lista diferenças estruturais sem consultar registros pessoais ou executar DDL."""
    current, _, changes = preflight(cursor)
    required = required_columns()
    versions = set()
    if "schema_migration" in current:
        cursor.execute("SELECT version FROM schema_migration")
        versions = {row["version"] for row in cursor.fetchall()}
    cursor.execute(
        "SELECT TRIGGER_NAME AS name FROM information_schema.TRIGGERS "
        "WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME IN "
        "('trg_locacao_after_update','trg_manutencao_after_update')"
    )
    return {
        "compatibilidade_producao": changes,
        "tabelas_ausentes": sorted(set(required) - set(current)),
        "colunas_ausentes_em_tabelas_existentes": sorted(
            f"{table}.{name}"
            for table, names in required.items()
            if table in current
            for name in names - set(current[table])
        ),
        "versoes_pendentes": sorted(set(REQUIRED_VERSIONS) - versions),
        "triggers_a_remover": sorted(row["name"] for row in cursor.fetchall()),
    }


def validate_ready(cursor):
    current, _, changes = preflight(cursor)
    required = required_columns()
    missing = [
        f"{table}.{name}"
        for table, names in required.items()
        for name in names - set(current.get(table, {}))
    ]
    if missing or changes:
        raise RuntimeError(
            "Migração incompleta. Faltam: " + ", ".join(sorted(missing) + changes)
        )
    cursor.execute("SELECT version FROM schema_migration")
    versions = {row["version"] for row in cursor.fetchall()}
    if set(REQUIRED_VERSIONS) - versions:
        raise RuntimeError("Versões de migração pendentes.")
    cursor.execute(
        "SELECT TRIGGER_NAME AS name FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME IN ('trg_locacao_after_update','trg_manutencao_after_update')"
    )
    if cursor.fetchone():
        raise RuntimeError(
            "Triggers anteriores ainda ativos; exige migração coordenada."
        )
