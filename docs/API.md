# Contratos operacionais

Dinheiro é **string decimal** (ex.: "79.90") em JSON. Cálculos usam Decimal e
persistência DECIMAL; não usar float no backend. Datas são ISO 8601, UTC;
sem timezone explícito significa UTC. Precisão de DATETIME: segundos.
CPF/CNH novos têm verificadores validados; isso não substitui autenticidade documental.

## Autenticação

- POST /auth/cadastro recebe o JSON aninhado já usado pelo Flutter. Retorna
  id_cliente/upload_token. Repetição de cadastro PENDENTE com mesma senha retoma
  documentos e retorna 200; dados não são sobrescritos.
- POST /auth/cadastro/retomar: email/senha de cliente PENDENTE; novo upload_token.
- POST /auth/fotos/<id>: multipart das três fotos; exige token de upload.
- POST /auth/login: email/senha. Retorna access_token, tipo_usuario e usuario
  (id/nome/email/perfil). APROVADO e ATIVO possuem os mesmos direitos de acesso.
  PENDENTE somente envia documentos; INATIVO/BLOQUEADO/REJEITADO não acessam.
- GET /auth/me: cliente autenticado, JSON compatível com PerfilAutenticado.
- GET /auth/sessoes: somente sessão representada pelo token atual (não é inventário
  de todos os dispositivos).
- POST /auth/logout: revoga jti.
- POST /auth/senha: senha_atual/nova_senha; revoga todas as sessões do usuário.
- POST /auth/recuperacao: email. Resposta genérica; código por SMTP, sem retorno/log.
- POST /auth/recuperacao/validar: email/token de seis dígitos.
- POST /auth/recuperacao/confirmar (alias PUT /auth/atualizaSenha):
  email/token/nova_senha. Código só funciona para a conta destinatária, por 15 min;
  cinco erros bloqueiam o desafio da conta, inclusive entre IPs diferentes.
  Consumo atômico, uso único e revogação de sessões ao trocar senha.

Tokens de upload duram 15 min e não acessam rotas de conta. Tokens de acesso duram
uma hora, exigem finalidade acesso, jti e versão; bloqueio/exclusão lógica ou troca
de senha invalida o acesso. Tokens antigos sem essas claims exigem novo login.

## Rotas e permissões

| Recurso | Operações | Permissão |
| --- | --- | --- |
| /clientes e /clientes/<id> | GET; PUT; DELETE lógico | Próprio cliente ou equipe; identidade/CNH só administrador |
| /admin/cadastros | GET; PUT /<id>/status; GET documentos | Administrador ativo; aprovação exige documentos completos |
| /admin/dashboard | GET | Administrador ativo |
| /funcionarios e /funcionarios/<id> | GET; POST com senha (não senha_hash) | Administrador; hash nunca retornado |
| /modelos | GET; POST | Leitura autenticada; criação por administrador |
| /motocicletas e /motocicletas/<id> | GET; POST; PUT /<id>/modelo | Leitura por equipe; criação/vínculo por administrador |
| /catalogo-motos | GET; POST; DELETE /<id> | Leitura pública; escrita por administrador |
| /catalogo-motos/<id>/disponibilidade | GET com datas do período | Público; retorna apenas contagem, sem placa |
| /reservas | GET; GET /<id>; POST; PUT /<id>/cancelar | Próprio cliente/equipe |
| /reservas/<id>/aprovar | PUT | Equipe |
| /locacoes | GET; GET /<id>; POST; PUT /<id>/status | Consulta própria/equipe; escrita de contrato por equipe |
| /pagamentos | GET; POST; PUT /<id>/cancelar | Próprio cliente/equipe; cancelamento apenas PENDENTE |
| /pagamentos/webhook | POST | Assinatura externa válida, não JWT de cliente |
| /devolucoes | GET; POST | Consulta própria/equipe; registro por equipe |
| /manutencoes | GET; POST; PUT /<id>/status | Equipe |
| /sinistros | GET; POST | Cliente titular relata; avaliação financeira só equipe |
| /ia/status | GET | Público; informa apenas se o provedor Gemini está configurado |
| /ia/chat | POST | Público, somente informativo; limite de 20 chamadas/minuto por IP |

`POST /ia/chat` recebe `{ "pergunta": "..." }` (até 2.000 caracteres) e retorna
`{ "resposta": "...", "escopo": "informativo" }`. A LocaAI consulta apenas
catálogo e equipamentos ativos. Não executa reservas, pagamentos, contratos,
assinaturas nem alterações de cadastro/status. Sem `GEMINI_API_KEY`, a rota retorna
503 sem expor detalhes do provedor.

