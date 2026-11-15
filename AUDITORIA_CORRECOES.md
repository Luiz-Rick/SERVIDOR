# Auditoria e implementação — LocaJá

Atualização mais recente: contrato individual preenchido pelo banco, assinatura
com conferência facial humana, evidências cifradas, outbox de e-mail e preparação
do destino railway. O fluxo/configuração estão em
[docs/CONTRATOS_ASSINATURA.md](docs/CONTRATOS_ASSINATURA.md). As seções anteriores
à implementação de assinatura são histórico; consulte o complemento final para
o comportamento atual.

Complementada após o recebimento do SQL de produção: há uma ponte adicional de
compatibilidade, seis testes específicos de migração e um guia de aplicação em
[docs/ATUALIZACAO_PRODUCAO.md](docs/ATUALIZACAO_PRODUCAO.md). O diagnóstico inicial
abaixo registra a situação anterior; a atualização de produção está detalhada
ao final deste relatório.

## Diagnóstico inicial (15/11/2026)

Fonte inicial: `database/loca_ja.sql`, inspecionado antes das alterações. O diretório
database já possuía modificações locais; nenhuma foi descartada. O banco real não
será utilizado para testes nem terá migrações aplicadas nesta execução.

| Origem | Defeito confirmado | Impacto / correção necessária |
| --- | --- | --- |
| routes/clientes.py:10; aut.py:568 | JOINs com endereco/registro_habilitacao e nomes antigos | Perfil e edição quebrados; usar colunas consolidadas, preservar JSON aninhado |
| locacoes.py:59–191 | Criação e atualização usam schema antigo; leitura usa schema novo | Contratos impossíveis; usar uma única entidade locacao para reserva/contrato/devolução |
| reservas.py; devolucao.py | Tabelas eliminadas pela consolidação | Adaptar endpoints à locacao |
| pagamentos.py; sinistros.py; aut.py:277 | Funcionalidades sem tabelas no schema | Criar apenas eventos financeiros, sinistros e recuperação necessários |
| modelo_M.py; motocicleta.py | id_modelo inexistente e frota sem vínculo comercial | Modelo compartilhado ligado a anúncio e unidade física; migração sem inferir relações ambíguas |
| manutencao.py:28; funcionarios.py:43 | Colunas antigas | Atualizar consultas e validar entradas |
| jwt_auth.py:64 | Token de upload aceito como acesso; usuário não revalidado | Separar finalidade, exigir claims, consultar status/versão por requisição |
| clientes.py:119 | Cliente pode enviar status próprio | Reservar controle de status ao administrador |
| aut.py:455 | Commit antes de validar JWT | Validar chave antecipadamente e permitir retomada autenticada de upload |
| aut.py:575/654/709 | APROVADO aceito no login mas negado no perfil/senha | APROVADO e ATIVO são estados operacionais equivalentes; PENDENTE só faz upload |
| admin.py:159; aut_fotos.py:12 | Upload salva frente_cnh, leitura busca foto_frente_cnh | Unificar nomes e registrar conclusão dos documentos |
| database.py:release/fetch_* | Pool guarda transações abertas; escrita sem rollback em falha | Rollback ao devolver conexão; contexto transacional para leitura/checagem/escrita atômicas |
| várias rotas | Operações públicas e exceções SQL na resposta | Autorização por recurso e erros centrais seguros |
| database/loca_ja.sql | USE defaultdb; seeds conhecidos misturados com DDL; triggers liberam frota sem checar outros vínculos | Separar seeds opcionais e controlar disponibilidade na mesma transação da operação |
| testes e CI | Descoberta não importa bootstrap; mocks reforçam SQL antigo | Bootstrap explícito e MySQL isolado para integração/conflitos/rollback |
| contratos_api.dart:33 | Decimal recebido como string, consumidor espera num | String decimal exata no transporte e conversão explícita no Flutter |

## Decisões de implementação

- Reservas e contratos são fases do mesmo registro de `locacao`; devolução é
  registrada nas colunas já existentes. Não recriar tabelas redundantes.
- Unidade física é atribuída na reserva sob bloqueio. Conflito considera intervalo
  de datas, e empréstimo já em andamento bloqueia qualquer nova retirada.
- Dinheiro usa Decimal/DECIMAL e string decimal na API. Confirmação de pagamento
  requer integração externa; esta entrega não aprova pagamentos automaticamente.
- Sem política documentada de multa/desconto/expiração, não inventar tarifas nem
  expirar reservas silenciosamente. Encargos explícitos exigem funcionário e motivo.
