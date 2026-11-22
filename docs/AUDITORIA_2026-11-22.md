# Auditoria técnica — 22/11/2026

## Causa do erro no GitHub Actions

O erro ocorria no `actions/checkout@v4`, antes de qualquer teste Python ou
MySQL. O workflow tentava consultar `Luiz-Rick/database`; esse repositório não
é uma dependência necessária do backend atual e a API do GitHub respondia
`Not Found`. O checkout do schema foi removido do pipeline. O banco de CI agora
é um MySQL 8 efêmero, inicializado pelo próprio workflow, e o schema versionado
fica em `database/` dentro deste repositório.

O aviso do Gitleaks era outro problema independente: o placeholder vazio de
`MERCADOPAGO_ACCESS_TOKEN` em `.env.example` foi marcado explicitamente como
exemplo não secreto. Nenhuma credencial real foi adicionada ao Git.

## Correções aplicadas nesta rodada

- Resposta HTTP 401 agora encerra o JWT local, limpa o estado de perfil e
  redireciona para a página pública com a mensagem “Sua sessão expirou. Entre
  novamente para continuar.”
- Respostas 403 continuam sendo tratadas como acesso negado, sem confundir
  permissão insuficiente com expiração.
- O shell Flutter não mantém SnackBars antigos em fila ao trocar de página,
  fazer logout ou expirar a sessão. As mensagens passaram a ser flutuantes e
  discretas.
- O backend rejeita alteração do e-mail pelo endpoint de perfil, mantendo-o
  somente leitura e preservando a autorização no servidor.
- O backend continua validando disponibilidade, datas, CNH, titularidade e
  concorrência das reservas; a regra de no máximo 90 dias não foi removida.

## Evidências

- Frontend: `flutter test test/auth_api_test.dart test/widget_test.dart` — 35
  testes aprovados.
- Backend: `python -m unittest tests.test_clientes_schema -v` — 17 testes
  aprovados.
- `git diff --check` — sem erros.
- Commits publicados:
  - frontend: `696f836` e `b27e559`;
  - backend: `0bba034`.

## Limites atuais

O atendimento Gemini, a central persistente de notificações e o fluxo completo
de Checkout Pro/PIX/cartão ainda não devem ser considerados concluídos: exigem
configuração de produção, contratos de API, migrações e testes de homologação.
O Mercado Pago existente permanece protegido contra confirmação financeira por
redirecionamento; a confirmação deve vir do webhook validado no backend.

Antes de publicar no Railway, faça backup do MySQL, configure as variáveis de
ambiente sem gravá-las no Git e acompanhe a execução do workflow acionado pelos
commits acima.
