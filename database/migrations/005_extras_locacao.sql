CREATE TABLE IF NOT EXISTS equipamento_extra (
 id_extra INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
 codigo VARCHAR(40) NOT NULL,
 nome VARCHAR(100) NOT NULL,
 descricao VARCHAR(255) NULL,
 valor_diaria DECIMAL(10,2) NOT NULL,
 quantidade_total INT NOT NULL DEFAULT 0,
 ativo TINYINT(1) NOT NULL DEFAULT 1,
 criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 atualizado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 UNIQUE KEY uk_equipamento_extra_codigo (codigo),
 CHECK (valor_diaria >= 0),
 CHECK (quantidade_total >= 0)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS locacao_extra (
 id_locacao INT NOT NULL,
 id_extra INT NOT NULL,
 quantidade INT NOT NULL,
 valor_diaria DECIMAL(10,2) NOT NULL,
 valor_total DECIMAL(10,2) NOT NULL,
 PRIMARY KEY (id_locacao, id_extra),
 CONSTRAINT fk_locacao_extra_locacao FOREIGN KEY (id_locacao)
   REFERENCES locacao(id_locacao) ON DELETE RESTRICT,
 CONSTRAINT fk_locacao_extra_equipamento FOREIGN KEY (id_extra)
   REFERENCES equipamento_extra(id_extra) ON DELETE RESTRICT,
 CHECK (quantidade > 0),
 CHECK (valor_diaria >= 0),
 CHECK (valor_total >= 0)
) ENGINE=InnoDB;
