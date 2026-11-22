# Banco de dados

Este diretório contém o esquema consolidado do LocaJá, sem nome de banco fixo
nem inserção automática de dados pessoais/contas de teste. `migrations/` contém
as estruturas operacionais adicionais. A instalação suportada usa
`python migrate.py --init` na raiz do backend; para atualização, `python migrate.py`.
O script seleciona o banco configurado em DB_NAME. A importação isolada do arquivo
abaixo cria apenas a base: ainda exige a migração operacional do backend.

Para a estrutura de produção recebida, `000_compatibilidade_producao.sql` cria o
catálogo ausente antes da `001_operacional`. O runner acrescenta condicionalmente
os campos de análise e amplia os estados cadastrais sem reescrever registros.
Use `python migrate.py --plan`, `python migrate.py` e `python migrate.py --check`
na raiz do backend. Não execute apenas o SQL da ponte: ela depende das etapas
condicionais do runner. Consulte `docs/ATUALIZACAO_PRODUCAO.md` no backend para
backup, homologação e publicação coordenada.

`002_contratos_assinados.sql` acrescenta configuração/preparação contratual,
documentos imutáveis, evidências faciais cifradas, fila de e-mail e auditoria de
acesso. O backend deve fornecer as chaves pelo ambiente, fora deste repositório.
Consulte `docs/CONTRATOS_ASSINATURA.md` no backend para o fluxo e a preparação do
banco `railway`, preservando os registros existentes.

O dump original continha registros históricos e credenciais conhecidas de teste.
Esses INSERTs foram preservados em `fixtures/legacy_seed.sql`, arquivo local
ignorado pelo Git e que não é aplicado pelo instalador. Não importar em produção.

Importação manual da base (shell com suporte a redirecionamento):

```powershell
mysql -u <usuario> -p <nome_do_banco> < loca_ja.sql
```

As credenciais do banco pertencem exclusivamente ao backend e devem ser
configuradas no `.env` do backend oficial. O frontend não acessa o banco
diretamente.

## Componente do backend

Este esquema é versionado junto do backend para que desenvolvimento e CI usem a
mesma referência. Não adicione backups, dados reais, credenciais ou arquivos
`.env` a este diretório.