Listagens de clientes/motos/contratos/eventos limitam a 500 registros. Paginação
completa deve ser adicionada antes de ultrapassar esse volume operacional.

## Reserva e contrato

Exemplo para POST /reservas:

```json
{
  "id_anuncio": "cg-160",
  "data_hora_inicio": "2027-01-01T12:00:00Z",
  "data_hora_devolucao_prevista": "2027-01-03T12:00:00Z"
}
```

A API escolhe unidade do mesmo id_modelo. Operações da equipe podem informar
id_motocicleta/id_cliente diretamente. Reserva já define uma unidade para impedir
overbooking; retornar 409 se não houver disponibilidade. Cliente só reserva para si.

Reservas são registros de locacao, sem duplicação: POST /locacoes com id_reserva
confirma o mesmo registro; sem id_reserva, cria contrato/reserva direto com
id_cliente, id_motocicleta e datas. Código é gerado no servidor. Tarifas recebidas
na requisição não prevalecem sobre o cadastro da unidade/anúncio.

Estados:
RESERVA_PENDENTE -> RESERVA_CONFIRMADA -> EM_ANDAMENTO ->
DEVOLVIDA_EM_ANALISE -> FINALIZADA (ou COM_PENDENCIA_FINANCEIRA -> FINALIZADA).
Reservas podem ser CANCELADA, exceto se houver pagamento confirmado sem estorno.
Retirada exige período vigente, unidade livre, pagamento confirmado suficiente e
contrato assinado com análise facial concluída e integridade/vínculo verificados.

## Documento contratual e assinatura

Fluxo completo e configuração em [CONTRATOS_ASSINATURA.md](CONTRATOS_ASSINATURA.md).
`POST /contratos/locacoes/<id>/documento` emite ou recupera o mesmo documento,
obtendo os campos do banco. Só titular/equipe podem acessar. A equipe deve
completar a configuração da locadora e as condições/vistoria previamente.

`POST /contratos/documentos/<id>/assinar` recebe `sha256_documento`, `aceito: true`,
`senha`, `foto_base64` e `localizacao` com latitude, longitude, precisao_metros e
capturada_em ISO UTC. A localização deve ter até cinco minutos. A imagem aceita
JPEG/PNG/WebP até 5 MB e é normalizada antes da cifra. O retorno 202 indica
EM_ANALISE, sem afirmar assinatura concluída ou prova de vida.

Administrador decide `PUT /contratos/assinaturas/<id>/analise`, com `aprovado`,
`motivo` e, ao aprovar, `comparacao_documento_confirmada: true`. Aprovação gera
PDF, manifesto Ed25519 e outbox de e-mail na mesma transação. O cliente baixa em
`GET /contratos/documentos/<id>/pdf?assinado=true`; recebe 409 enquanto pendente.
Fotos só são lidas por administrador, com justificativa e auditoria, nunca por URL
pública. A senha e o hash da senha não são anexados ao documento.

POST /devolucoes: id_locacao, quilometragem_final e, opcionalmente, valor_avarias,
valor_adicional_atraso_km, observacoes_devolucao. Encargos exigem justificativa
e funcionário. A unidade fica bloqueada durante análise física; conclusão libera
conforme outros contratos/manutenções. Quilometragem não pode regredir.

## Pagamentos

POST /pagamentos recebe id_locacao, valor, forma_pagamento e
Idempotency-Key no header (ou chave_idempotencia no JSON). Reuso da chave com
dados iguais devolve mesmo id; dados diferentes retornam 409. Total de pagamentos
pendentes/confirmados não pode superar saldo contratado.

O adaptador externo POST /pagamentos/webhook recebe:
id_pagamento, valor, moeda="BRL", status="CONFIRMADO", codigo_transacao.
X-Payment-Signature deve ser hex HMAC-SHA256 dos bytes exatos do corpo, usando
PAYMENTS_WEBHOOK_SECRET. Integração direta com um provedor ainda é necessária;
esse contrato não comprova, por si, recebimento em uma conta bancária real.
Replays são idempotentes; valor/transação incompatíveis são rejeitados.

## Mudanças de compatibilidade

Recuperação agora exige email nas etapas de validação/confirmação; Flutter
atualizado junto. Valores decimais do catálogo/contratos agora são strings;
consumidores Flutter ajustados. Listas operacionais novas usam envelopes
reservas/pagamentos/devolucoes/sinistros; listas de clientes, modelos, motos e
funcionários conservam arrays. Reservas/devoluções retornam alias id_reserva/
id_devolucao apontando para id_locacao. Não representam outra tabela.
