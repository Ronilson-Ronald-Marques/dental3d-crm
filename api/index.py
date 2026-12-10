def ensure_schema_and_seed(conn):
    ddl_statements = [
        '''CREATE TABLE IF NOT EXISTS tenants (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            nome_fantasia VARCHAR(150) NOT NULL,
            razao_social VARCHAR(200),
            cnpj VARCHAR(18) UNIQUE NOT NULL,
            whatsapp_phone_id VARCHAR(100),
            whatsapp_token TEXT,
            ativo BOOLEAN DEFAULT TRUE,
            criado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
        );''',
        '''CREATE TABLE IF NOT EXISTS users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            nome VARCHAR(120) NOT NULL,
            email VARCHAR(150) UNIQUE NOT NULL,
            senha_hash TEXT NOT NULL,
            perfil VARCHAR(20) NOT NULL CHECK (perfil IN ('admin', 'gestor', 'vendedor', 'faturista')),
            meta_mensal NUMERIC(12, 2) DEFAULT 0.00,
            comissao_percent NUMERIC(5, 2) DEFAULT 3.00,
            ativo BOOLEAN DEFAULT TRUE
        );''',
        '''CREATE TABLE IF NOT EXISTS accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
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
            inscricao_estadual VARCHAR(30),
            cep VARCHAR(12),
            endereco_fiscal TEXT,
            condicao_pagamento_padrao VARCHAR(50) DEFAULT 'PIX / Boleto 28d',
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
        );''',
        '''CREATE TABLE IF NOT EXISTS products (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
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
        );''',
        '''CREATE TABLE IF NOT EXISTS deals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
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
        );''',
        '''CREATE TABLE IF NOT EXISTS budgets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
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
        );''',
        '''CREATE TABLE IF NOT EXISTS billing_orders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            deal_id UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
            budget_id UUID REFERENCES budgets(id),
            account_id UUID NOT NULL REFERENCES accounts(id),
            vendedor_id UUID NOT NULL REFERENCES users(id),
            faturista_id UUID REFERENCES users(id),
            status_faturamento VARCHAR(30) NOT NULL DEFAULT 'AGUARDANDO_CONFERENCIA',
            numero_nfe VARCHAR(30),
            chave_acesso_nfe VARCHAR(44),
            codigo_rastreio VARCHAR(60),
            observacao_faturista TEXT,
            valor_faturado NUMERIC(12, 2) NOT NULL,
            criado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
            faturado_em TIMESTAMP WITH TIME ZONE
        );''',
        '''CREATE TABLE IF NOT EXISTS whatsapp_messages (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            direcao VARCHAR(10) NOT NULL CHECK (direcao IN ('INBOUND', 'OUTBOUND')),
            conteudo TEXT NOT NULL,
            template_utilizado VARCHAR(80),
            wa_message_id VARCHAR(120),
            enviado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
        );''',
        '''CREATE TABLE IF NOT EXISTS automation_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
            deal_id UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
            evento_gatilho VARCHAR(80) NOT NULL,
            etapa_anterior VARCHAR(30),
            etapa_nova VARCHAR(30) NOT NULL,
            executado_em TIMESTAMP WITH TIME ZONE DEFAULT NOW()
        );''',
        '''INSERT INTO tenants (id, nome_fantasia, razao_social, cnpj)
           VALUES ('11111111-1111-1111-1111-111111111111', 'Quantum 3D', 'Quantum 3D Materiais Odontológicos Ltda', '45.123.456/0001-89')
           ON CONFLICT (cnpj) DO NOTHING;''',
        '''INSERT INTO users (tenant_id, nome, email, senha_hash, perfil, meta_mensal) VALUES
           ('11111111-1111-1111-1111-111111111111', 'Ronilson Marques (Admin)', 'admin@quantum3d.com.br', '123', 'admin', 0.00),
           ('11111111-1111-1111-1111-111111111111', 'Carlos Eduardo (Gestor)', 'gestor@quantum3d.com.br', '123', 'gestor', 250000.00),
           ('11111111-1111-1111-1111-111111111111', 'Fernanda Alves (Consultora)', 'vendedor@quantum3d.com.br', '123', 'vendedor', 90000.00),
           ('11111111-1111-1111-1111-111111111111', 'Roberto Lima (Faturamento)', 'faturista@quantum3d.com.br', '123', 'faturista', 0.00)
           ON CONFLICT (email) DO NOTHING;''',
        '''INSERT INTO products (tenant_id, sku, nome, categoria, peso_liquido_kg, preco_b2c, preco_b2b, custo_unitario, registro_anvisa, upsell_sku, cross_sell_skus) VALUES
           ('11111111-1111-1111-1111-111111111111', 'Q3D-MOD-1KG', 'Resina Lavável Modelos Odontológicos 1kg', 'RESINA_MODELO', 1.000, 189.00, 149.00, 72.00, '80123450001', 'Q3D-MOD-5KG', '["Q3D-GUIA-500G", "Q3D-FEP-PRO"]'),
           ('11111111-1111-1111-1111-111111111111', 'Q3D-MOD-5KG', 'Bombona Resina Lavável Modelos 5kg', 'RESINA_MODELO', 5.000, 820.00, 640.00, 310.00, '80123450001', NULL, '["Q3D-GUIA-500G"]'),
           ('11111111-1111-1111-1111-111111111111', 'Q3D-GUIA-500G', 'Resina Biocompatível Guia Cirúrgico 500g', 'RESINA_BIOCOMPATIVEL', 0.500, 245.00, 195.00, 88.00, '80123450002', NULL, '["Q3D-PROV-A2"]')
           ON CONFLICT (tenant_id, sku) DO NOTHING;'''
    ]
    for stmt in ddl_statements:
        conn.run(stmt)
