-- LocaJá - dados iniciais de desenvolvimento/homologação
-- Troque as senhas antes de qualquer uso fora de testes.

USE `loca_ja`;
SET NAMES utf8mb4;
SET time_zone = '+00:00';

INSERT INTO funcionario
 (id_funcionario,nome_funcionario,cpf,email,senha_hash,telefone,cargo,perfil,
  nivel_acesso_admin,status_funcionario,versao_token)
VALUES
 (1,'Administrador LocaJá','52998224725','admin@locaja.local',
  'scrypt:32768:8:1$nG6bX1OSBubPJdHT$edfcf033493a21ed010dc0f32d28e56efdeef27d7d040436f33669bbc155063009005cf0737a8a2214455d2009df40c64b329d9324ebfe8cfdda425c91b8f71d',
  '(11) 99999-0001','Administrador','ADMINISTRADOR','TOTAL','ATIVO',0),
 (2,'Vendedor LocaJá','11144477735','vendedor@locaja.local',
  'scrypt:32768:8:1$wZU4hI0FdBRIPoji$e96c1867e98b31eb022e3a11a03d441484f0aa3f00ea50485c82317411786654fa5bc36152a917e2106afa5c601b8e9782d604b0f884c99a6579956adf4fb399',
  '(11) 99999-0002','Vendedor','FUNCIONARIO','NENHUM','ATIVO',0)
ON DUPLICATE KEY UPDATE nome_funcionario=VALUES(nome_funcionario);

INSERT INTO cliente
 (id_cliente,nome_cliente,cpf,rg,cnh_numero,cnh_validade,data_nascimento,
  telefone,email,senha_hash,nome_contato_emergencia,telefone_contato_emergencia,
  cep,logradouro,numero_endereco,complemento,cidade,uf,status_cliente,
  documentos_enviados,cnh_categoria,versao_token)
VALUES
 (1,'Cliente LocaJá','15350946056','MG1234567','12345678901','2035-12-31',
  '1995-06-15','(11) 99999-0003','cliente@locaja.local',
  'scrypt:32768:8:1$g618ViDX5ikiEOAQ$02e106e2f2aab082749f03b89584e4ff664cfb1e0333fc5a198ecffa302b1b1b802c928035c8652dbaa233bfb4cb6336df24aed6adf922f433addc718c0f979a',
  'Contato Teste','(11) 98888-0003','13000-000','Rua de Teste','100',NULL,
  'Campinas','SP','APROVADO',1,'A',0)
ON DUPLICATE KEY UPDATE nome_cliente=VALUES(nome_cliente);

INSERT INTO modelo_motocicleta
 (id_modelo,marca,modelo,categoria,cilindrada,ano_modelo,valor_diaria,status)
VALUES
 (1,'Honda','CG 160 Start','Urbana','160cc',2025,79.90,'ATIVO')
ON DUPLICATE KEY UPDATE valor_diaria=VALUES(valor_diaria),status='ATIVO';

INSERT INTO anuncio_moto
 (id_anuncio,nome,categoria,cilindrada,cambio,consumo,preco_dia,imagem,
  ano_fabricacao,descricao,indicacao,destaque,disponivel_para_aluguel,ativo,
  id_modelo,fotos_json)
VALUES
 ('demo-honda-cg-160','Honda CG 160 Start','Urbana','160cc','Manual','40 km/l',
  79.90,'assets/images/motos/honda-cg-160-start.png',2025,
  'Motocicleta de teste para homologação do fluxo de locação.',
  'Uso urbano','Disponível para teste',1,1,1,'[]')
ON DUPLICATE KEY UPDATE disponivel_para_aluguel=1,ativo=1,id_modelo=1;

INSERT INTO motocicleta
 (id_motocicleta,placa,chassi,renavam,marca,modelo,ano_fabricacao,cor,
  quilometragem_atual,valor_diaria_padrao,valor_franquia_padrao,descricao_franquia,
  status_motocicleta,id_modelo)
VALUES
 (1,'LOC0J01','9C2KC0810SR000001','12345678901','Honda','CG 160 Start',2025,
  'Preta',0.0,79.90,500.00,'Franquia de teste para homologação','DISPONIVEL',1)
ON DUPLICATE KEY UPDATE status_motocicleta='DISPONIVEL',id_modelo=1;

INSERT INTO equipamento_extra
 (codigo,nome,descricao,valor_diaria,quantidade_total,ativo)
VALUES
 ('CAPACETE_EXTRA','Capacete extra','Equipamento adicional para garupa.',9.00,5,1),
 ('BAU_45L','Baú 45L','Baú para entregas e transporte de objetos.',12.00,2,1),
 ('PROTECAO_TOTAL','Proteção Total','Cobertura adicional conforme contrato.',19.00,3,1)
ON DUPLICATE KEY UPDATE ativo=1;
