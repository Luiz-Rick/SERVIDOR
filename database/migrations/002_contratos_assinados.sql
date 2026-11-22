-- Documentos/evidências usam envelopes AES-256-GCM; chaves ficam fora do banco.
CREATE TABLE IF NOT EXISTS contrato_configuracao (
 id_configuracao INT PRIMARY KEY,
 dados_cifrados LONGBLOB NOT NULL,
 id_funcionario INT NOT NULL,
 atualizado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY (id_funcionario) REFERENCES funcionario(id_funcionario) ON DELETE RESTRICT,
 CHECK (id_configuracao=1)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contrato_preparacao (
 id_locacao INT PRIMARY KEY,
 dados_cifrados LONGBLOB NOT NULL,
 id_funcionario INT NOT NULL,
 atualizado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY (id_funcionario) REFERENCES funcionario(id_funcionario) ON DELETE RESTRICT,
 FOREIGN KEY (id_locacao) REFERENCES locacao(id_locacao) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contrato_documento (
 id_documento CHAR(32) PRIMARY KEY,
 id_locacao INT NOT NULL,
 versao_template VARCHAR(80) NOT NULL,
 documento_cifrado LONGBLOB NOT NULL,
 sha256_documento CHAR(64) NOT NULL,
 criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE KEY uk_documento_locacao (id_locacao),
 FOREIGN KEY (id_locacao) REFERENCES locacao(id_locacao) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contrato_assinatura (
 id_assinatura CHAR(32) PRIMARY KEY,
 id_documento CHAR(32) NOT NULL,
 status ENUM('EM_ANALISE','REJEITADA','ASSINADO') NOT NULL DEFAULT 'EM_ANALISE',
 foto_cifrada LONGBLOB NOT NULL,
 evidencia_cifrada LONGBLOB NOT NULL,
 pdf_cifrado LONGBLOB NULL,
 manifesto_cifrado LONGBLOB NULL,
 sha256_pdf CHAR(64) NULL,
 codigo_validacao_hash CHAR(64) NULL,
 metodo_validacao VARCHAR(50) NULL,
 id_funcionario_analise INT NULL,
 motivo_analise VARCHAR(500) NULL,
 recebido_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 analisado_em DATETIME NULL,
 KEY idx_assinatura_documento (id_documento,recebido_em),
 KEY idx_assinatura_fila (status,recebido_em),
 UNIQUE KEY uk_contrato_codigo_validacao (codigo_validacao_hash),
 FOREIGN KEY (id_documento) REFERENCES contrato_documento(id_documento) ON DELETE RESTRICT,
 FOREIGN KEY (id_funcionario_analise) REFERENCES funcionario(id_funcionario) ON DELETE RESTRICT,
 CHECK (status <> 'ASSINADO' OR (pdf_cifrado IS NOT NULL AND manifesto_cifrado IS NOT NULL AND sha256_pdf IS NOT NULL AND codigo_validacao_hash IS NOT NULL AND analisado_em IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contrato_email (
 id_email CHAR(32) PRIMARY KEY,
 id_assinatura CHAR(32) NOT NULL,
 status ENUM('PENDENTE','ENVIANDO','ENVIADO') NOT NULL DEFAULT 'PENDENTE',
 tentativas INT NOT NULL DEFAULT 0,
 proxima_tentativa DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 lease_ate DATETIME NULL,
 lease_token CHAR(32) NULL,
 enviado_em DATETIME NULL,
 UNIQUE KEY uk_email_assinatura (id_assinatura),
 KEY idx_email_fila (status,proxima_tentativa),
 FOREIGN KEY (id_assinatura) REFERENCES contrato_assinatura(id_assinatura) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS contrato_acesso (
 id_acesso BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 id_assinatura CHAR(32) NULL,
 id_documento CHAR(32) NOT NULL,
 tipo_usuario VARCHAR(20) NOT NULL,
 id_usuario INT NOT NULL,
 acao VARCHAR(50) NOT NULL,
 justificativa VARCHAR(500) NULL,
 criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 KEY idx_contrato_acesso_documento (id_documento,criado_em),
 FOREIGN KEY (id_documento) REFERENCES contrato_documento(id_documento) ON DELETE RESTRICT,
 FOREIGN KEY (id_assinatura) REFERENCES contrato_assinatura(id_assinatura) ON DELETE RESTRICT
) ENGINE=InnoDB;