import os, json, uuid, traceback
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from pydantic import BaseModel
from api.services.budget_engine import calcular_budget_inteligente, calcular_indice_posicionamento

app = FastAPI(title="Dental3D CRM API - Full PostgreSQL", version="2.0.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Garante que NENHUM erro interno devolva texto plano ("Internal Server Error")
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Erro interno na API: {str(exc)}",
            "type": type(exc).__name__,
            "path": request.url.path
        }
    )

SECRET_KEY = os.getenv("JWT_SECRET", "quantum3d-dental-crm-secret-2026")
DEFAULT_TENANT = "11111111-1111-1111-1111-111111111111"
ALGORITHM = "HS256"
security = HTTPBearer()

PROB_ETAPA = {
    "NOVO_LEAD": 10,
    "QUALIFICACAO_TECNICA": 25,
    "AMOSTRA_CALIBRACAO": 45,
    "BUDGET_ENVIADO": 65,
    "NEGOCIACAO": 85,
    "FECHADO_GANHO": 100,
    "FECHADO_PERDIDO": 0
}

def get_db_url() -> str:
    raw = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
    # Limpa eventuais aspas ou prefixo 'psql ' colados por engano
    cleaned = raw.strip().strip("'").strip('"')
    if cleaned.startswith("psql "):
        cleaned = cleaned[5:].strip().strip("'").strip('"')
    return cleaned

def get_db_conn():
    db_url = get_db_url()
    if not db_url:
        raise HTTPException(
            status_code=500,
            detail="Variável DATABASE_URL não encontrada na Vercel. Configure em Settings -> Environment Variables e faça Redeploy."
        )
    try:
        return psycopg2.connect(db_url, cursor_factory=RealDictCursor, connect_timeout=8)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Falha ao conectar no PostgreSQL Neon: {str(e)}")

def resolve_valid_user_id(cur, tenant_id: str, sub_id: str) -> str:
    try:
        uuid.UUID(str(sub_id))
        cur.execute("SELECT id::text FROM users WHERE id = %s;", (sub_id,))
        row = cur.fetchone()
        if row:
            return row["id"]
    except Exception:
        pass
    cur.execute("SELECT id::text FROM users WHERE tenant_id = %s AND ativo = TRUE LIMIT 1;", (tenant_id,))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=400, detail="Nenhum usuário ativo encontrado no tenant.")
    return row["id"]