- Migrações são aditivas e versionadas; DDL MySQL faz commit implícito. Reexecução
  deve retomar etapas concluídas e verificar checksum. Dados históricos permanecem.

## Correções aplicadas e arquivos

As localizações do diagnóstico acima são as originais, anteriores à refatoração.

| Arquivos | Correção e evidência |
| --- | --- |
| app.py; api.py | Erros HTTP/MySQL seguros, JSON decimal/ISO, validação compartilhada, CORS loopback dinâmico, ProxyFix opt-in, readiness com versão de schema |
| config.py; .env.example | Diagnóstico de configuração, chaves mínimas de 32 bytes, TLS opcional verificado e exemplos sem credenciais; .env local preservado |
| database.py | Rollback no pool e em falhas, transações com mesma conexão para locks/escritas, timezone UTC e reconexão explícita |
| routes/aut.py | Cadastro atômico com validação prévia de JWT, retomada idempotente, perfil consolidado, senha com hash, recuperação por conta/uso único e revogação |
| routes/jwt_auth.py | Claims obrigatórias, finalidade isolada, consulta de status/versão/revogação em cada acesso |
| routes/clientes.py | Sem JOINs legados; JSON aninhado preservado; edição própria, identidade/CNH apenas por admin; exclusão lógica mantém histórico |
| routes/admin.py | Aprovação condicionada a documentos completos e auditada na transação; leitura dos documentos no mesmo nome do upload; dashboard corrigido |
| routes/aut_fotos.py | Valida três imagens antes de escrever, limita dimensões, normaliza JPEG, bloqueia conta no upload e registra conclusão; permite retomar falhas |
| routes/funcionarios.py | Colunas consolidadas, senha recebida em campo próprio e hash no servidor, sem retornar hash, acesso exclusivo de admin |
| routes/modelo_M.py; routes/motocicleta.py | Modelo comercial e frota física reconciliados; FKs e vínculo explícito; placa/renavam/chassi permanecem da unidade |
| routes/anuncios_motos.py | Vínculo com modelo, preços decimais, galeria persistida/validada e tombstone para remover catálogo fixo em todos os clientes |
| services/locacao.py | Fonte única de regras/locks, valores do servidor, códigos aleatórios, períodos e CNH, disponibilidade e sincronização de frota |
| routes/reservas.py; locacoes.py; devolucao.py | Mesma tabela consolidada, transições válidas, titularidade, retirada paga e devolução com análise/encargos/quilometragem |
| routes/pagamentos.py | Registro PENDENTE, saldo máximo, idempotência, cancelamento pendente e adaptador de eventos assinados com replay seguro |
| routes/sinistros.py; manutencao.py | Vínculos reais, autorização e validação; manutenção bloqueia unidade e impede conflito com reservas/locações |
| rate_limit.py | Contagem MySQL compartilhada entre workers; recuperação também limita cinco erros por desafio da conta |
| migrate.py; database/migrations/001_operacional.sql | Instalação/migração sem apagar dados, lock, checksum e etapas reentrantes; teste de migração com registro anterior preservado |
| database/loca_ja.sql; database/.gitignore; database/README.md | Base sem USE fixo, seeds separados/ignorados, informação de atualização e preservação das alterações locais anteriores |
| .gitmodules; .github/workflows/ci.yml | Mapeamento do gitlink existente e checkout recursivo; MySQL na CI e comandos de teste corretos |
| requirements.txt; requirements.lock.txt | Dependências diretas e transitivas fixadas; instalação em venv nova e auditoria sem vulnerabilidades conhecidas |
| tests/__init__.py; test_auth_fotos.py; test_clientes_schema.py; test_health.py; test_locacoes_schema.py; test_recuperacao_senha.py | Bootstrap determinístico e regressões sobre esquema/segurança reais; mocks antigos que validavam SQL inexistente foram substituídos |
| tests/test_mysql_integration.py; scripts/run_mysql_tests.py | Integração real em instância MySQL exclusiva, concorrência, migração, rollback e casos negativos |
| README.md; docs/API.md | Execução, publicação, estados e contratos explicitados |
| Flutter lib/data/auth_api.dart; contratos_api.dart; motos.dart; app_repository.dart | E-mail na recuperação, validação de token, logout remoto, conversão de dinheiro e inicialização correta de persistência nativa |
| Flutter lib/app/locaja_app.dart; pages/entrar_page.dart; perfil_cliente_page.dart; painel_admin_page.dart; simulacao_page.dart | Consumidores compatíveis, senha exige novo login, ausência de perfil remoto não mostra pessoa fictícia, preços com centavos |
| Flutter test/auth_api_test.dart; widget_test.dart; contratos_api_test.dart; README.md | Mocks atualizados aos contratos reais, novas regressões de dinheiro/token/logout e documentação |

