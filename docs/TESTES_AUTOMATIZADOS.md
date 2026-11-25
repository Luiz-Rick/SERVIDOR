# Testes automatizados e garantia de qualidade

## Escopo auditado

O backend Flask usa blueprints para autenticação, clientes, administração, frota,
catálogo, reservas, locações, contratos, pagamentos, devoluções, manutenção,
extras e sinistros. A persistência é MySQL e as operações críticas já possuem
testes de integração reais em `tests/test_mysql_integration.py` e
`tests/test_contract_signing.py`. O frontend Flutter possui testes de APIs,
documentos, assinatura, catálogo, simulação, planos e perfil.

Integrações encontradas: Mercado Pago (SDK e webhook HMAC), provedor de e-mail e
Firebase. Não foi localizada uma integração Gemini efetiva; portanto ela não é
marcada como aprovada nem recebe mock fictício.

## Matriz de rastreabilidade

| Área / risco | Evidência automatizada | Tipo |
| --- | --- | --- |
| JWT, finalidade, revogação, IDOR e perfis | `test_clientes_schema.py`, `test_sessao_persistente.py`, `test_mysql_integration.py` | Segurança/API |
| Cadastro, CPF/CNH, senha e recuperação | `test_clientes_schema.py`, `test_recuperacao_senha.py`, `test_mysql_integration.py` | Unidade/integração |
| Upload de fotos e acesso indevido | `test_auth_fotos.py`, `test_clientes_schema.py` | Segurança/API |
| Frota, manutenção, disponibilidade e concorrência | `test_mysql_integration.py`, `test_frota_admin_ui.py` | Integração/concorrência |
| Reserva, transação, rollback e valores no servidor | `test_mysql_integration.py`, `test_locacoes_schema.py` | Integração/regressão |
| Contrato, cifra, assinatura, PDF e snapshot | `test_contract_vault.py`, `test_contract_signing.py`, `test_contract_templates.py` | Contrato/regressão |
| Pagamentos, webhook HMAC e idempotência | `test_mercado_pago.py`, `test_mysql_integration.py` | API/integração |
| Migração e compatibilidade de produção | `test_production_migration.py`, `test_database_copy.py` | Banco/regressão |
| Flutter: sessão, APIs, formulários e apresentação | `frontend/test/*_test.dart` | Unidade/widget |

## Segurança do ambiente de teste

`tests/__init__.py` força `APP_ENV=test` e usa somente `TEST_DB_*` para construir
`DB_*`; nunca herda o banco definido no `.env`. `tests/test_test_environment.py`
verifica esse contrato. Os testes MySQL permanecem explicitamente condicionados
a `LOCAJA_MYSQL_TESTS=1` e devem ser iniciados pelo runner abaixo. Não aponte
essas variáveis ao Railway ou a qualquer banco de produção.

## Execução no Windows (PowerShell)

```powershell
Set-Location 'C:\LOCA-JA\LOCA JA SERV'
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m pytest tests -v
.\.venv\Scripts\python.exe -m pytest tests -v --cov=. --cov-report=term-missing --cov-report=xml:reports\backend\coverage.xml
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m bandit -q -r . -x .venv,tests
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```

Para integração MySQL, inicie uma instância local isolada e então execute:

```powershell
$env:TEST_DB_HOST='127.0.0.1'
$env:TEST_DB_PORT='3306'
$env:TEST_DB_USER='root'
$env:TEST_DB_PASSWORD='senha-exclusiva-de-teste'
$env:TEST_DB_NAME='locaja_test'
.\.venv\Scripts\python.exe scripts\run_mysql_tests.py --existing --production-schema
```

No frontend:

```powershell
Set-Location 'C:\LOCA-JA\aplicacao_loca_ja\frontend'
flutter pub get
flutter analyze
flutter test
```

## Carga controlada

O arquivo `performance/locustfile.py` bloqueia qualquer destino que não seja
`localhost` e exige autorização explícita. Após instalar
`requirements-performance.txt`, use somente ambiente local:

```powershell
$env:LOCAJA_LOAD_TEST='1'
$env:LOCAJA_LOAD_BASE_URL='http://127.0.0.1:5000'
.\.venv\Scripts\locust.exe -f performance\locustfile.py --headless -u 10 -r 2 -t 30s
```

Repita com 50, 100 e 200 usuários exclusivamente depois de provisionar banco e
backend de teste. Não há resultado de carga registrado sem essa infraestrutura.

## CI

`.github/workflows/ci.yml` instala dependências, inicia MySQL 8 isolado, executa
Ruff, Pytest com cobertura, integração MySQL, auditoria de dependências e
secret scanning. Relatórios de cobertura são publicados como artefatos.
O workflow Flutter separado executa `flutter analyze` e `flutter test`.

## Resultado Flutter local de 25/11/2026

`flutter analyze` concluiu sem problemas. `flutter test` executou 71 cenários:
**70 aprovados e 1 reprovado**. A falha foi preservada e não foi silenciada:

| ID | Criticidade | Arquivo | Evidência / comportamento encontrado | Recomendação |
| --- | --- | --- | --- | --- |
| QA-006 | P2 | `test/planos_locacao_test.dart:106` | Registro legado sem preços de pacote retornou `hasPackagePrices == true`, mas o teste esperava `false`. | Confirmar a regra de compatibilidade de registro legado e então corrigir a implementação ou a expectativa justificada. |

Correções validadas nesta execução: a árvore global não envolve mais páginas
`Offstage` em `SelectionArea` e o formulário de cadastro adapta os pares de
endereço para uma coluna abaixo de 360 px. O cenário de widget em 360×800 px
passou sem exceção de layout.

## Resultado local de 25/11/2026

Executado com Python 3.14 e `.venv` local: `python -m pytest tests -v --cov=.`.
Resultado: **120 testes coletados, 59 aprovados e 61 ignorados, 0 falhas**.
Cobertura de linhas do backend: **42%** (`reports/backend/coverage.xml`).
Os 61 ignorados exigem MySQL isolado; Docker não está instalado neste ambiente,
portanto nenhum teste de integração foi executado localmente e não há cobertura
consolidada, teste E2E de dispositivo ou teste de carga a declarar.

## Itens pendentes e criticidade

| ID | Criticidade | Estado / recomendação |
| --- | --- | --- |
| QA-001 | P1 | Executar a camada MySQL em serviço local/CI antes de aceitar release; indisponível localmente por ausência de Docker/MySQL isolado. |
| QA-002 | P2 | Não há integração Gemini efetiva no código; implementar cliente isolado, política de contexto e testes de timeout/prompt injection quando a funcionalidade existir. |
| QA-003 | P2 | Não há E2E Flutter de dispositivo configurado. Adicionar `integration_test/` ao validar fluxo contra backend de homologação isolado. |
| QA-004 | P2 | Cobertura local de 42%, abaixo da meta de 85%; ampliar principalmente serviços de locação/contratos/pagamentos e repetir com MySQL. |
| QA-005 | P2 | Bandit reportou 33 achados médios (B608, SQL construído dinamicamente; B310, `urlopen`; B104, bind local de desenvolvimento). Não há achado alto, mas cada interpolação deve ter allowlist e revisão humana antes de ser suprimida. |
| QA-006 | P2 | Compatibilidade de plano Flutter divergente; ver resultado Flutter acima. |