class LoginRequest(BaseModel):
    email: str
    senha: str

class UserCreateRequest(BaseModel):
    nome: str
    email: str
    senha: str
    perfil: str
    meta_mensal: float = 0.0
    comissao_percent: float = 3.0

class ProductCreateRequest(BaseModel):
    sku: str
    nome: str
    categoria: str
    peso_liquido_kg: float
    preco_b2c: float
    preco_b2b: float
    custo_unitario: float = 0.0
    registro_anvisa: Optional[str] = None
    upsell_sku: Optional[str] = None
    cross_sell_skus: List[str] = []

class AccountCreateRequest(BaseModel):
    tipo_cliente: str
    nome_contato: str
    empresa_clinica: str
    documento_cro_cnpj: str
    whatsapp: str
    email: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = None
    impressora_3d: str = "Phrozen Sonic Mighty 8K"
    aplicacao_principal: str = "Modelos Ortodônticos"
    consumo_estimado_kg_mes: float = 2.0
    origem_captacao: str = "CADASTRO_DIRETO"
    criar_deal_automatico: bool = True

class DealStageUpdateRequest(BaseModel):
    etapa: str
    evento_gatilho: str = "Movimentação no Funil"
    motivo_perda: Optional[str] = None
    concorrente_citado: Optional[str] = None
    preco_concorrente_kg: Optional[float] = None

class BudgetItemInput(BaseModel):
    sku: str
    quantidade: int

class BudgetCreateRequest(BaseModel):
    deal_id: str
    tipo_cliente: str
    itens: List[BudgetItemInput]
    desconto_extra_percent: float = 0.0

class FaturamentoUpdateRequest(BaseModel):
    status_faturamento: str
    numero_nfe: Optional[str] = None
    codigo_rastreio: Optional[str] = None
    observacao_faturista: Optional[str] = None

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        return jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada")

def require_roles(allowed_roles: List[str]):
    def role_checker(user: dict = Depends(get_current_user)):
        if user.get("perfil") not in allowed_roles:
            raise HTTPException(status_code=403, detail=f"Acesso restrito ao(s) perfil(is): {allowed_roles}")
        return user
    return role_checker

@app.get("/api/health")
def health_check():
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) AS users_cnt FROM users;")
    u_cnt = cur.fetchone()["users_cnt"]
    cur.execute("SELECT COUNT(*) AS deals_cnt FROM deals;")
    d_cnt = cur.fetchone()["deals_cnt"]
    cur.close(); conn.close()
    return {"status": "online", "database": "Neon PostgreSQL Connected", "users": u_cnt, "deals": d_cnt}

@app.post("/api/auth/login")
def login(payload: LoginRequest):
    email_clean = payload.email.lower().strip()
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT id::text, tenant_id::text, nome, email, senha_hash, perfil FROM users WHERE LOWER(email) = %s AND ativo = TRUE LIMIT 1;",
        (email_clean,)
    )
    user_record = cur.fetchone()
    cur.close(); conn.close()

    if not user_record or user_record["senha_hash"] != payload.senha:
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos")

    token = jwt.encode({
        "sub": str(user_record["id"]),
        "tenant_id": str(user_record["tenant_id"]),
        "nome": user_record["nome"],
        "email": user_record["email"],
        "perfil": user_record["perfil"],
        "exp": datetime.now(timezone.utc) + timedelta(hours=12)
    }, SECRET_KEY, algorithm=ALGORITHM)

    return {
        "access_token": token,
        "user": {
            "id": str(user_record["id"]),
            "nome": user_record["nome"],
            "email": user_record["email"],
            "perfil": user_record["perfil"],
            "tenant_id": str(user_record["tenant_id"])
        }
    }

