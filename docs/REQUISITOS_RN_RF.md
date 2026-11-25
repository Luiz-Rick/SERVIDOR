# Requisitos funcionais, regras de negócio e requisitos não funcionais — LocaJá

**Status:** documento de especificação e rastreabilidade.  
**Última atualização:** 25/11/2026.

Este documento consolida os requisitos funcionais (RF), regras de negócio (RN)
e requisitos não funcionais (RNF) fornecidos para o LocaJá. Ele não altera, por
si só, o contrato, as políticas jurídicas ou o comportamento de produção.

## Convenções

- **Implementado:** há fluxo e validação correspondente no código atual.
- **Parcial:** existe parte do fluxo, mas faltam campos, automação ou critério.
- **Pendente:** requisito ainda não foi implementado ou precisa de definição.
- **A validar:** o texto exige decisão de negócio, jurídica ou de produto antes
  de qualquer implementação.

## Requisitos funcionais

| ID | Requisito | Status atual | Evidência / observação |
| --- | --- | --- | --- |
| RF-01 | Verificar maioridade, capacidade civil e CNH definitiva compatível e válida há ao menos dois anos antes da locação. | Parcial | O fluxo contratual exige 21 anos e CNH válida. A data de primeira emissão da CNH e a validação de capacidade civil não possuem campo/processo próprio. |
| RF-02 | Exigir cartão de crédito do titular como garantia/caução. | A validar | A base atual aceita `CARTAO_CREDITO`, `PIX`, `DINHEIRO` e `BOLETO` para caução. Tornar cartão exclusivo muda uma regra existente. |
| RF-03 | Cobrar em ciclos de 24 horas, com tolerância de 59 minutos. | Parcial | A regra está prevista na cláusula 5 do contrato; a apuração automática de atraso/tolerância deve ser confirmada no fluxo financeiro. |
| RF-04 | Confrontar combustível na devolução com o registrado na retirada e cobrar diferença negativa e conveniência. | Parcial | O contrato prevê a regra; o nível de combustível ainda não é persistido como campo estrutural de retirada/devolução. |
| RF-05 | Catalogar a proteção contratada e delimitar a responsabilidade por danos/sinistros. | Parcial | Há preparação contratual, franquia e sinistros; a modalidade estruturada de proteção deve ser consolidada. |
| RF-06 | Exigir CPF, RG, CNH, endereço e contatos no cadastro do locatário. | Implementado | Cadastro e emissão contratual validam os campos institucionais necessários. |
| RF-07 | Restringir o acesso operacional a funcionários autenticados e autorizados. | Implementado | JWT, perfil de funcionário e autorização por rota estão presentes. |
| RF-08 | Incorporar IA para automação de rotinas de suporte e etapas contratuais. | Pendente | Não há integração Gemini efetiva no código. Casos de uso, dados permitidos, supervisão humana e métricas precisam ser definidos. |
| RF-09 | Permitir ao locatário solicitar cancelamento pelo painel individual. | Implementado | Há cancelamento de reserva sujeito a estado, titularidade e estorno quando aplicável. |
| RF-10 | Avaliar arrependimento em até 7 dias para transações eletrônicas e automatizar reembolso/estorno quando cabível. | Pendente | Depende da RN-14, da data de formalização, do provedor de pagamento e de validação jurídica/operacional. |

## Regras de negócio

| ID | Regra | Status atual | Critério de aceite resumido |
| --- | --- | --- | --- |
| RN-01 | Condutor deve ter no mínimo 21 anos, capacidade jurídica e CNH definitiva há pelo menos dois anos. | Parcial | Bloquear emissão/retirada quando idade, validade ou primeira emissão não satisfizerem a política aprovada. |
| RN-02 | Caução somente em cartão de crédito do titular. | A validar | Após aprovação jurídica e de produto, rejeitar PIX, dinheiro e boleto como caução; requer migração de fluxo e comunicação contratual. |
| RN-03 | Diária corresponde a 24 horas, com tolerância de 59 minutos. | Parcial | Não cobrar período de tolerância; após ele, aplicar apenas a cobrança previamente divulgada. |
| RN-04 | Combustível devolvido deve equivaler ao combustível de retirada. | Parcial | Registrar ambos os níveis em vistoria e gerar débito apenas com critério e evidência. |
| RN-05 | Proteção contratada delimita cobertura, exclusões, franquia e responsabilidades. | Parcial | Exibir proteção aceita e vincular sua aplicação a cada sinistro. |
| RN-07 | Cadastro exige identificação, habilitação, endereço e contatos verificáveis. | Implementado | Impedir cadastro/emissão sem campos obrigatórios e manter rastreabilidade. |
| RN-08 | Acesso administrativo requer credenciais de funcionário e permissão adequada. | Implementado | Rotas administrativas devem rejeitar cliente, funcionário inativo e administrador sem nível suficiente. |
| RN-10 | Danos atribuíveis a uso indevido devem ser apurados, evidenciados e cobrados conforme contrato e lei. | Parcial | Não gerar cobrança automática sem vistoria, evidência, oportunidade de contestação e proteção aplicável. |
| RN-11 | Em locações prolongadas, veículo deve ser apresentado para revisão, com tolerância máxima de 48 horas. | Parcial | O contrato contém esta regra; a periodicidade deve seguir a programação de manutenção aprovada, não uma regra semanal fixa sem definição técnica. |
| RN-12 | Reserva deve ocorrer com antecedência mínima de 24 horas, salvo retirada presencial autorizada. | A validar | A cláusula atual menciona preferência de sete dias, sem impedir reserva posterior. Definir a política única antes de mudar o serviço. |
| RN-13 | Débitos vencidos em até 30 dias recebem os encargos legalmente permitidos. | A validar | Juros, multa e correção já constam do contrato. **Não implementar apreensão, busca ou medida coercitiva automática**: recuperação de posse deve seguir meios lícitos, processo aprovado e legislação aplicável. |
| RN-14 | Arrependimento/rescisão digital em até sete dias quando houver contratação eletrônica e hipótese legal. | Pendente | Determinar elegibilidade, cálculo proporcional, integração de estorno e auditoria da decisão. |
| RN-15 | Verificar formato e domínio do e-mail cadastrado. | Parcial | O formato é validado; verificação de posse do e-mail exige fluxo de confirmação sem enumeração de contas. |

