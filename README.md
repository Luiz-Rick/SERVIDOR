# Backend LocaJá

Esta é a única fonte oficial do backend Flask. O frontend Flutter está no
repositório separado `aplicacao_loca_ja/frontend`.

## Configuração local

```powershell
Copy-Item .env.example .env
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Preencha `.env` com valores locais reais. O arquivo não deve ser versionado.
O backend falha explicitamente ao abrir uma conexão se as variáveis de banco ou
as chaves JWT não estiverem configuradas.

## Execução

Desenvolvimento:

```powershell
python app.py
```

Produção:

```powershell
gunicorn -c gunicorn.conf.py app:app
```

O Railway fornece `PORT`. O processo inicia dois workers por padrão; ajuste
`WEB_CONCURRENCY` somente se necessário. O processo usa pool PyMySQL,
timeouts explícitos e logs em stdout/stderr. O banco nunca é acessado pelo
frontend.

## Variáveis obrigatórias

`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME`,
`JWT_SECRET_KEY` e `FLASK_SECRET_KEY`.

Em produção, `CORS_ORIGINS` também é obrigatório e deve conter somente as
origens HTTPS oficiais. `APP_ENV=production` ativa a validação fail-closed.

Para Firebase, configure `FIREBASE_CREDENCIAIS` e
`FIREBASE_STORAGE_BUCKET` como variáveis de ambiente. Não copie arquivos JSON
de credenciais para o projeto.

Para os e-mails de cadastro recebido e cadastro aprovado, configure no `.env`
do backend:

```env
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USERNAME=locaja.contato@gmail.com
MAIL_PASSWORD=senha_de_app_do_gmail
MAIL_DEFAULT_SENDER=locaja.contato@gmail.com
MAIL_USE_TLS=true
MAIL_USE_SSL=false
```

No Gmail, `MAIL_PASSWORD` deve ser uma senha de app de 16 caracteres, não a
senha normal da conta. Ative a verificação em duas etapas antes de criar a
senha de app.

`MAIL_USERNAME` deve ser o endereço completo da conta que envia as mensagens.
Se forem usados nomes de variáveis em português no Railway, o backend também
aceita `SERVIDOR_DE_EMAIL`, `USUARIO_DE_EMAIL`, `SENHA_DE_EMAIL` e
`REMETENTE_DE_EMAIL`.

## Health check

`GET /api/status` executa `SELECT 1` no MySQL. Retorna `200` somente quando a
API e o banco estão disponíveis; caso contrário retorna `503`.

## Aprovação e dashboard administrativo

Novos clientes são gravados como `PENDENTE` e recebem a confirmação por e-mail
em uma thread de background. Somente funcionários com `perfil =
ADMINISTRADOR` podem acessar `GET /admin/cadastros`, visualizar documentos
pelas rotas protegidas e decidir o status com
`PUT /admin/cadastros/<id_cliente>/status`, enviando `{"status":"aprovado"}`
ou `{"status":"rejeitado"}`. O endpoint `GET /admin/dashboard` calcula as
métricas diretamente das tabelas `locacao`, `motocicleta` e `funcionario`.

## Testes e auditoria

```powershell
python -m unittest discover -s tests -v
python -m pip install pip-audit
pip-audit
```

Uploads exigem JWT e possuem limite de tamanho. Em produção sem Firebase,
configure um Volume do Railway montado em `/data` e defina
`UPLOAD_FOLDER=/data/uploads`; sem um volume, os arquivos locais podem ser
perdidos durante um novo deploy ou reinício.

O rate limit padrão é local ao processo. Em múltiplos workers, mantenha também
um rate limit compartilhado no gateway/API platform ou substitua o armazenamento
em memória por Redis antes de escalar horizontalmente.
