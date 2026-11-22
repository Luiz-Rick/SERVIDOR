-- =====================================================================
-- BANCO DE DADOS: loca_ja (Arquitetura Padronizada e Sem Ambiguidade)
-- SGBD: MySQL 8.0+ | Charset: utf8mb4 | Collation: utf8mb4_unicode_ci
-- =====================================================================

-- O Aiven já fornece o banco defaultdb; não recrie o banco neste script.


SET NAMES utf8mb4;
SET TIME_ZONE = '+00:00';

CREATE TABLE IF NOT EXISTS `anuncio_moto` (
  `id_anuncio` varchar(80) NOT NULL,
  `nome` varchar(150) NOT NULL,
  `categoria` varchar(80) NOT NULL,
  `cilindrada` varchar(40) NOT NULL,
  `cambio` varchar(40) NOT NULL,
  `consumo` varchar(40) NOT NULL,
  `preco_dia` decimal(10,2) NOT NULL,
  `imagem` varchar(255) NOT NULL,
  `ano_fabricacao` smallint unsigned NOT NULL,
  `descricao` text NOT NULL,
  `indicacao` text NOT NULL,
  `destaque` varchar(80) DEFAULT NULL,
  `disponivel_para_aluguel` tinyint(1) NOT NULL DEFAULT 1,
  `ativo` tinyint(1) NOT NULL DEFAULT 1,
  `data_atualizacao` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_anuncio`),
  KEY `idx_anuncio_moto_ativo` (`ativo`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;



-- =====================================================================
-- 1. TABELA: cliente (Unifica cliente + endereco + dados de CNH)
-- =====================================================================
CREATE TABLE `cliente` (
  `id_cliente` int NOT NULL AUTO_INCREMENT,
  `nome_cliente` varchar(150) NOT NULL,
  `cpf` char(11) NOT NULL,
  `rg` varchar(20) NOT NULL,
  `cnh_numero` varchar(15) DEFAULT NULL,
  `cnh_validade` date DEFAULT NULL,
  `data_nascimento` date NOT NULL,
  `telefone` varchar(20) NOT NULL,
  `email` varchar(150) NOT NULL,
  `senha_hash` varchar(255) NOT NULL,
  `nome_contato_emergencia` varchar(100) DEFAULT NULL,
  `telefone_contato_emergencia` varchar(20) DEFAULT NULL,
  -- Endereço integrado (relação 1:1)
  `cep` varchar(9) NOT NULL,
  `logradouro` varchar(150) NOT NULL,
  `numero_endereco` varchar(10) NOT NULL,
  `complemento` varchar(100) DEFAULT NULL,
  `cidade` varchar(100) NOT NULL,
  `uf` char(2) NOT NULL,
  -- Controle
  `status_cliente` enum('PENDENTE','APROVADO','REJEITADO','ATIVO','INATIVO','BLOQUEADO') NOT NULL DEFAULT 'PENDENTE',
  `data_analise` datetime DEFAULT NULL,
  `id_funcionario_analise` int DEFAULT NULL,
  `motivo_rejeicao` varchar(500) DEFAULT NULL,
  `data_cadastro` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_cliente`),
  UNIQUE KEY `uk_cliente_cpf` (`cpf`),
  UNIQUE KEY `uk_cliente_email` (`email`),
  UNIQUE KEY `uk_cliente_cnh` (`cnh_numero`),
  KEY `idx_cliente_status` (`status_cliente`),
  KEY `idx_cliente_analise` (`id_funcionario_analise`),
  CONSTRAINT `chk_cliente_cpf_len` CHECK ((char_length(`cpf`) = 11)),
  CONSTRAINT `chk_cliente_uf_len` CHECK ((char_length(`uf`) = 2))
) ENGINE=InnoDB AUTO_INCREMENT=4 DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;



