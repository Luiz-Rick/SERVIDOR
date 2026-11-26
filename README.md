# Backend LocaJá

API Flask com MySQL 8.0.44, esquema consolidado e migração operacional versionada.
Leia [AUDITORIA_CORRECOES.md](AUDITORIA_CORRECOES.md) para evidências e limitações
e [docs/API.md](docs/API.md) para os contratos.

Para o SQL de produção enviado, siga
[docs/ATUALIZACAO_PRODUCAO.md](docs/ATUALIZACAO_PRODUCAO.md).

## LocaAI

O assistente informativo está disponível em `POST /ia/chat`. A rota é pública
para permitir dúvidas antes do login, tem limite compartilhado de requisições e
consulta somente catálogo e equipamentos ativos. A chave do provedor fica
exclusivamente no backend. Configure `GEMINI_API_KEY`, `GEMINI_MODEL` e
`IA_TIMEOUT` no ambiente de execução; nunca coloque a chave no Flutter. A
integração usa o SDK nativo `google-genai` e não o endpoint compatível com OpenAI.

Nesta primeira versão a LocaAI não executa reservas, pagamentos, contratos,
assinaturas ou alterações cadastrais/status. Esses fluxos continuam exigindo as
rotas oficiais e confirmação do usuário.

Contratos preenchidos pelo banco, evidências faciais cifradas, análise, e-mail e
preparação do banco railway estão em
[docs/CONTRATOS_ASSINATURA.md](docs/CONTRATOS_ASSINATURA.md).

## Preparação