## Requisitos não funcionais

### Segurança e privacidade

| ID | Requisito | Status atual | Critério de aceite resumido |
| --- | --- | --- | --- |
| RNF-01 | Usar HTTPS/TLS em trânsito. | Parcial | Exigir TLS no ambiente publicado e redirecionar/bloquear tráfego inseguro no proxy de produção. |
| RNF-02 | Armazenar senhas com hash seguro e atual. | Implementado | Nunca persistir ou retornar senha em texto claro; usar o hash configurado pelo Werkzeug e testar troca/recuperação. |
| RNF-03 | Validar e normalizar entradas. | Implementado | Rejeitar formatos inválidos de CPF, CNH, datas, dinheiro e identificadores. |
| RNF-04 | Proteger dados pessoais conforme LGPD. | Parcial | Aplicar mínimo privilégio, cifra de evidências contratuais, aviso de privacidade e retenção aprovada. |
| RNF-05 | Prevenir SQL injection, XSS, CSRF e ataques correlatos. | Parcial | Usar parâmetros SQL, validação de allowlist, saída escapada e revisão de CSRF conforme autenticação/cookies utilizados. |
| RNF-06 | Manter logs/auditoria de ações críticas. | Implementado | Registrar emissão/acesso contratual, ações administrativas e eventos relevantes sem segredos. |
| RNF-07 | Retornar mensagens seguras sem detalhes internos. | Implementado | Erros da API não devem revelar SQL, stack trace, tokens ou credenciais. |

### Desempenho e escalabilidade

| ID | Requisito | Status atual | Critério de aceite resumido |
| --- | --- | --- | --- |
| RNF-08 | Permitir crescimento de usuários e operações. | Parcial | Usar serviços modulares, pool de conexões e migrações reexecutáveis; medir sob carga antes de escalar. |
| RNF-09 | Usar índices adequados no banco. | Parcial | Validar índices por plano de consulta e volume representativo; não presumir desempenho sem medição. |
| RNF-10 | Manter resposta ágil sob concorrência. | Pendente | Definir metas de p95/p99 e executar carga apenas em ambiente isolado. |

### Confiabilidade e integridade

| ID | Requisito | Status atual | Critério de aceite resumido |
| --- | --- | --- | --- |
| RNF-11 | Executar backups e permitir recuperação. | Pendente | Definir responsável, frequência, retenção, criptografia e teste periódico de restauração. |
| RNF-12 | Garantir ACID em reservas e pagamentos. | Implementado | Operações críticas devem usar transação, locks, idempotência e rollback testado em MySQL. |
| RNF-13 | Validar identidade na recuperação de acesso. | Parcial | O processo atual usa e-mail e código de uso único; CPF adicional somente deve ser exigido após avaliação de segurança e usabilidade. |

### Usabilidade e manutenibilidade

| ID | Requisito | Status atual | Critério de aceite resumido |
| --- | --- | --- | --- |
| RNF-14 | Interface responsiva em celular, tablet e desktop. | Parcial | O cadastro foi validado em largura Android de 360 px sem overflow; ampliar a matriz de dispositivos e telas antes de considerar o requisito concluído. |
| RNF-15 | Código modular e sustentável. | Parcial | Manter blueprints, serviços, testes, lint e CI; tratar a cobertura medida de 42% como linha de base a elevar. |

## Dependências e decisões pendentes

1. Aprovar juridicamente RN-02, RN-13 e RN-14 antes de alterar caução,
   cobrança ou recuperação de veículo.
2. Definir quais rotinas a IA de RF-08 poderá executar, quais dados poderá
   acessar, quando exigirá revisão humana e como será auditada.
3. Definir política única para antecedência de reserva (RN-12) e periodicidade
   de revisão (RN-11).
4. Definir metas mensuráveis para RNF-10, estratégia de backup para RNF-11 e
   plano de elevação de cobertura para RNF-15.

## Relação com testes

Os testes e resultados já executados estão em
[TESTES_AUTOMATIZADOS.md](TESTES_AUTOMATIZADOS.md). Todo requisito que mudar
uma regra aprovada deve receber cenário positivo, negativo e de autorização
antes de entrar em produção.
