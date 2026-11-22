-- LocaJá - instalação completa para MySQL 8+
-- Execute em um banco novo. Este arquivo não deve ser usado sobre um banco
-- que já contenha dados de produção.

CREATE DATABASE IF NOT EXISTS `loca_ja`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE `loca_ja`;

SET NAMES utf8mb4;
SET time_zone = '+00:00';

SOURCE ../loca_ja.sql;

ALTER TABLE cliente
  ADD COLUMN versao_token INT NOT NULL DEFAULT 0,
  ADD COLUMN documentos_enviados TINYINT(1) NOT NULL DEFAULT 0,
  ADD COLUMN cnh_categoria VARCHAR(4) NULL;

ALTER TABLE funcionario
  ADD COLUMN versao_token INT NOT NULL DEFAULT 0;

ALTER TABLE motocicleta
  ADD COLUMN id_modelo INT NULL;

ALTER TABLE anuncio_moto
  ADD COLUMN id_modelo INT NULL,
  ADD COLUMN fotos_json JSON NULL;

ALTER TABLE locacao
  ADD COLUMN id_anuncio VARCHAR(80) NULL;

SOURCE ../migrations/001_operacional.sql;
SOURCE ../migrations/002_contratos_assinados.sql;
SOURCE ../migrations/005_extras_locacao.sql;

ALTER TABLE equipamento_extra ADD COLUMN fotos_json JSON NULL;

-- O dump consolidado possui as tabelas legadas. Estes campos e indices ligam
-- essa estrutura ao Checkout Pro sem armazenar numero, validade ou CVV.
ALTER TABLE pagamento
  ADD COLUMN chave_idempotencia VARCHAR(80) NOT NULL,
  ADD COLUMN criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ADD COLUMN confirmado_em DATETIME NULL,
  ADD COLUMN preferencia_id VARCHAR(150) NULL,
  MODIFY COLUMN status ENUM('PENDENTE','CONFIRMADO','CANCELADO','ESTORNADO')
    NOT NULL DEFAULT 'PENDENTE',
  MODIFY COLUMN codigo_transacao VARCHAR(150) NULL,
  ADD UNIQUE KEY uk_pagamento_idempotencia
    (id_locacao, chave_idempotencia),
  ADD UNIQUE KEY uk_pagamento_transacao (codigo_transacao),
  ADD UNIQUE KEY uk_pagamento_preferencia (preferencia_id);

ALTER TABLE sinistro
  ADD COLUMN criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP;

ALTER TABLE pagamento
  ADD COLUMN ambiente VARCHAR(10) NOT NULL DEFAULT 'test',
  ADD COLUMN status_externo VARCHAR(20) NULL,
  ADD COLUMN valor_aprovado DECIMAL(12,2) NULL,
  ADD COLUMN moeda VARCHAR(3) NULL,
  ADD COLUMN taxa DECIMAL(10,2) NULL,
  ADD COLUMN data_criacao TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
  ADD COLUMN data_atualizacao TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP;

ALTER TABLE motocicleta
  ADD CONSTRAINT fk_moto_modelo
  FOREIGN KEY (id_modelo) REFERENCES modelo_motocicleta(id_modelo)
  ON DELETE RESTRICT;

ALTER TABLE anuncio_moto
  ADD CONSTRAINT fk_anuncio_modelo
  FOREIGN KEY (id_modelo) REFERENCES modelo_motocicleta(id_modelo)
  ON DELETE RESTRICT;

ALTER TABLE locacao
  ADD CONSTRAINT fk_locacao_anuncio
  FOREIGN KEY (id_anuncio) REFERENCES anuncio_moto(id_anuncio)
  ON DELETE RESTRICT;

ALTER TABLE cliente
  ADD CONSTRAINT fk_cliente_analista
  FOREIGN KEY (id_funcionario_analise) REFERENCES funcionario(id_funcionario)
  ON DELETE RESTRICT;

CREATE INDEX idx_locacao_disponibilidade
  ON locacao (id_motocicleta,status_locacao,data_hora_inicio,data_hora_devolucao_prevista);

CREATE TABLE IF NOT EXISTS schema_migration (
  version VARCHAR(100) PRIMARY KEY,
  checksum CHAR(64) NOT NULL,
  applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO schema_migration (version, checksum) VALUES
 ('000_compatibilidade_producao','6e10e744ed11ddc71eb50551ce8d3cb8d783157e8905d00b8309e348f6d26e1d'),
 ('001_operacional','0ee21f9cd178a4a07896aa96753f3861b40b7a2e0a36a492d5ca74eb6f3d7d8b'),
 ('002_contratos_assinados','0ba3b7f5e5af9f0cc072e398db325c92121400cc9adce020a6fca557b0a65a07'),
 ('003_motivo_rejeicao','47f628644a38f04e258d38eafba15910b1905a7163277cb1db56c2f50cb57d77'),
 ('004_pagamentos_financeiro','558848341d083636f91038081c91ebec01fb676b54c55a1f2424bda81a93b897'),
 ('005_extras_locacao','1f9cef92b26318051be929afccb8d47bfd772604decc696cca76189823f45a5d'),
 ('006_reparo_pagamentos_checkout','beab9913df74f223cb3bb0caead018750f98d0e29adb8008ce92c059b2dfad14'),
 ('007_preferencia_pagamento','8ac4c6729d11f288afbf134eeb3cec8cf3747165cd260e28072fb49fcebae14d'),
 ('008_fotos_equipamentos','315d9f4c480ff9fab8e5519d5b352a0bd9eed2023bc68425c8e180c23f514e27')
ON DUPLICATE KEY UPDATE checksum=VALUES(checksum);
