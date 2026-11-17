# Contrato preenchido pelo banco e assinatura com conferência facial

## Fluxo implementado

1. O cliente autenticado solicita uma reserva na simulação, sem enviar preços
   nem uma identidade escolhida por ele. O servidor calcula a locação.
2. No painel **Contratos e análise facial**, a equipe cadastra a locadora uma
   vez e completa as condições/vistoria da reserva que ainda não constam no banco.
3. A emissão consulta os dados reais abaixo e guarda uma cópia imutável do HTML
   preenchido e do PDF apresentado. Alterar o cadastro depois não altera o contrato.
4. O cliente abre a reserva em **Meus aluguéis**, lê/baixa o contrato, registra
   aceite explícito, captura uma foto do rosto e a localização e confirma sua senha.
5. O aceite fica **EM_ANALISE**. O administrador compara a foto com a CNH
   cadastrada ou o documento original presencialmente e registra seu parecer.
6. A aprovação conclui a assinatura, gera PDF/manifesto de integridade e cria o
   job de e-mail na mesma transação. A rejeição preserva a tentativa e permite
   uma nova captura, sem apagar a evidência anterior.
7. A retirada exige assinatura validada e íntegra, os mesmos dados contratuais,
   pagamento confirmado e as demais regras de frota/período existentes.

Não há reconhecimento facial automático ou prova de vida nesta entrega. O usuário
informou não possuir provedor e escolheu exigir análise antes de concluir. O
método registrado é `CONFERENCIA_HUMANA_DOCUMENTO`; nenhum resultado biométrico
é simulado. A integração de um provedor contratado continua dependente de escolha,
credenciais e homologação, incluindo captura e sessão de prova de vida reais.

## De onde vêm os campos

| Informação | Fonte no banco |
| --- | --- |
| Nome, CPF, RG, CNH e validade/categoria | `cliente` da própria locação |
| CEP, rua, número, complemento, cidade e UF | Colunas de endereço de `cliente` |
| Telefone e destinatário do e-mail | `cliente`, congelados na emissão |
| Moto, placa, Renavam, marca/modelo e quilometragem | `motocicleta` vinculada |
| Número, período, diárias, preço, franquia e caução | `locacao` |
| Razão social, CNPJ, representante, endereço e canais da empresa | `contrato_configuracao`, cadastrada por administrador |
| Vistoria, combustível, quilometragem, proteção, cancelamento e território | `contrato_preparacao`, cadastrada pela equipe por reserva |
| Aceite, foto, localização, precisão e data da captura | Coleta na assinatura; evidências criptografadas em `contrato_assinatura` |
| Data/hora do aceite e da análise | Relógio UTC do servidor |
| Identidade do analista e decisão | Funcionário autenticado e parecer registrado |

Dados ausentes não são inventados: a emissão retorna 409 para completar o cadastro.
O endereço não é deduzido da geolocalização. A localização é declarada pelo
dispositivo, exige captura recente e inclui precisão; pode ser imprecisa ou
adulterada e não comprova por si só a presença física.

O HTML original em `aplicacao_loca_ja/docs/contrato_locacao_prestacao_servicos.html`
é a fonte das cláusulas. Foram inspecionados também os dois PDFs. A versão
operacional está em `templates/contratos/locacao_v1.html`; identificação, quadro e
anexos são preenchidos com dados cadastrados, sem as lacunas da minuta. Não são
presumidas assinaturas de testemunhas ou do representante da locadora.

A minuta exige idade mínima de 21 anos e CNH definitiva emitida há dois anos.
O servidor confere a idade e a validade cadastradas; a equipe deve atestar os
demais critérios antes da emissão. Mudanças jurídicas/comerciais na minuta exigem
revisão e nova versão do template, sem reescrever documentos já emitidos.

## Proteção e comprovação

- A foto normalizada, sem EXIF, é armazenada como BLOB cifrado com AES-256-GCM.
  O envelope tem identificador de chave e nonce aleatório próprio. Documento,
  evidências, configuração, preparação, PDF e manifesto também são cifrados.
- A autenticação da cifra é vinculada ao registro e à finalidade: trocar uma foto
  de contrato ou substituir o ciphertext impede a leitura. Chaves ausentes ou
  inconsistentes causam falha, sem recorrer a chaves JWT ou arquivos públicos.
- A API não oferece URL pública da selfie. Somente administrador ativo pode
  consultá-la, informando justificativa, com registro de acesso no banco.
  Clientes só consultam os próprios contratos; funcionário comum não lê a selfie.