storage.py, firebase_service.py e gunicorn.conf.py foram inspecionados; não
necessitaram mudanças funcionais nesta entrega. Não foi enviado e-mail real,
feito commit/push ou publicado serviço.

## Banco de dados e preservação

A base continua com cliente, funcionario, motocicleta, locacao, manutencao,
log_auditoria e anuncio_moto. Foram criadas somente as estruturas que faltavam:

- modelo_motocicleta: referência comercial única por marca/modelo/ano, usada por
  anúncio e unidade física.
- pagamento: eventos financeiros por id_locacao, valor DECIMAL, chave de
  idempotência por contrato e transação externa única.
- sinistro: eventos de ocorrência ligados ao contrato; a unidade deriva do
  contrato, evitando dois vínculos contraditórios.
- token_recuperacao: hash vinculado à conta, validade, consumo e tentativas.
- sessao_revogada: jti de logout.
- limite_requisicao: rate limit compartilhado.
- schema_migration: versão/checksum da atualização.

Adições: versao_token em clientes/equipe; documentos_enviados e cnh_categoria em
cliente; id_modelo em motos/anúncios; fotos_json no anúncio; id_anuncio no contrato.
FKs impedem órfãos, inclusive analista do cadastro. O índice composto de locacao
suporta disponibilidade por unidade/status/período. Todos os valores financeiros
permanecem DECIMAL; quantização em Decimal rejeita precisão excedente/NaN/Infinito.

Não foram recriadas tabelas redundantes de endereco, registro_habilitacao,
reserva, franquia ou devolucao. Os objetos aninhados no JSON permanecem por
compatibilidade e são obtidos das colunas consolidadas.

A migração não deduz modelo/CNH históricos. Dados não preenchidos permanecem NULL;
o administrador deve conferir e relacionar esses registros. Se houver órfãos
anteriores incompatíveis com novas FKs, a migração falha e exige correção consciente,
em vez de apagar registros. As duas remoções de trigger são mudanças de mecanismo,
sem apagar dados; exigem a troca coordenada dos workers antigos.

Os INSERTs do dump original foram preservados localmente em
database/fixtures/legacy_seed.sql e ignorados no Git, pois contêm dados pessoais
e contas de teste conhecidas. Não são aplicados por migrate.py.

## Estados e segurança

Escolha de compatibilidade: APROVADO e ATIVO são estados operacionais equivalentes.
A aprovação leva PENDENTE a APROVADO, sem transição automática fictícia para ATIVO.
INATIVO/BLOQUEADO/REJEITADO não acessam; PENDENTE só pode usar token específico de
documentos. Aprovação exige o indicador de upload completo, sem afirmar validação
biométrica ou autenticidade oficial.

Senha alterada incrementa versão e invalida tokens anteriores. Logout revoga
somente a sessão atual. Não há lista fictícia de dispositivos. Compatibilidade
com senhas em texto puro fica desabilitada por padrão; ALLOW_LEGACY_PASSWORDS é
opt-in transitório e não permite autenticar usando o próprio hash armazenado.

Contratos usam estados do schema consolidado; indisponibilidade ou operação
concorrente retorna 409. Clientes não alteram outros clientes/contratos/eventos,
nem status cadastral/identidade por envio de campos extras. Criação de funcionário
e escrita de modelos/frota/anúncios requer admin; operações de manutenção e
devolução exigem equipe. Consultas públicas de disponibilidade não mostram placas.

Nenhum pagamento é confirmado pelo pedido do cliente. A assinatura externa precisa
ser verificada; valor, moeda, referência e replay são validados. Valores pendentes
também ocupam o saldo, impedindo cobranças duplicadas por chaves diferentes.
Cancelar pagamento confirmado ou simular estorno não é permitido.

## Testes da atualização anterior, antes da assinatura

Ambiente: Windows, Python 3.14 e MySQL Community 8.0.44. A suíte foi executada em
venv temporária com as versões fixadas, além dos testes de descoberta no Python
já instalado. O serviço MySQL existente do usuário permaneceu em execução e não
foi usado. Cada runner inicializa servidor próprio com datadir/porta/senha de teste.

