# Atualização do banco de produção do LocaJá

Preparada para a estrutura SQL enviada em 15/11/2026. Nenhuma conexão ou alteração
foi feita no servidor de produção. A validação usa MySQL isolado com a mesma
estrutura e registros sintéticos; não comprova a qualidade dos registros reais.

Atualização posterior: o fluxo de contratos acrescentou `002_contratos_assinados`.
Use também [CONTRATOS_ASSINATURA.md](CONTRATOS_ASSINATURA.md) para as chaves,
conferência facial, worker de e-mail e criação/cópia do destino railway. O runner
atual aplica as três versões; o restante deste guia registra a adaptação inicial.

## Diferenças corrigidas

| Estrutura recebida | Atualização |
| --- | --- |
| Sem `anuncio_moto` | Criação da tabela de catálogo antes das referências da migração operacional |
| Sem `cliente.data_analise` e `id_funcionario_analise` | Adição dos campos, índice e vínculo com funcionário |
| Cadastro original com ATIVO/INATIVO/BLOQUEADO | Ampliação para seis estados; novos cadastros usam PENDENTE |
| ALTER manual dos seis estados já executado | Reconhecimento da estrutura existente, sem repetir a conversão |
| Sem estruturas operacionais do backend atualizado | Aplicação da `001_operacional`, com tabelas de modelos, pagamentos, sinistros, recuperação e controle de sessões/requisições |
| Triggers antigos alteram disponibilidade sem verificar outros contratos | Remoção coordenada com a publicação do backend que controla a frota por transações |

`000_compatibilidade_producao` prepara a estrutura antes da `001_operacional`.
A migração 001 e seu checksum foram mantidos, permitindo atualizar também bancos
que já receberam a implementação anterior. As etapas são reexecutáveis e
registradas em `schema_migration`.

Nenhum cadastro, senha, contrato, valor financeiro ou status existente é
reescrito. A ampliação do ENUM conserva a ordem anterior dos valores. Contas
ATIVO continuam operacionais; contas inativas ou bloqueadas mantêm a restrição.
Não são criados anúncios, modelos, administradores ou pagamentos automaticamente.

## Aplicação

1. Faça backup completo do destino, incluindo dados, views e triggers, e confirme
   a restauração em um banco separado. Use a ferramenta da hospedagem ou
   `mysqldump`; mantenha o backup fora do repositório.
2. Instale as dependências do backend atualizado e inclua o diretório `database`
   com os dois arquivos de migração. Ele é um repositório independente; publicar
   somente os arquivos Python deixa a atualização incompleta.
3. Configure `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD` e `DB_NAME` para a
   **cópia de homologação**. O SQL recebido menciona `railway`; confirme o nome no
   ambiente real. Os scripts respeitam `DB_NAME`, sem executar `USE railway` ou
   criar outro banco por conta própria. Configure `DB_SSL_CA` se o destino exigir
   TLS com certificado verificado.
4. Execute na raiz do backend:

   ```powershell
   python migrate.py --plan
   python migrate.py
   python migrate.py --check
   ```

   `--plan` só consulta metadados: lista tabelas/colunas e versões pendentes e os
   triggers antigos. `--check` também é somente leitura; termina com erro quando
   ainda faltam estruturas. Nenhum dos dois aplica a migração.
5. Confira login de cliente/equipe, análise cadastral, vínculos da frota, reserva,
   retirada, devolução e manutenção na cópia. Pagamentos dependem de integração
   externa homologada; não confirmar valores fictícios no banco real.
6. Após validar a cópia, abra uma janela de manutenção e pare todos os workers
   antigos e demais escritores. Aponte o ambiente para o destino correto, repita
   os três comandos e publique o backend atualizado. O usuário da migração deve
   ter as permissões necessárias para criar/alterar tabelas, índices e FKs e
   remover os dois triggers.
7. Confirme `GET /api/status`: deve responder HTTP 200, com `status: "ok"` e
   `database: "ok"`. A API exige o registro das duas versões de migração. Publique
   também as correções do Flutter que acompanham a implementação anterior.

Não use `--init` em banco existente. Não execute o arquivo colado inteiro como
atualização: ele contém criação de tabelas, comandos manuais de contas/senhas e
consultas que não fazem parte da migração. Administradores são registros de
`funcionario` com perfil `ADMINISTRADOR`; não há tabela separada `administrador`.

DDL MySQL faz commit implícito. Se houver falha, mantenha a aplicação parada,
investigue o motivo e retome a migração após corrigir a causa. Não marque versões
manualmente como aplicadas. Para desfazer a atualização, restaure o backup em
conjunto com a versão compatível do backend; só voltar o código antigo deixa a
frota sem os triggers que ele utilizava.

## Dados e integrações que exigem conferência

- Relacione modelos comerciais às unidades antigas por `id_modelo` e cadastre os
  anúncios que realmente serão oferecidos. A migração não deduz vínculos por nome.
- Confira a categoria de CNH dos clientes antigos antes da primeira reserva.
  `cnh_categoria` inicia NULL; `documentos_enviados` inicia 0, sem afirmar uma
  validação de documentos que não ocorreu.
- Confira estados físicos da frota e contratos anteriores. A migração preserva
  esses valores, inclusive inconsistências históricas; não cria pagamentos para
  dar quitação retroativa a contratos.
- Datas antigas são preservadas. Confirme a convenção de fuso usada no sistema
  anterior; o backend atualizado grava datas em UTC.
- Se o schema real tiver outras alterações ou vínculos incompatíveis com novas
  FKs, o runner pode interromper a atualização. Resolva em homologação sem apagar
  dados para contornar a falha.
- Configure chaves de autenticação, armazenamento persistente, SMTP e integração
  de pagamentos. A compatibilidade do banco não conclui essas integrações nem a
  ligação das telas de checkout/simulação aos endpoints.

## Verificação reproduzível

```powershell
python scripts/run_mysql_tests.py --mysqld "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe" --production-schema
```

O runner inicia uma instância exclusiva com porta, senha e diretório temporários;
não usa o serviço MySQL existente. A fixture
`tests/fixtures/producao_20261115.sql` contém apenas as seis tabelas, dois triggers
e a view recebidos, sem contas, senhas, consultas manuais ou nome de banco fixo.
Os testes verificam preservação de todos os campos anteriores das seis tabelas,
das senhas em hash, dos estados e da view, além de reexecução, atualização de
base já migrada, inspeção sem escrita e recusa de estrutura não reconhecida.
Há também uma falha simulada após DDL parcial, seguida de retomada e conferência
dos registros preservados. Resultado local: 70 testes aprovados em instalação
nova e 70 aprovados partindo da estrutura de produção, sem falhas ou testes
ignorados. O servidor real permanece pendente de homologação e aplicação.