- Respostas de contratos usam `no-store`; em produção o módulo exige HTTPS.
  Configure o proxy confiável da hospedagem em `TRUSTED_PROXY_HOPS`. O Android
  de produção recusa tráfego HTTP; a exceção existe só no manifest de debug.
- A senha é revalidada no servidor, com limite por conta, e descartada. A senha
  e o hash de senha da conta não entram no PDF, no manifesto ou nas evidências.
- O contrato recebe SHA-256 do PDF apresentado, identificador da assinatura,
  código aleatório de verificação e SHA-256 da foto. Só o hash do código fica na
  coluna consultável; o código está protegido no recibo/manifesto/PDF autorizado.
- O manifesto inclui hash do PDF final e evidências e é assinado com Ed25519.
  Alterar o documento ou o manifesto invalida a verificação. Há verificador
  offline; não é necessário revelar a foto para verificar o arquivo recebido.

Isso oferece controles de confidencialidade, integridade e trilha de evidências;
não existe garantia de segurança absoluta ou de resultado em uma contestação.
Não é assinatura qualificada ICP-Brasil nem carimbo de tempo de autoridade
independente. Revisão jurídica da minuta e definição da base legal, finalidade,
prazo de retenção, atendimento ao titular e preservação em litígio continuam com
a empresa. A ANPD classifica dados biométricos vinculados a pessoa como sensíveis
e explica as hipóteses de tratamento em sua
[orientação oficial](https://www.gov.br/anpd/pt-br/acesso-a-informacao/perguntas-frequentes).
O sistema não apaga evidências automaticamente: antes da produção, a empresa deve
definir e implementar a retenção, exclusão e eventual bloqueio por disputa legal.
O aceite da selfie/localização está destacado no fluxo e deve ser validado pelo
responsável de privacidade/jurídico quanto à base legal e à necessidade de
condicionar a locação a essa captura.

As fotos de cadastro anteriores a esta entrega continuam no storage configurado
pelo fluxo anterior. A nova criptografia no banco se aplica às evidências desta
assinatura, não constitui migração automática de documentos antigos.

## Configuração e aplicação no railway

Instale as dependências e prepare primeiro uma cópia de homologação:

```powershell
python -m pip install -r requirements.txt
python migrate.py --plan
python migrate.py
python migrate.py --check
```

A migração `002_contratos_assinados` acrescenta seis tabelas, mantendo os dados e
os checksums das migrações anteriores. A API exige as três versões de schema.
Não há novo administrador de demonstração ou carga de contas/senhas.

Para criar o destino `railway` vazio ou atualizar o `railway` já existente no
servidor configurado em DB_HOST/PORT/USER/PASSWORD:

```powershell
python scripts/preparar_banco_producao.py --nome railway
```

Para criar um banco de produção novo a partir do `railway` existente, escolha
um nome de destino ainda inexistente e rode no mesmo servidor configurado em
DB_HOST/PORT/USER/PASSWORD:

```powershell
python scripts/preparar_banco_producao.py --origem railway --nome railway_locaja_v2
```

A cópia instala as migrações atualizadas no destino, usa snapshot consistente
InnoDB, respeita FKs, preserva IDs, hashes, BLOBs, registros de evidência cifrada
e valores AUTO_INCREMENT e confere quantidade e hash de cada registro, inclusive
campos gerados. A origem é somente leitura. Esquemas/colunas/views extras exigem
mapeamento; não são ignorados silenciosamente. A cópia não desativa FKs nem
sobrescreve um destino existente. Em falha, o destino pode conter o schema
parcialmente criado; a origem permanece intacta. Não há exclusão automática do
destino para tentar de novo. Pare escritas e workers durante a cópia final e só
aponte `DB_NAME=railway_locaja_v2` após conferir o relatório de contagens.

Preserve no gerenciador de segredos as chaves de cifra/assinatura já usadas pela
origem: os anexos são copiados cifrados e não podem ser abertos sem essas chaves.
Mantenha somente um worker de e-mail ativo durante a troca; jobs pendentes
copiados podem ser enviados quando o worker novo iniciar.

Faça backup restaurável antes de operar o destino real. Mantenha uma janela sem
escritores/DDL durante cópia e migração e publique o backend compatível. Configure
DB_NAME=railway no destino. Nenhum desses comandos foi aplicado ao servidor real
nesta implementação, nem o .env existente foi sobrescrito.

### Chaves

Crie chaves exclusivas fora dos repositórios:

```powershell
python scripts/gerar_chaves_contratos.py --arquivo C:\caminho-privado\chaves-contratos.json
```

O arquivo é criado sem sobrescrever outro e sem imprimir segredos. No Windows,
restrinja sua ACL ao operador. Transfira os valores ao gerenciador de segredos da
hospedagem; não publique o arquivo nem o use como asset Flutter:

- CONTRATOS_CHAVES_JSON: mapa de chaves AES de 32 bytes em base64.
- CONTRATOS_CHAVE_ATIVA: identificador usado em novas cifras.
- CONTRATOS_ASSINATURA_CHAVE: chave privada Ed25519 de 32 bytes em base64.
- CONTRATOS_ASSINATURA_KID: identificador da chave Ed25519 ativa.
- CONTRATOS_CHAVES_PUBLICAS_JSON: chaves públicas das versões confiáveis.

Guarde backups das chaves separados dos backups do banco e teste a restauração.
Na rotação, mantenha as chaves de decifragem necessárias e as chaves públicas
anteriores. Removê-las pode impedir a leitura ou validação dos contratos antigos.
O gerador inicial não faz rotação do ambiente já existente.

Use TLS verificado no MySQL (`DB_SSL_CA`) quando disponível, restrinja a conta de
execução ao necessário e separe permissões de migração/backup. Limite o acesso ao
ambiente que contém as chaves. A interface de captura pode usar cache temporário
privado do sistema operacional; não representa proteção contra aparelho comprometido.

### E-mail

Configure SMTP/TLS com MAIL_* e execute um worker separado, ou agende `--once`
a cada minuto:

```powershell
python scripts/enviar_contratos.py
python scripts/enviar_contratos.py --once
```

O e-mail contém confirmação, PDF e manifesto JSON, sem a selfie. A fila usa lease
e bloqueio de jobs e refaz tentativas com atraso após falhas. O estado ENVIADO
indica aceitação pelo servidor SMTP, não entrega garantida na caixa do destinatário.
Uma queda após aceitação SMTP e antes da confirmação no banco pode gerar reenvio;
o Message-ID permanece estável. Não há promessa de envio exatamente uma vez.
SMTP real e reputação/entrega do domínio precisam ser homologados.

### Verificação independente

Obtenha `GET /contratos/chaves-publicas` por canal confiável e guarde o JSON.
Depois, com os dois anexos recebidos:

```powershell
python scripts/verificar_contrato.py --pdf contrato-assinado.pdf --manifesto comprovante-assinatura.json --chaves-publicas chaves-publicas.json
```

`POST /contratos/verificar`, com código e hash do PDF, também retorna somente
`valido: true/false`, sem exibir dados pessoais ou entregar contrato/selfie.

## API e testes

| Operação | Rota | Acesso |
| --- | --- | --- |
| Configurar locadora | GET/PUT /contratos/configuracao | Administrador |
| Preparar condições/vistoria | PUT /contratos/locacoes/:id/preparacao | Equipe |
| Emitir/obter documento | POST /contratos/locacoes/:id/documento | Titular ou equipe |
| Consultar documento | GET /contratos/documentos/:id | Titular ou equipe |
| Registrar aceite | POST /contratos/documentos/:id/assinar | Próprio cliente |
| Baixar PDF | GET /contratos/documentos/:id/pdf?assinado=true | Titular ou equipe |
| Baixar manifesto | GET /contratos/documentos/:id/manifesto | Titular ou equipe |
| Fila de análise | GET /contratos/analises | Administrador |
| Ler selfie, justificando | POST /contratos/assinaturas/:id/foto | Administrador |
| Decidir análise | PUT /contratos/assinaturas/:id/analise | Administrador |
| Consultar envio | GET /contratos/documentos/:id/email | Titular ou equipe |

Instale `requirements-test.txt` para os testes, que também leem o PDF gerado:

```powershell
python -m pip install -r requirements-test.txt
python scripts/run_mysql_tests.py --mysqld "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe" --production-schema
```

Nenhuma foto pessoal, e-mail real ou pagamento real é usado nos testes. A nova
suíte verifica fonte dos dados, preservação da cópia, senha, aceite, titularidade,
recusa de campos inválidos, sigilo da selfie, acesso auditado, PDF/manifesto,
adulteração, análise, rejeição/nova captura, retirada paga e assinada e rollback
da assinatura/outbox. Os testes operacionais anteriores desabilitam a exigência
apenas no bootstrap de testes; a API de produção a exige por padrão.

Referências técnicas: [AES-GCM na biblioteca cryptography](https://cryptography.io/en/stable/hazmat/primitives/aead/),
[ReportLab](https://www.reportlab.com/docs/reportlab-userguide.pdf),
[geolocator](https://pub.dev/packages/geolocator) e
[file_saver](https://pub.dev/packages/file_saver).