| Comando | Resultado |
| --- | --- |
| python scripts/run_mysql_tests.py --mysqld "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe" | 70 aprovados; 28 unitários e 42 cenários MySQL; nenhum ignorado/reprovado |
| Mesmo comando com --production-schema | 70 aprovados, partindo do DDL de produção recebido e anonimizado; nenhum ignorado/reprovado |
| python -m unittest discover -s tests -v | Bootstrap corrigido; unitários aprovados, integrações sinalizadas como ignoradas quando o runner MySQL não é solicitado |
| python -m unittest discover -s tests -t . -v | Mesma descoberta/bootstrap; sem depender de configuração manual |
| python -m compileall -q . | Aprovado |
| ruff check --select F,I ... | Aprovado |
| flutter analyze --no-pub | Sem problemas |
| flutter test --no-pub | 43 aprovados |
| python -m pip_audit -r requirements.txt --progress-spinner off | Nenhuma vulnerabilidade conhecida encontrada nas dependências resolvidas no Windows |
| pip install -r requirements.txt em venv nova; pip check | Instalação concluída e sem incompatibilidades |

Os testes com MySQL executaram as consultas efetivas, incluindo cadastro,
duplicação/retomada, upload e leitura protegida, aprovação, login, perfil/edição,
recuperação de cliente e funcionário, invalidação por senha/logout/bloqueio,
modelos/anúncios/unidades/galeria, reserva com preço forjado, conflitos e intervalos
adjacentes, dois pedidos concorrentes, conversão do mesmo registro em contrato,
pagamento idempotente, assinatura/valor/replay, retirada paga, sinistro, devolução,
encargos documentados, manutenção, FKs e erro real de unicidade.

Houve teste de falha injetada depois de INSERT de reserva, com rollback do registro
e do estado da moto, e transação real com alteração seguida de violação de FK.
Migração foi aplicada/reexecutada tanto em banco novo quanto em cópia da base
consolidada contendo registro anterior, comprovando preservação.

Durante a execução inicial, testes reais detectaram arredondamento de DATETIME e
escape de porcentagem em DATE_FORMAT; foram corrigidos e reexecutados com sucesso.
Os testes Flutter antigos que omitiam JWT foram corrigidos e foi acrescentado
caso específico que rejeita login sem token. As falhas intermediárias não estão
sendo contabilizadas como aprovação.

## Pendências externas e limitações

1. **Produção e dados existentes:** não foram aplicadas migrações no banco real.
   É necessário backup, homologação em cópia e publicação coordenada. As chaves e
   DB_PASSWORD vazios do .env não foram inventados/preenchidos.
2. **Relacionamento histórico:** anúncios e unidades antigas precisam de id_modelo
   conferido; CNH histórica precisa de categoria verificada. Sem unidade válida,
   a reserva retorna 409, sem sucesso demonstrativo.
3. **Pagamentos reais:** há persistência e adaptador de confirmação assinada; ainda
   falta integrar/homologar um provedor bancário. Estorno e cobrança/liberação de
   caução dependem de política/integrador e não foram simulados.
4. **Regras comerciais:** somente tarifa diária real cadastrada é calculada.
   Descontos semanais/mensais, multas automáticas e expiração de reservas não
   tinham regra persistida inequívoca; não foi aplicada regra ilustrativa do
   Flutter a transações financeiras reais.
5. **SMTP e Firebase reais:** composição de e-mail e storage local foram testados;
   entrega real SMTP, URLs assinadas e CORS do bucket precisam de homologação.
   E-mails de cadastro/aprovação ainda usam threads daemon, sem fila durável.
6. **Frontend:** compatibilidade de dinheiro/autenticação foi corrigida. A tela de
   simulação continua demonstrativa; checkout, criação de reserva a partir da
   simulação e tela de pagamentos reais ainda precisam ser ligados aos endpoints.
7. **Volume operacional:** listagens estão limitadas a 500 itens; paginação e
   política de limpeza de tokens/contadores/auditoria devem ser definidas antes
   de escalar. Teste concorrente cobre colisão de duas reservas, não teste de carga.
8. **CI/deploy:** workflow e commands foram preparados, mas GitHub Actions e
   Gunicorn/Linux não foram executados aqui. O gitlink database ainda precisa ser
   atualizado depois que SQL/migração forem versionados no repositório independente.
   Não houve publicação nem alteração do índice Git.
9. **Arquivos gerados:** testes/compilação alteram caches .pyc/build que já estavam
   rastreados nos repositórios. Não devem fazer parte do commit de fonte.

## Avaliação da atualização anterior, antes da assinatura