Use Python 3.12+ e ambiente virtual próprio:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Preencha DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME e duas chaves diferentes
JWT_SECRET_KEY/FLASK_SECRET_KEY com pelo menos 32 bytes. Gere-as com
`python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Credenciais reais ficam apenas no ambiente. A configuração local existente não
foi sobrescrita. DB_SSL_CA permite TLS com verificação de certificado e hostname.

O código de migração **nunca é executado ao importar/iniciar a API**.

O `railpack.json` copia `requirements.lock.txt` antes da instalação no Railway;
os dois arquivos de dependências precisam estar no repositório publicado.

## Banco novo e atualização

Para um banco vazio criado previamente com o DB_NAME escolhido:

```powershell
python migrate.py --init
```

Para um banco existente com o esquema consolidado, inclusive a estrutura de
produção recebida sem anúncios/campos de análise:

```powershell
python migrate.py --plan
python migrate.py
python migrate.py --check
```

Em produção: backup verificável, janela sem os workers antigos, migração em cópia
do banco, revisão dos vínculos pendentes, migração no destino e somente então
publicação conjunta do backend/Flutter. DDL MySQL faz commit implícito: não existe
rollback transacional de toda a migração. Ela retoma etapas e valida checksum.
Não execute --init sobre banco existente nem importe fixtures de desenvolvimento.

A ponte `000_compatibilidade_producao` cria a estrutura ausente e amplia os status
de cadastro sem modificar estados existentes. A migração `001_operacional`
acrescenta tabelas operacionais necessárias e colunas/FKs/índices;
não cria tabelas redundantes de endereço, reserva ou devolução. Os dois triggers
antigos são removidos porque a frota passa a ser sincronizada no serviço, sob os
mesmos locks da operação. Não execute workers antigos após essa troca.

Anúncios e unidades históricas preservam seus dados; id_modelo inicia NULL e
precisa de associação conferida por administrador. O backend não adivinha
modelos por nomes parecidos. Categoria de CNH histórica também exige revisão.

O esquema e as migrações SQL versionados ficam em `database/`, junto do backend.
Eles não incluem credenciais, backups, seeds históricos ou dados da Railway.
Migrações devem ser preparadas e aplicadas somente por uma operação intencional,
fora do deploy normal da aplicação.

## Execução

`python app.py` valida banco e chaves antes de iniciar. Em Linux/produção:
`gunicorn -c gunicorn.conf.py app:app`.

APP_ENV=production exige origens HTTPS explícitas em CORS_ORIGINS. Desenvolvimento
aceita localhost/127.0.0.1 em qualquer porta. O rate limit usa MySQL e é compartilhado
entre workers. TRUSTED_PROXY_HOPS deve corresponder exatamente aos proxies
confiáveis da hospedagem; mantenha 0 se não houver proxy confiável.

GET /api/status retorna 200 somente se a conexão e a versão de migração estão
presentes. Não basta o processo Flask responder.

## Documentos e e-mail

UPLOAD_FOLDER aponta para armazenamento persistente local. Alternativamente,
configure FIREBASE_CREDENCIAIS (JSON no ambiente) e FIREBASE_STORAGE_BUCKET.
Uploads são exclusivos de cliente PENDENTE com token cadastro_fotos e usam nomes
estáveis. Frente/verso/rosto são validados antes da escrita; conclusão no banco
só é registrada após armazenar as três imagens. Uma falha de storage deixa o
cadastro pendente e recuperável via POST /auth/cadastro/retomar, com e-mail/senha.

SMTP usa MAIL_SERVER, MAIL_PORT, MAIL_USERNAME, MAIL_PASSWORD,
MAIL_DEFAULT_SENDER e MAIL_USE_TLS/MAIL_USE_SSL. Os aliases em português continuam
aceitos. Mensagens de cadastro/aprovação usam threads sem garantia de reentrega;
entrega SMTP/Firebase reais ainda precisa de homologação.

A recuperação de senha envia por HTTPS usando a API do Resend e as variáveis
RESEND_API_KEY e RESEND_FROM_EMAIL. Configure no Railway uma chave do Resend e um
remetente pertencente a um domínio verificado no provedor. A resposta da API
confirma aceitação pelo Resend, não entrega garantida na caixa do destinatário.
Os e-mails de cadastro/aprovação e o worker de contratos continuam usando SMTP.

## Testes

Instale também as dependências de teste: `python -m pip install -r requirements-test.txt`.

Sem MySQL, os dois comandos descobrem os mesmos testes unitários e marcam os
cenários de integração explicitamente como ignorados:

```powershell
python -m unittest discover -s tests -v
python -m unittest discover -s tests -t . -v
```

Para executar **também as queries reais**, com servidor MySQL instalado:

```powershell
python scripts/run_mysql_tests.py --mysqld "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe"
python scripts/run_mysql_tests.py --mysqld "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe" --production-schema
```

O runner cria datadir temporário, porta loopback livre, senha aleatória somente
em memória e banco locaja_test. Ao terminar encerra o servidor e remove apenas o
diretório temporário que criou. Ele não acessa o serviço MySQL existente.

CI usa MySQL 8.0.44 como serviço, banco vazio locaja_test e:
`python scripts/run_mysql_tests.py --existing --production-schema`, com TEST_DB_HOST/PORT/USER/PASSWORD/NAME.
Nunca aponte TEST_DB_* para dados reais. --existing recusa banco não vazio ou
nome sem sufixo _test.

`python -m pip_audit -r requirements.txt --progress-spinner off` audita as
dependências resolvidas com constraints de requirements.lock.txt.

## Pagamentos e regras ainda externas

POST /pagamentos cria somente PENDENTE, com Idempotency-Key. Nenhuma confirmação
é derivada da solicitação do cliente. O adaptador /pagamentos/webhook exige
PAYMENTS_WEBHOOK_SECRET e assinatura HMAC-SHA256; um provedor real precisa ser
integrado/homologado para emitir esses eventos. Sem configuração, retorna 503.
Estornos não são simulados: contratos pagos recusam cancelamento até tratamento
financeiro externo.

A tarifa efetiva é a diária persistida no anúncio/unidade, multiplicada pelas
diárias calculadas (arredondamento do período de 24h para cima, até 90 dias).
Preços/quantidades fornecidos pelo cliente não determinam o valor.
Não há política configurada de desconto semanal/mensal, multas automáticas,
expiração ou cobrança/liberação de caução; dependem de regras de negócio.