-- =====================================================================
-- 2. TABELA: funcionario (Unifica funcionario + administrador)
-- =====================================================================
CREATE TABLE `funcionario` (
  `id_funcionario` int NOT NULL AUTO_INCREMENT,
  `nome_funcionario` varchar(150) NOT NULL,
  `cpf` char(11) NOT NULL,
  `email` varchar(150) NOT NULL,
  `senha_hash` varchar(255) NOT NULL,
  `telefone` varchar(20) DEFAULT NULL,
  `cargo` varchar(80) DEFAULT NULL,
  `perfil` enum('FUNCIONARIO','ADMINISTRADOR') NOT NULL DEFAULT 'FUNCIONARIO',
  -- Atributos exclusivos de Administrador integrados sem ambiguidade
  `nivel_acesso_admin` enum('NENHUM','GERENCIAL','TOTAL') NOT NULL DEFAULT 'NENHUM',
  `data_promocao_admin` datetime DEFAULT NULL,
  -- Controle
  `status_funcionario` enum('ATIVO','INATIVO','BLOQUEADO') NOT NULL DEFAULT 'ATIVO',
  `data_cadastro` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_funcionario`),
  UNIQUE KEY `uk_funcionario_cpf` (`cpf`),
  UNIQUE KEY `uk_funcionario_email` (`email`),
  KEY `idx_funcionario_status` (`status_funcionario`),
  CONSTRAINT `chk_funcionario_cpf_len` CHECK ((char_length(`cpf`) = 11)),
  CONSTRAINT `chk_funcionario_perfil_acesso` CHECK (
    ((`perfil` = 'FUNCIONARIO') AND (`nivel_acesso_admin` = 'NENHUM')) OR
    ((`perfil` = 'ADMINISTRADOR') AND (`nivel_acesso_admin` IN ('GERENCIAL','TOTAL')))
  )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- =====================================================================
-- 3. TABELA: motocicleta (Unifica motocicleta + franquia)
-- =====================================================================
CREATE TABLE `motocicleta` (
  `id_motocicleta` int NOT NULL AUTO_INCREMENT,
  `placa` varchar(10) NOT NULL,
  `chassi` varchar(20) DEFAULT NULL,
  `renavam` varchar(15) DEFAULT NULL,
  `marca` varchar(50) NOT NULL,
  `modelo` varchar(100) NOT NULL,
  `ano_fabricacao` smallint unsigned NOT NULL,
  `cor` varchar(30) DEFAULT NULL,
  `quilometragem_atual` decimal(10,1) NOT NULL DEFAULT '0.0',
  `valor_diaria_padrao` decimal(10,2) NOT NULL,
  -- Dados de Franquia integrados (relação 1:1)
  `valor_franquia_padrao` decimal(10,2) NOT NULL DEFAULT '0.00',
  `descricao_franquia` varchar(255) DEFAULT NULL,
  -- Controle
  `status_motocicleta` enum('DISPONIVEL','RESERVADA','LOCADA','MANUTENCAO','INATIVA') NOT NULL DEFAULT 'DISPONIVEL',
  `data_cadastro` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_motocicleta`),
  UNIQUE KEY `uk_motocicleta_placa` (`placa`),
  UNIQUE KEY `uk_motocicleta_chassi` (`chassi`),
  UNIQUE KEY `uk_motocicleta_renavam` (`renavam`),
  KEY `idx_motocicleta_status` (`status_motocicleta`),
  CONSTRAINT `chk_moto_km` CHECK ((`quilometragem_atual` >= 0)),
  CONSTRAINT `chk_moto_diaria` CHECK ((`valor_diaria_padrao` >= 0)),
  CONSTRAINT `chk_moto_franquia` CHECK ((`valor_franquia_padrao` >= 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
-- 4. TABELA: locacao (Unifica reserva + locacao + caucao + devolucao)
-- =====================================================================
CREATE TABLE `locacao` (
  `id_locacao` int NOT NULL AUTO_INCREMENT,
  `codigo_contrato` varchar(30) NOT NULL,
  `id_cliente` int NOT NULL,
  `id_motocicleta` int NOT NULL,
  `id_funcionario_abertura` int DEFAULT NULL,
  `id_funcionario_devolucao` int DEFAULT NULL,

  -- Datas e Quilometragem (Reserva, Retirada e Devolução)
  `data_hora_reserva` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `data_hora_inicio` datetime NOT NULL,
  `data_hora_devolucao_prevista` datetime NOT NULL,
  `data_hora_devolucao_real` datetime DEFAULT NULL,
  `quilometragem_inicial` decimal(10,1) DEFAULT NULL,
  `quilometragem_final` decimal(10,1) DEFAULT NULL,

  -- Valores da Locação
  `valor_diaria_contratada` decimal(10,2) NOT NULL,
  `quantidade_diarias` int NOT NULL,
  `valor_base_locacao` decimal(10,2) NOT NULL,
  `valor_franquia_contratada` decimal(10,2) NOT NULL DEFAULT '0.00',

  -- Dados de Caução (Integrados 1:1)
  `valor_caucao` decimal(10,2) NOT NULL DEFAULT '0.00',
  `forma_garantia_caucao` enum('CARTAO_CREDITO','PIX','DINHEIRO','BOLETO') NOT NULL DEFAULT 'CARTAO_CREDITO',
  `status_caucao` enum('PENDENTE','AUTORIZADO','RETIDO','LIBERADO','PARCIALMENTE_RETIDO') NOT NULL DEFAULT 'PENDENTE',
  `data_hora_caucao` datetime DEFAULT CURRENT_TIMESTAMP,
  `valor_caucao_retido` decimal(10,2) NOT NULL DEFAULT '0.00',
  `valor_caucao_liberado` decimal(10,2) NOT NULL DEFAULT '0.00',
  `observacoes_caucao` varchar(255) DEFAULT NULL,

  -- Dados de Devolução e Avarias (Integrados 1:1)
  `avarias_identificadas` tinyint(1) NOT NULL DEFAULT '0',
  `valor_avarias` decimal(10,2) NOT NULL DEFAULT '0.00',
  `valor_adicional_atraso_km` decimal(10,2) NOT NULL DEFAULT '0.00',
  `valor_total_final` decimal(10,2) GENERATED ALWAYS AS (
    (`valor_base_locacao` + `valor_avarias` + `valor_adicional_atraso_km`)
  ) STORED,

  -- Status Único e Sem Ambiguidade do Contrato
  `status_locacao` enum(
    'RESERVA_PENDENTE',
    'RESERVA_CONFIRMADA',
    'EM_ANDAMENTO',
    'DEVOLVIDA_EM_ANALISE',
    'COM_PENDENCIA_FINANCEIRA',
    'FINALIZADA',
    'CANCELADA'
  ) NOT NULL DEFAULT 'RESERVA_PENDENTE',

  `observacoes_locacao` text,
  `observacoes_devolucao` text,

  PRIMARY KEY (`id_locacao`),
  UNIQUE KEY `uk_locacao_codigo` (`codigo_contrato`),
  KEY `idx_locacao_cliente` (`id_cliente`),
  KEY `idx_locacao_motocicleta` (`id_motocicleta`),
  KEY `idx_locacao_func_abertura` (`id_funcionario_abertura`),
  KEY `idx_locacao_func_devolucao` (`id_funcionario_devolucao`),
  KEY `idx_locacao_status` (`status_locacao`),

  CONSTRAINT `fk_locacao_cliente` FOREIGN KEY (`id_cliente`) REFERENCES `cliente` (`id_cliente`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_locacao_motocicleta` FOREIGN KEY (`id_motocicleta`) REFERENCES `motocicleta` (`id_motocicleta`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_locacao_func_abertura` FOREIGN KEY (`id_funcionario_abertura`) REFERENCES `funcionario` (`id_funcionario`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_locacao_func_devolucao` FOREIGN KEY (`id_funcionario_devolucao`) REFERENCES `funcionario` (`id_funcionario`) ON DELETE RESTRICT ON UPDATE CASCADE,

  -- Regras de Negócio (CHECK Constraints)
  CONSTRAINT `chk_locacao_datas` CHECK ((`data_hora_devolucao_prevista` > `data_hora_inicio`)),
  CONSTRAINT `chk_locacao_diarias` CHECK ((`quantidade_diarias` > 0)),
  CONSTRAINT `chk_locacao_valores` CHECK (
    (`valor_diaria_contratada` >= 0) AND
    (`valor_base_locacao` >= 0) AND
    (`valor_franquia_contratada` >= 0) AND
    (`valor_avarias` >= 0) AND
    (`valor_adicional_atraso_km` >= 0)
  ),
  CONSTRAINT `chk_locacao_caucao` CHECK (
    (`valor_caucao` >= 0) AND
    (`valor_caucao_retido` >= 0) AND
    (`valor_caucao_liberado` >= 0) AND
    ((`valor_caucao_retido` + `valor_caucao_liberado`) <= `valor_caucao`)
  ),
  CONSTRAINT `chk_locacao_km` CHECK (
    (`quilometragem_inicial` IS NULL OR `quilometragem_inicial` >= 0) AND
    (`quilometragem_final` IS NULL OR `quilometragem_final` >= `quilometragem_inicial`)
  )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
-- 5. TABELA: manutencao (Histórico 1:N de intervenções nas motos)
-- =====================================================================
CREATE TABLE `manutencao` (
  `id_manutencao` int NOT NULL AUTO_INCREMENT,
  `id_motocicleta` int NOT NULL,
  `id_funcionario_responsavel` int DEFAULT NULL,
  `tipo_manutencao` enum('PREVENTIVA','CORRETIVA','REVISAO') NOT NULL,
  `descricao_servico` text NOT NULL,
  `data_inicio_manutencao` datetime NOT NULL,
  `data_conclusao_manutencao` datetime DEFAULT NULL,
  `quilometragem_manutencao` decimal(10,1) NOT NULL,
  `custo_manutencao` decimal(10,2) NOT NULL DEFAULT '0.00',
  `oficina_responsavel` varchar(150) DEFAULT NULL,
  `status_manutencao` enum('AGENDADA','EM_ANDAMENTO','CONCLUIDA','CANCELADA') NOT NULL DEFAULT 'AGENDADA',
  `observacoes_manutencao` text,
  PRIMARY KEY (`id_manutencao`),
  KEY `idx_manutencao_motocicleta` (`id_motocicleta`),
  KEY `idx_manutencao_funcionario` (`id_funcionario_responsavel`),
  KEY `idx_manutencao_status` (`status_manutencao`),
  CONSTRAINT `fk_manutencao_motocicleta` FOREIGN KEY (`id_motocicleta`) REFERENCES `motocicleta` (`id_motocicleta`) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT `fk_manutencao_funcionario` FOREIGN KEY (`id_funcionario_responsavel`) REFERENCES `funcionario` (`id_funcionario`) ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT `chk_manutencao_datas` CHECK (((`data_conclusao_manutencao` IS NULL) OR (`data_conclusao_manutencao` >= `data_inicio_manutencao`))),
  CONSTRAINT `chk_manutencao_km` CHECK ((`quilometragem_manutencao` >= 0)),
  CONSTRAINT `chk_manutencao_custo` CHECK ((`custo_manutencao` >= 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
-- 6. TABELA: log_auditoria (Rastreabilidade e Segurança)
-- =====================================================================
CREATE TABLE `log_auditoria` (
  `id_log` int NOT NULL AUTO_INCREMENT,
  `id_funcionario` int DEFAULT NULL,
  `acao_realizada` varchar(100) NOT NULL,
  `tabela_afetada` varchar(100) DEFAULT NULL,
  `id_registro_afetado` int DEFAULT NULL,
  `detalhes_alteracao` text,
  `endereco_ip` varchar(45) DEFAULT NULL,
  `data_hora_evento` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id_log`),
  KEY `idx_log_funcionario` (`id_funcionario`),
  KEY `idx_log_data_evento` (`data_hora_evento`),
  CONSTRAINT `fk_log_funcionario` FOREIGN KEY (`id_funcionario`) REFERENCES `funcionario` (`id_funcionario`) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- =====================================================================
-- 7. TRIGGERS DE AUTOMAÇÃO (Sincronização Automática de Motocicleta)
-- =====================================================================
-- Sincronização da frota é feita nas transações dos serviços de negócio.

-- =====================================================================
-- 8. VIEW CENTRALIZADA (Todas as informações em um único local de consulta)
-- =====================================================================
CREATE OR REPLACE VIEW `vw_central_loca_ja` AS
SELECT
  l.`id_locacao`,
  l.`codigo_contrato`,
  l.`status_locacao`,
  -- Dados do Cliente e Endereço
  c.`id_cliente`,
  c.`nome_cliente`,
  c.`cpf` AS `cpf_cliente`,
  c.`telefone` AS `telefone_cliente`,
  c.`email` AS `email_cliente`,
  c.`cidade` AS `cidade_cliente`,
  c.`uf` AS `uf_cliente`,
  -- Dados da Motocicleta e Franquia
  m.`id_motocicleta`,
  m.`placa`,
  m.`marca`,
  m.`modelo`,
  m.`status_motocicleta`,
  -- Funcionários envolvidos
  fa.`nome_funcionario` AS `funcionario_abertura`,
  fd.`nome_funcionario` AS `funcionario_devolucao`,
  -- Datas, KM e Financeiro Consolidado (Locação + Caução + Devolução)
  l.`data_hora_inicio`,
  l.`data_hora_devolucao_prevista`,
  l.`data_hora_devolucao_real`,
  l.`quilometragem_inicial`,
  l.`quilometragem_final`,
  (l.`quilometragem_final` - l.`quilometragem_inicial`) AS `km_percorridos`,
  l.`valor_diaria_contratada`,
  l.`quantidade_diarias`,
  l.`valor_base_locacao`,
  l.`valor_caucao`,
  l.`status_caucao`,
  l.`avarias_identificadas`,
  l.`valor_avarias`,
  l.`valor_adicional_atraso_km`,
  l.`valor_total_final`
FROM `locacao` l
INNER JOIN `cliente` c ON l.`id_cliente` = c.`id_cliente`
INNER JOIN `motocicleta` m ON l.`id_motocicleta` = m.`id_motocicleta`
LEFT JOIN `funcionario` fa ON l.`id_funcionario_abertura` = fa.`id_funcionario`
LEFT JOIN `funcionario` fd ON l.`id_funcionario_devolucao` = fd.`id_funcionario`;