| Área | Estado | Evidência e limite |
| --- | --- | --- |
| Banco de dados | CORRIGIDO no ambiente de teste | Instalação/migração/FKs executadas em MySQL 8.0.44, preservação demonstrada; destino real NÃO VALIDADO |
| Backend | CORRIGIDO para os fluxos documentados | Rotas alinhadas ao schema migrado; 36 cenários operacionais e seis novos cenários de compatibilidade/migração |
| Autenticação | CORRIGIDO | Finalidades isoladas, estados coerentes, retomada, revogação e recuperação testadas |
| Segurança | PARCIALMENTE CORRIGIDO | Controles técnicos testados e auditoria de dependências limpa; infraestrutura/provedor/storage reais não homologados |
| Integração Flutter | PARCIALMENTE CORRIGIDO | Contratos existentes ajustados, analyze limpo e 43 testes; checkout ainda não conectado |
| Confiabilidade | PARCIALMENTE CORRIGIDO | Rollback/concorrência/idempotência comprovados; fila de e-mail e teste de carga pendentes |
| Preparação para produção | PENDENTE | Backup/migração real, dados históricos, segredos, provedor e homologação externa ainda necessários |

## Complemento — SQL de produção recebido em 15/11/2026

O arquivo recebido contém seis tabelas consolidadas, dois triggers e a view
central. Diferentemente da referência inicial do repositório, não contém a
tabela anuncio_moto nem os campos de análise cadastral no CREATE TABLE cliente.
O cadastro original aceita apenas ATIVO/INATIVO/BLOQUEADO, mas há um ALTER avulso
para os seis estados usados pelo backend. A atualização anterior falharia nessa
base ao tentar ampliar a tabela de anúncios inexistente ou criar a FK do analista.

O arquivo também mistura DDL, consultas avulsas e comandos de contas/senhas.
Esses comandos não foram incluídos na atualização ou em arquivos versionados.
Uma consulta à tabela administrador não corresponde ao schema: o administrador
está em funcionario, com perfil ADMINISTRADOR.

### Alterações adicionais

- `database/migrations/000_compatibilidade_producao.sql`: cria anuncio_moto
  condicionalmente, sem selecionar banco ou inserir dados.
- `production_schema.py`: confere a estrutura antes da escrita; adiciona os dois
  campos de análise, seu índice e os estados que faltam, preservando a ordem do
  ENUM e o valor de cada cliente. Novos registros passam a usar PENDENTE.
- `migrate.py`: executa a ponte antes da 001, preservando o checksum da 001 já
  existente; acrescenta `--plan` e `--check` somente leitura e validação final.
- `app.py`: readiness exige as duas versões, impedindo sinalizar como pronta uma
  instância que não recebeu a atualização completa.
- `tests/fixtures/producao_20261115.sql`: contém apenas o DDL recebido, sem dados
  pessoais, contas, hashes ou comandos manuais.
- `tests/test_production_migration.py`: seis testes reais adicionais, inclusive
  falha após DDL parcialmente aplicado e retomada sem perda de registros.
- `scripts/run_mysql_tests.py` e CI: opção `--production-schema` para exercitar
  também a atualização da estrutura recebida antes dos fluxos da API.
- `README.md`, `database/README.md` e `docs/ATUALIZACAO_PRODUCAO.md`: comandos e
  sequência de backup, homologação e publicação coordenada.

### Evidências e limites desta atualização

Foram executadas duas suítes completas em instâncias independentes de MySQL
8.0.44: instalação nova e atualização do DDL recebido. Cada suíte aprovou 70
testes (28 unitários e 42 com MySQL), sem testes ignorados ou falhas.

Os testes comparam todos os campos antigos de cliente, funcionario, motocicleta,
locacao, manutencao e log_auditoria antes/depois da migração, usando registros
sintéticos. Conferem IDs, hashes de senha, estados, valores e a view central.
Cobrem os cadastros com três ou seis estados, reexecução, base já com 001,
inspeção/check sem escrita, recusa de coluna/estado desconhecido e recuperação
após interrupção que já confirmou alterações de estrutura. Ruff, compilação dos
arquivos alterados e verificação de whitespace também passaram.

Os resultados de Flutter e auditoria de dependências da tabela anterior pertencem
à implementação inicial; essas fontes/dependências não foram alteradas nesta
atualização. Nenhum acesso ao servidor real, commit, push ou deploy foi realizado.

Antes da operação real, permanecem necessários backup restaurável e homologação
dos dados existentes, conferência dos vínculos de modelos/CNH, estados históricos
da frota, fuso das datas e integrações externas. A migração preserva esses dados
e não transforma inconsistências históricas em informações fictícias. O guia
explica também por que os workers antigos devem parar antes da remoção dos triggers.
