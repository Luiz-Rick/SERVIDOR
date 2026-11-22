-- Ponte aditiva da estrutura de produção para 001_operacional.
-- Não seleciona banco e não inclui contas, senhas ou dados de clientes.
-- As colunas/ENUM condicionais são tratados pelo runner production_schema.py.
CREATE TABLE IF NOT EXISTS anuncio_moto (
 id_anuncio VARCHAR(80) NOT NULL,
 nome VARCHAR(150) NOT NULL,
 categoria VARCHAR(80) NOT NULL,
 cilindrada VARCHAR(40) NOT NULL,
 cambio VARCHAR(40) NOT NULL,
 consumo VARCHAR(40) NOT NULL,
 preco_dia DECIMAL(10,2) NOT NULL,
 imagem VARCHAR(255) NOT NULL,
 ano_fabricacao SMALLINT UNSIGNED NOT NULL,
 descricao TEXT NOT NULL,
 indicacao TEXT NOT NULL,
 destaque VARCHAR(80) DEFAULT NULL,
 disponivel_para_aluguel TINYINT(1) NOT NULL DEFAULT 1,
 ativo TINYINT(1) NOT NULL DEFAULT 1,
 data_atualizacao DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 PRIMARY KEY (id_anuncio),
 KEY idx_anuncio_moto_ativo (ativo)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
