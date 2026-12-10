CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    nome_fantasia VARCHAR(150) NOT NULL,
    razao_social VARCHAR(200),
    cnpj VARCHAR(18) UNIQUE NOT NULL,
    whatsapp_phone_id VARCHAR(100),
    whatsapp_token TEXT,
    ativo BOOLEAN DEFAULT TRUE,
    criado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    nome VARCHAR(120) NOT NULL,
    email VARCHAR(150) UNIQUE NOT NULL,
    senha_hash TEXT NOT NULL,
    perfil VARCHAR(20) NOT NULL CHECK (perfil IN ('gestor', 'vendedor')),
    meta_mensal NUMERIC(12, 2) DEFAULT 0.00,
    comissao_percent NUMERIC(5, 2) DEFAULT 3.00,
    ativo BOOLEAN DEFAULT TRUE
);

CREATE TABLE accounts (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    owner_id UUID REFERENCES users(id),
    tipo_cliente VARCHAR(10) NOT NULL CHECK (tipo_cliente IN ('B2B', 'B2C')),
    estagio_relacionamento VARCHAR(20) NOT NULL CHECK (estagio_relacionamento IN ('LEAD', 'PROSPECT', 'CLIENTE_ATIVO', 'INATIVO')),
    origem_captacao VARCHAR(50) DEFAULT 'WHATSAPP_DIRETO',
    campanha_utm VARCHAR(100),
    score_qualificacao INTEGER DEFAULT 10,
    nome_contato VARCHAR(150) NOT NULL,
    empresa_clinica VARCHAR(200),
    documento_cro_cnpj VARCHAR(25),
    whatsapp VARCHAR(25) NOT NULL,
    email VARCHAR(150),
    cidade VARCHAR(100),
    uf CHAR(2),
    impressoras_3d JSONB DEFAULT '[]',
    aplicacoes_principais JSONB DEFAULT '[]',
    consumo_estimado_kg_mes NUMERIC(8, 2) DEFAULT 1.00,
    ciclo_recompra_dias INTEGER DEFAULT 30,
    ultima_compra_em TIMESTAMP WITH TIME ZONE,
    criado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE products (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    sku VARCHAR(50) NOT NULL,
    nome VARCHAR(150) NOT NULL,
    categoria VARCHAR(50) NOT NULL,
    lavavel_agua BOOLEAN DEFAULT TRUE,
    peso_liquido_kg NUMERIC(6, 3) NOT NULL,
    preco_b2c NUMERIC(10, 2) NOT NULL,
    preco_b2b NUMERIC(10, 2) NOT NULL,
    custo_unitario NUMERIC(10, 2) NOT NULL,
    registro_anvisa VARCHAR(50),
    url_parametros_cura TEXT,
    cross_sell_skus JSONB DEFAULT '[]',
    upsell_sku VARCHAR(50),
    ativo BOOLEAN DEFAULT TRUE,
    UNIQUE(tenant_id, sku)
);

CREATE TABLE deals (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id),
    titulo VARCHAR(200) NOT NULL,
    etapa VARCHAR(30) NOT NULL CHECK (etapa IN (
        'NOVO_LEAD', 'QUALIFICACAO_TECNICA', 'AMOSTRA_CALIBRACAO',
        'BUDGET_ENVIADO', 'NEGOCIACAO', 'FECHADO_GANHO', 'FECHADO_PERDIDO'
    )),
    valor_estimado NUMERIC(12, 2) DEFAULT 0.00,
    probabilidade INTEGER DEFAULT 20,
    motivo_perda VARCHAR(100),
    concorrente_citado VARCHAR(100),
    preco_concorrente_kg NUMERIC(10, 2),
    previsao_fechamento DATE,
    atualizado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE budgets (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    deal_id UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    codigo_budget VARCHAR(30) NOT NULL,
    itens JSONB NOT NULL,
    desconto_percent NUMERIC(5, 2) DEFAULT 0.00,
    frete NUMERIC(10, 2) DEFAULT 0.00,
    valor_total NUMERIC(12, 2) NOT NULL,
    status VARCHAR(20) DEFAULT 'ENVIADO' CHECK (status IN ('RASCUNHO', 'ENVIADO', 'APROVADO', 'RECUSADO')),
    validade_ate DATE,
    criado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE whatsapp_messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    direcao VARCHAR(10) NOT NULL CHECK (direcao IN ('INBOUND', 'OUTBOUND')),
    conteudo TEXT NOT NULL,
    template_utilizado VARCHAR(80),
    wa_message_id VARCHAR(120),
    enviado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE automation_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    deal_id UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    evento_gatilho VARCHAR(80) NOT NULL,
    etapa_anterior VARCHAR(30),
    etapa_nova VARCHAR(30) NOT NULL,
    executado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_accounts_tenant ON accounts(tenant_id, estagio_relacionamento);
CREATE INDEX idx_deals_tenant_etapa ON deals(tenant_id, etapa);
CREATE INDEX idx_whatsapp_account ON whatsapp_messages(account_id, enviado_em DESC);

INSERT INTO tenants (id, nome_fantasia, razao_social, cnpj)
VALUES ('11111111-1111-1111-1111-111111111111', 'Quantum 3D', 'Quantum 3D Materiais Odontológicos Ltda', '45.123.456/0001-89');