@app.get("/api/admin/users")
def listar_usuarios(user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("SELECT id::text, nome, email, perfil, meta_mensal, comissao_percent, ativo FROM users WHERE tenant_id = %s ORDER BY nome;", (user["tenant_id"],))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.post("/api/admin/users")
def criar_usuario(payload: UserCreateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    if payload.perfil not in ("admin", "gestor", "vendedor", "faturista"):
        raise HTTPException(status_code=400, detail="Perfil inválido")
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO users (tenant_id, nome, email, senha_hash, perfil, meta_mensal, comissao_percent)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id::text, nome, email, perfil, meta_mensal, comissao_percent;
        """, (user["tenant_id"], payload.nome, payload.email.lower().strip(), payload.senha, payload.perfil, payload.meta_mensal, payload.comissao_percent))
        novo = cur.fetchone()
        conn.commit()
        return novo
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.get("/api/products")
def listar_produtos(user: dict = Depends(get_current_user)):
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT id::text, sku, nome, categoria, peso_liquido_kg, preco_b2c, preco_b2b,
               custo_unitario, registro_anvisa, upsell_sku, cross_sell_skus
        FROM products WHERE tenant_id = %s AND ativo = TRUE ORDER BY nome;
    """, (user["tenant_id"],))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.post("/api/products")
def criar_produto(payload: ProductCreateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO products (tenant_id, sku, nome, categoria, peso_liquido_kg, preco_b2c, preco_b2b, custo_unitario, registro_anvisa, upsell_sku, cross_sell_skus)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            RETURNING id::text, sku, nome, categoria, peso_liquido_kg, preco_b2c, preco_b2b, registro_anvisa;
        """, (user["tenant_id"], payload.sku.upper().strip(), payload.nome, payload.categoria, payload.peso_liquido_kg, payload.preco_b2c, payload.preco_b2b, payload.custo_unitario, payload.registro_anvisa, payload.upsell_sku, json.dumps(payload.cross_sell_skus)))
        novo = cur.fetchone()
        conn.commit()
        return novo
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.get("/api/accounts")
def listar_clientes(user: dict = Depends(get_current_user)):
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT id::text, tipo_cliente, estagio_relacionamento, origem_captacao, nome_contato,
               empresa_clinica, documento_cro_cnpj, whatsapp, cidade, uf, impressoras_3d, consumo_estimado_kg_mes
        FROM accounts WHERE tenant_id = %s ORDER BY criado_em DESC;
    """, (user["tenant_id"],))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.post("/api/accounts")
def criar_cliente_e_lead(payload: AccountCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        owner_id = resolve_valid_user_id(cur, user["tenant_id"], user["sub"])
        estagio_rel = "PROSPECT" if payload.criar_deal_automatico else "CLIENTE_ATIVO"

        cur.execute("""
            INSERT INTO accounts (
                tenant_id, owner_id, tipo_cliente, estagio_relacionamento, origem_captacao,
                nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp, email,
                cidade, uf, impressoras_3d, aplicacoes_principais, consumo_estimado_kg_mes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s)
            RETURNING id::text, tipo_cliente, nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp, cidade, uf;
        """, (
            user["tenant_id"], owner_id, payload.tipo_cliente, estagio_rel, payload.origem_captacao,
            payload.nome_contato, payload.empresa_clinica, payload.documento_cro_cnpj, payload.whatsapp, payload.email,
            payload.cidade, payload.uf, json.dumps([payload.impressora_3d]), json.dumps([payload.aplicacao_principal]),
            payload.consumo_estimado_kg_mes
        ))
        conta = cur.fetchone()

        deal_criado = None
        if payload.criar_deal_automatico:
            preco_ref = 149.0 if payload.tipo_cliente == "B2B" else 189.0
            valor_est = round(float(payload.consumo_estimado_kg_mes) * preco_ref, 2)
            etapa_inicial = "QUALIFICACAO_TECNICA" if payload.impressora_3d else "NOVO_LEAD"
            titulo_deal = f"{payload.empresa_clinica} ({payload.consumo_estimado_kg_mes}kg/mês)"

            cur.execute("""
                INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id::text, titulo, etapa, valor_estimado;
            """, (user["tenant_id"], conta["id"], owner_id, titulo_deal, etapa_inicial, valor_est, PROB_ETAPA[etapa_inicial]))
            deal_criado = cur.fetchone()

            cur.execute("""
                INSERT INTO automation_logs (tenant_id, deal_id, evento_gatilho, etapa_anterior, etapa_nova)
                VALUES (%s, %s, %s, NULL, %s);
            """, (user["tenant_id"], deal_criado["id"], f"Captação ({payload.origem_captacao}) com impressora {payload.impressora_3d}", etapa_inicial))

        conn.commit()
        return {"account": conta, "deal": deal_criado}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.get("/api/deals")
def listar_deals(user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    query = """
        SELECT d.id::text, d.titulo, d.etapa, d.valor_estimado, d.probabilidade,
               d.concorrente_citado, d.preco_concorrente_kg, d.atualizado_em,
               a.id::text AS account_id, a.tipo_cliente, a.nome_contato, a.empresa_clinica,
               a.documento_cro_cnpj, a.whatsapp, a.impressoras_3d, a.origem_captacao,
               u.nome AS vendedor_nome
        FROM deals d
        JOIN accounts a ON a.id = d.account_id
        JOIN users u ON u.id = d.user_id
        WHERE d.tenant_id = %s
    """
    params = [user["tenant_id"]]
    if user["perfil"] == "vendedor":
        query += " AND d.user_id::text = %s"
        params.append(user["sub"])
    query += " ORDER BY d.atualizado_em DESC;"

    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.patch("/api/deals/{deal_id}/etapa")
def atualizar_etapa_deal(deal_id: str, payload: DealStageUpdateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    if payload.etapa not in PROB_ETAPA:
        raise HTTPException(status_code=400, detail="Etapa inválida")

    conn = get_db_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT d.id::text, d.etapa, d.valor_estimado, d.account_id::text, d.user_id::text, a.empresa_clinica
            FROM deals d
            JOIN accounts a ON a.id = d.account_id
            WHERE d.id = %s AND d.tenant_id = %s;
        """, (deal_id, user["tenant_id"]))
        deal = cur.fetchone()
        if not deal:
            raise HTTPException(status_code=404, detail="Deal não encontrado")

        etapa_ant = deal["etapa"]
        nova_prob = PROB_ETAPA[payload.etapa]

        cur.execute("""
            UPDATE deals
            SET etapa = %s, probabilidade = %s, motivo_perda = COALESCE(%s, motivo_perda),
                concorrente_citado = COALESCE(%s, concorrente_citado),
                preco_concorrente_kg = COALESCE(%s, preco_concorrente_kg),
                atualizado_em = NOW()
            WHERE id = %s;
        """, (payload.etapa, nova_prob, payload.motivo_perda, payload.concorrente_citado, payload.preco_concorrente_kg, deal_id))

        cur.execute("""
            INSERT INTO automation_logs (tenant_id, deal_id, evento_gatilho, etapa_anterior, etapa_nova)
            VALUES (%s, %s, %s, %s, %s);
        """, (user["tenant_id"], deal_id, payload.evento_gatilho, etapa_ant, payload.etapa))

        billing_created = None
        if payload.etapa == "FECHADO_GANHO" and etapa_ant != "FECHADO_GANHO":
            cur.execute("UPDATE accounts SET estagio_relacionamento = 'CLIENTE_ATIVO', ultima_compra_em = NOW() WHERE id = %s;", (deal["account_id"],))
            cur.execute("SELECT id::text FROM budgets WHERE deal_id = %s ORDER BY criado_em DESC LIMIT 1;", (deal_id,))
            bud = cur.fetchone()
            budget_id = bud["id"] if bud else None

            cur.execute("""
                INSERT INTO billing_orders (tenant_id, deal_id, budget_id, account_id, vendedor_id, status_faturamento, valor_faturado)
                VALUES (%s, %s, %s, %s, %s, 'AGUARDANDO_CONFERENCIA', %s)
                RETURNING id::text, status_faturamento, valor_faturado;
            """, (user["tenant_id"], deal_id, budget_id, deal["account_id"], deal["user_id"], deal["valor_estimado"]))
            billing_created = cur.fetchone()

        conn.commit()
        return {"deal_id": deal_id, "etapa_anterior": etapa_ant, "etapa_nova": payload.etapa, "billing_order": billing_created}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.post("/api/budgets")
def criar_budget_persistido(payload: BudgetCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT sku, nome, peso_liquido_kg, preco_b2c, preco_b2b, upsell_sku, cross_sell_skus
            FROM products WHERE tenant_id = %s AND ativo = TRUE;
        """, (user["tenant_id"],))
        prods = cur.fetchall()
        catalogo_dict = {p["sku"]: dict(p) for p in prods}

        itens_list = [i.model_dump() for i in payload.itens if i.quantidade > 0]
        if not itens_list:
            raise HTTPException(status_code=400, detail="Selecione ao menos 1 item com quantidade maior que zero.")

        calculo = calcular_budget_inteligente(payload.tipo_cliente, itens_list, catalogo_dict)
        subtotal = calculo["subtotal"]
        desc_extra = min(30.0, max(0.0, payload.desconto_extra_percent))
        valor_final = round(subtotal * (1 - desc_extra / 100.0), 2)
        codigo_bud = f"Q3D-{datetime.now().strftime('%y%m%d%H%M')}"
        validade = date.today() + timedelta(days=7)

        cur.execute("""
            INSERT INTO budgets (tenant_id, deal_id, codigo_budget, itens, desconto_percent, frete, valor_total, status, validade_ate)
            VALUES (%s, %s, %s, %s::jsonb, %s, 0.00, %s, 'ENVIADO', %s)
            RETURNING id::text, codigo_budget, valor_total, status;
        """, (user["tenant_id"], payload.deal_id, codigo_bud, json.dumps(calculo["itens"]), desc_extra, valor_final, validade))
        budget_salvo = cur.fetchone()

        cur.execute("SELECT etapa FROM deals WHERE id = %s;", (payload.deal_id,))
        d_row = cur.fetchone()
        etapa_ant = d_row["etapa"] if d_row else "QUALIFICACAO_TECNICA"

        cur.execute("""
            UPDATE deals
            SET etapa = 'BUDGET_ENVIADO', probabilidade = 65, valor_estimado = %s, atualizado_em = NOW()
            WHERE id = %s;
        """, (valor_final, payload.deal_id))

        cur.execute("""
            INSERT INTO automation_logs (tenant_id, deal_id, evento_gatilho, etapa_anterior, etapa_nova)
            VALUES (%s, %s, %s, %s, 'BUDGET_ENVIADO');
        """, (user["tenant_id"], payload.deal_id, f"Budget {codigo_bud} gerado (R$ {valor_final:.2f})", etapa_ant))

        conn.commit()
        return {"budget": budget_salvo, "calculo": calculo, "valor_final": valor_final}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()

@app.get("/api/budgets")
def listar_budgets(user: dict = Depends(get_current_user)):
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT b.id::text, b.codigo_budget, b.itens, b.desconto_percent, b.valor_total, b.status, b.criado_em,
               a.empresa_clinica, a.tipo_cliente, d.titulo AS deal_titulo
        FROM budgets b
        JOIN deals d ON d.id = b.deal_id
        JOIN accounts a ON a.id = d.account_id
        WHERE b.tenant_id = %s
        ORDER BY b.criado_em DESC LIMIT 20;
    """, (user["tenant_id"],))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.get("/api/faturamento/fila")
def listar_fila_faturamento(user: dict = Depends(require_roles(["admin", "faturista", "gestor", "vendedor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    query = """
        SELECT bo.id::text, bo.status_faturamento, bo.numero_nfe, bo.codigo_rastreio,
               bo.observacao_faturista, bo.valor_faturado, bo.criado_em, bo.faturado_em,
               a.empresa_clinica AS empresa, a.documento_cro_cnpj AS documento, a.tipo_cliente AS tipo,
               a.whatsapp, u.nome AS vendedor, d.titulo AS deal_titulo,
               b.codigo_budget, b.itens AS budget_itens
        FROM billing_orders bo
        JOIN accounts a ON a.id = bo.account_id
        JOIN users u ON u.id = bo.vendedor_id
        JOIN deals d ON d.id = bo.deal_id
        LEFT JOIN budgets b ON b.id = bo.budget_id
        WHERE bo.tenant_id = %s
    """
    params = [user["tenant_id"]]
    if user["perfil"] == "vendedor":
        query += " AND bo.vendedor_id::text = %s"
        params.append(user["sub"])
    query += " ORDER BY bo.criado_em DESC;"

    cur.execute(query, tuple(params))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return rows

@app.patch("/api/faturamento/{order_id}")
def atualizar_faturamento(order_id: str, payload: FaturamentoUpdateRequest, user: dict = Depends(require_roles(["admin", "faturista", "gestor"]))):
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        fat_id = resolve_valid_user_id(cur, user["tenant_id"], user["sub"])
        cur.execute("""
            UPDATE billing_orders
            SET status_faturamento = %s,
                numero_nfe = COALESCE(%s, numero_nfe),
                codigo_rastreio = COALESCE(%s, codigo_rastreio),
                observacao_faturista = COALESCE(%s, observacao_faturista),
                faturista_id = %s,
                faturado_em = CASE WHEN %s IN ('NFE_EMITIDA', 'DESPACHADO_LOGISTICA') THEN NOW() ELSE faturado_em END
            WHERE id = %s AND tenant_id = %s
            RETURNING id::text, status_faturamento, numero_nfe, codigo_rastreio;
        """, (
            payload.status_faturamento, payload.numero_nfe, payload.codigo_rastreio,
            payload.observacao_faturista, fat_id, payload.status_faturamento, order_id, user["tenant_id"]
        ))
        updated = cur.fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Ordem de faturamento não encontrada")
        conn.commit()
        return {"message": "Faturamento atualizado no banco", "order": updated}
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        cur.close(); conn.close()


@app.get("/api/setup-db")
def setup_database():
    conn = get_db()
    try:
        ensure_schema_and_seed(conn)
        return {"status": "ok", "message": "Tabelas e seed Quantum 3D criados com sucesso!"}
    finally:
        conn.close()


class WhatsAppSendRequest(BaseModel):
    account_id: str
    conteudo: str
    template_utilizado: Optional[str] = None

@app.get("/api/whatsapp/{account_id}")
def listar_mensagens_whatsapp(account_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT id::text, direcao, conteudo, template_utilizado,
                   TO_CHAR(enviado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM HH24:MI') AS hora
            FROM whatsapp_messages
            WHERE tenant_id = :tid AND account_id = :aid
            ORDER BY enviado_em ASC;
        """, tid=user["tenant_id"], aid=account_id)
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

@app.post("/api/whatsapp/enviar")
def enviar_mensagem_whatsapp(payload: WhatsAppSendRequest, user: dict = Depends(get_current_user)):
    if not payload.conteudo.strip():
        raise HTTPException(status_code=400, detail="Mensagem vazia.")
    conn = get_db()
    try:
        rows = conn.run("""
            INSERT INTO whatsapp_messages (tenant_id, account_id, direcao, conteudo, template_utilizado)
            VALUES (:tid, :aid, 'OUTBOUND', :msg, :tpl)
            RETURNING id::text, direcao, conteudo, template_utilizado,
                      TO_CHAR(enviado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM HH24:MI') AS hora;
        """, tid=user["tenant_id"], aid=payload.account_id, msg=payload.conteudo.strip(), tpl=payload.template_utilizado)
        return rows_to_dicts(conn, rows)[0]
    finally:
        conn.close()