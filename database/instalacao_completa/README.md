# Instalação completa do LocaJá

Este diretório é um pacote para criar um banco novo de desenvolvimento ou
homologação. Ele não substitui o banco Railway e não deve ser executado sobre
um banco que já tenha dados importantes.

## Execução no MySQL Workbench

Abra e execute nesta ordem:

1. `01_schema.sql`
2. `02_dados_teste.sql`

O primeiro arquivo cria o banco `loca_ja`, a estrutura atual e as tabelas de
extras. O segundo cria os usuários de teste, uma moto, um anúncio e três
equipamentos extras.

Se o Workbench não aceitar o comando `SOURCE`, execute primeiro o conteúdo de
`database/loca_ja.sql` e depois os arquivos de `database/migrations/001`,
`002` e `005`, seguindo todos os `ALTER TABLE` do `01_schema.sql`, inclusive
o reparo de compatibilidade do checkout.

## Usuários de teste

| Perfil | E-mail | Senha |
| --- | --- | --- |
| Administrador | `admin@locaja.local` | `AdminLocaJa#2026` |
| Vendedor | `vendedor@locaja.local` | `VendedorLocaJa#2026` |
| Cliente | `cliente@locaja.local` | `ClienteLocaJa#2026` |

Estas credenciais são somente para desenvolvimento. Altere as três senhas
depois do primeiro login e nunca as use em produção.

## Configuração do backend

Aponte o `.env` local para o banco criado:

```env
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=seu_usuario_mysql
DB_PASSWORD=sua_senha_mysql
DB_NAME=loca_ja
```

As chaves JWT e Flask continuam obrigatórias. Mercado Pago, SMTP e Firebase
permanecem opcionais para os fluxos que não dependem deles.

## Segurança

O pacote contém dados sintéticos. Não copie os usuários de teste para Railway,
não compartilhe as senhas e faça backup antes de importar qualquer banco real.
