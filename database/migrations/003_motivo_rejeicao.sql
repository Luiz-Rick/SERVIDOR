-- Registra a justificativa obrigatória de uma recusa de cadastro.
ALTER TABLE cliente ADD COLUMN IF NOT EXISTS motivo_rejeicao VARCHAR(500) NULL AFTER id_funcionario_analise;
