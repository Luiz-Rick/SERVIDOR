CREATE TABLE IF NOT EXISTS modelo_motocicleta (
 id_modelo INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 marca VARCHAR(50) NOT NULL, modelo VARCHAR(100) NOT NULL,
 categoria VARCHAR(80) NOT NULL, cilindrada VARCHAR(40) NOT NULL,
 ano_modelo SMALLINT UNSIGNED NOT NULL,
 valor_diaria DECIMAL(10,2) NOT NULL,
 status ENUM('ATIVO','INATIVO') NOT NULL DEFAULT 'ATIVO',
 UNIQUE KEY uk_modelo (marca,modelo,ano_modelo),
 CHECK (valor_diaria >= 0)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS token_recuperacao (
 id_token INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 id_cliente INT NULL, id_funcionario INT NULL,
 token_hash CHAR(64) NOT NULL, criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 expira_em DATETIME NOT NULL, utilizado_em DATETIME NULL,
 tentativas INT NOT NULL DEFAULT 0,
 UNIQUE KEY uk_recuperacao_hash (token_hash),
 KEY idx_recuperacao_cliente (id_cliente,criado_em),
 KEY idx_recuperacao_funcionario (id_funcionario,criado_em),
 FOREIGN KEY (id_cliente) REFERENCES cliente(id_cliente) ON DELETE RESTRICT,
 FOREIGN KEY (id_funcionario) REFERENCES funcionario(id_funcionario) ON DELETE RESTRICT,
 CHECK ((id_cliente IS NULL) <> (id_funcionario IS NULL)),
 CHECK (tentativas >= 0)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS sessao_revogada (
 jti VARCHAR(80) NOT NULL PRIMARY KEY, expira_em DATETIME NOT NULL
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS pagamento (
 id_pagamento INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 id_locacao INT NOT NULL, valor DECIMAL(10,2) NOT NULL,
 forma_pagamento ENUM('PIX','CARTAO_CREDITO','DINHEIRO','BOLETO') NOT NULL,
 status ENUM('PENDENTE','CONFIRMADO','CANCELADO','ESTORNADO') NOT NULL DEFAULT 'PENDENTE',
 chave_idempotencia VARCHAR(80) NOT NULL,
 codigo_transacao VARCHAR(150) NULL, descricao VARCHAR(255) NULL,
 criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 confirmado_em DATETIME NULL,
 UNIQUE KEY uk_pagamento_idempotencia (id_locacao,chave_idempotencia),
 UNIQUE KEY uk_pagamento_transacao (codigo_transacao),
 FOREIGN KEY (id_locacao) REFERENCES locacao(id_locacao) ON DELETE RESTRICT,
 CHECK (valor > 0),
 CHECK (status <> 'CONFIRMADO' OR (codigo_transacao IS NOT NULL AND confirmado_em IS NOT NULL))
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS sinistro (
 id_sinistro INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 id_locacao INT NOT NULL,
 tipo_sinistro ENUM('ACIDENTE','FURTO','ROUBO','AVARIA','OUTRO') NOT NULL,
 descricao TEXT NOT NULL, local_ocorrencia VARCHAR(255) NULL,
 valor_prejuizo DECIMAL(10,2) NOT NULL DEFAULT 0,
 valor_franquia DECIMAL(10,2) NOT NULL DEFAULT 0,
 status ENUM('ABERTO','EM_ANALISE','ENCERRADO') NOT NULL DEFAULT 'ABERTO',
 observacoes TEXT NULL, criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY (id_locacao) REFERENCES locacao(id_locacao) ON DELETE RESTRICT,
 CHECK (valor_prejuizo >= 0 AND valor_franquia >= 0)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS limite_requisicao (
 chave CHAR(64) NOT NULL PRIMARY KEY,
 janela BIGINT NOT NULL, tentativas INT NOT NULL
) ENGINE=InnoDB;
