import os, sys, json, uuid, ssl
from urllib.parse import urlparse, unquote
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional
import pg8000.native
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from pydantic import BaseModel

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from api.services.budget_engine import calcular_budget_inteligente

app = FastAPI(title="Dental3D CRM API - Lifecycle & Governance", version="3.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": f"Erro na API: {str(exc)}", "type": type(exc).__name__}
    )

SECRET_KEY = os.getenv("JWT_SECRET", "quantum3d-dental-crm-secret-2026")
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

def get_db():
    raw = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip().strip("'").strip('"')
    if raw.startswith("psql "):
        raw = raw[5:].strip().strip("'").strip('"')
    if not raw:
        raise HTTPException(status_code=500, detail="DATABASE_URL não configurada na Vercel.")

    parsed = urlparse(raw)
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    try:
        return pg8000.native.Connection(
            user=unquote(parsed.username or ""),
            password=unquote(parsed.password or ""),
            host=parsed.hostname,
            port=parsed.port or 5432,
            database=(parsed.path or "/neondb").lstrip("/"),
            ssl_context=ssl_ctx,
            timeout=10
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro de conexão Neon: {str(e)}")

def rows_to_dicts(conn, rows):
    cols = [c["name"] for c in conn.columns]
    return [dict(zip(cols, r)) for r in rows]

def resolve_valid_user_id(conn, tenant_id: str, candidate_id: Optional[str]) -> str:
    if candidate_id:
        try:
            uuid.UUID(str(candidate_id))
            res = conn.run("SELECT id::text FROM users WHERE id = :id AND ativo = TRUE;", id=str(candidate_id))
            if res:
                return res[0][0]
        except Exception:
            pass
    res = conn.run("SELECT id::text FROM users WHERE tenant_id = :tid AND ativo = TRUE ORDER BY perfil = 'vendedor' DESC LIMIT 1;", tid=tenant_id)
    if not res:
        raise HTTPException(status_code=400, detail="Nenhum usuário ativo encontrado no tenant.")
    return res[0][0]

def registrar_auditoria(conn, tenant_id: str, deal_id: str, evento: str, etapa_ant: Optional[str], etapa_nova: str):
    conn.run("""
        INSERT INTO automation_logs (tenant_id, deal_id, evento_gatilho, etapa_anterior, etapa_nova)
        VALUES (:tid, :did, :ev, :ant, :nova);
    """, tid=tenant_id, did=deal_id, ev=evento, ant=etapa_ant, nova=etapa_nova)

# ==============================================================================
# MODELOS PYDANTIC
# ==============================================================================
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
    owner_id: Optional[str] = None
    classificacao_inicial: str = "NOVO" # 'NOVO' (Novo Lead) ou 'BASE' (Cliente Base já ativo)
    tipo_cliente: str # 'B2B' ou 'B2C'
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

class NovaOportunidadeBaseRequest(BaseModel):
    account_id: str
    titulo_customizado: Optional[str] = None
    consumo_kg: Optional[float] = None

class DealStageUpdateRequest(BaseModel):
    etapa: str
    evento_gatilho: Optional[str] = None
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

class WhatsAppSendRequest(BaseModel):
    account_id: str
    conteudo: str
    template_utilizado: Optional[str] = None

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        return jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada")

def require_roles(allowed_roles: List[str]):
    def role_checker(user: dict = Depends(get_current_user)):
        if user.get("perfil") not in allowed_roles:
            raise HTTPException(status_code=403, detail=f"Acesso restrito: {allowed_roles}")
        return user
    return role_checker

# ==============================================================================
# ROTAS DE SAÚDE, AUTENTICAÇÃO E EQUIPE
# ==============================================================================
@app.get("/api/health")
def health_check():
    conn = get_db()
    try:
        u_cnt = conn.run("SELECT COUNT(*) FROM users;")[0][0]
        d_cnt = conn.run("SELECT COUNT(*) FROM deals;")[0][0]
        return {"status": "online", "database": "Neon Connected", "users": u_cnt, "deals": d_cnt}
    finally:
        conn.close()

@app.post("/api/auth/login")
def login(payload: LoginRequest):
    conn = get_db()
    try:
        rows = conn.run(
            "SELECT id::text, tenant_id::text, nome, email, senha_hash, perfil FROM users WHERE LOWER(email) = :em AND ativo = TRUE LIMIT 1;",
            em=payload.email.lower().strip()
        )
        if not rows:
            raise HTTPException(status_code=401, detail="E-mail não encontrado")
        user_record = rows_to_dicts(conn, rows)[0]
        if user_record["senha_hash"] != payload.senha:
            raise HTTPException(status_code=401, detail="Senha incorreta")

        token = jwt.encode({
            "sub": user_record["id"],
            "tenant_id": user_record["tenant_id"],
            "nome": user_record["nome"],
            "email": user_record["email"],
            "perfil": user_record["perfil"],
            "exp": datetime.now(timezone.utc) + timedelta(hours=12)
        }, SECRET_KEY, algorithm=ALGORITHM)

        return {
            "access_token": token,
            "user": {
                "id": user_record["id"],
                "nome": user_record["nome"],
                "email": user_record["email"],
                "perfil": user_record["perfil"],
                "tenant_id": user_record["tenant_id"]
            }
        }
    finally:
        conn.close()

@app.get("/api/users/vendedores")
def listar_vendedores_disponiveis(user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT id::text, nome, email, perfil, meta_mensal::float
            FROM users
            WHERE tenant_id = :tid AND ativo = TRUE AND perfil IN ('vendedor', 'gestor')
            ORDER BY nome;
        """, tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

@app.get("/api/admin/users")
def listar_usuarios(user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db()
    try:
        rows = conn.run("SELECT id::text, nome, email, perfil, meta_mensal::float, comissao_percent::float, ativo FROM users WHERE tenant_id = :tid ORDER BY nome;", tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

@app.post("/api/admin/users")
def criar_usuario(payload: UserCreateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            INSERT INTO users (tenant_id, nome, email, senha_hash, perfil, meta_mensal, comissao_percent)
            VALUES (:tid, :nome, :em, :senha, :perfil, :meta, :com)
            RETURNING id::text, nome, email, perfil, meta_mensal::float;
        """, tid=user["tenant_id"], nome=payload.nome, em=payload.email.lower().strip(), senha=payload.senha, perfil=payload.perfil, meta=payload.meta_mensal, com=payload.comissao_percent)
        return rows_to_dicts(conn, rows)[0]
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

# ==============================================================================
# PRODUTOS
# ==============================================================================
@app.get("/api/products")
def listar_produtos(user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT id::text, sku, nome, categoria, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float,
                   registro_anvisa, upsell_sku, cross_sell_skus
            FROM products WHERE tenant_id = :tid AND ativo = TRUE ORDER BY nome;
        """, tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

@app.post("/api/products")
def criar_produto(payload: ProductCreateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            INSERT INTO products (tenant_id, sku, nome, categoria, peso_liquido_kg, preco_b2c, preco_b2b, custo_unitario, registro_anvisa, upsell_sku, cross_sell_skus)
            VALUES (:tid, :sku, :nome, :cat, :peso, :b2c, :b2b, :custo, :anvisa, :upsell, CAST(:cross AS jsonb))
            RETURNING id::text, sku, nome, categoria, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float, registro_anvisa;
        """, tid=user["tenant_id"], sku=payload.sku.upper().strip(), nome=payload.nome, cat=payload.categoria, peso=payload.peso_liquido_kg, b2c=payload.preco_b2c, b2b=payload.preco_b2b, custo=payload.custo_unitario, anvisa=payload.registro_anvisa, upsell=payload.upsell_sku, cross=json.dumps(payload.cross_sell_skus))
        return rows_to_dicts(conn, rows)[0]
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

# ==============================================================================
# CLIENTES (NOVO LEAD vs CLIENTE BASE) + VENDEDOR RESPONSÁVEL + FLUXOS DISTINTOS
# ==============================================================================
@app.get("/api/accounts")
def listar_clientes(user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT a.id::text, a.owner_id::text, COALESCE(u.nome, 'Não atribuído') AS vendedor_responsavel,
                   a.tipo_cliente, a.estagio_relacionamento, a.origem_captacao, a.nome_contato,
                   a.empresa_clinica, a.documento_cro_cnpj, a.whatsapp, a.cidade, a.uf,
                   a.impressoras_3d, a.consumo_estimado_kg_mes::float,
                   TO_CHAR(a.ultima_compra_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS ultima_compra_fmt,
                   (SELECT COUNT(*) FROM billing_orders bo WHERE bo.account_id = a.id) AS total_pedidos_historico
            FROM accounts a
            LEFT JOIN users u ON u.id = a.owner_id
            WHERE a.tenant_id = :tid
            ORDER BY a.criado_em DESC;
        """, tid=user["tenant_id"])
        clientes = rows_to_dicts(conn, rows)
        if user["perfil"] == "vendedor":
            clientes = [c for c in clientes if c["owner_id"] == user["sub"]]
        return clientes
    finally:
        conn.close()

@app.post("/api/accounts")
def criar_cliente_com_fluxo(payload: AccountCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        # Se for vendedor logado e não especificou outro, assume o próprio; se gestor/admin, usa o vendedor selecionado
        candidato_owner = payload.owner_id or (user["sub"] if user["perfil"] == "vendedor" else None)
        owner_id = resolve_valid_user_id(conn, user["tenant_id"], candidato_owner)

        v_row = conn.run("SELECT nome FROM users WHERE id = :oid;", oid=owner_id)
        vendedor_nome = v_row[0][0] if v_row else "Consultor"

        is_base = payload.classificacao_inicial.upper() == "BASE"
        estagio_inicial_conta = "CLIENTE_ATIVO" if is_base else "LEAD"
        etapa_inicial_deal = "BUDGET_ENVIADO" if is_base else "NOVO_LEAD"

        c_rows = conn.run("""
            INSERT INTO accounts (
                tenant_id, owner_id, tipo_cliente, estagio_relacionamento, origem_captacao,
                nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp, email,
                cidade, uf, impressoras_3d, aplicacoes_principais, consumo_estimado_kg_mes,
                ultima_compra_em
            )
            VALUES (
                :tid, :oid, :tipo, :est, :orig,
                :contato, :emp, :doc, :wa, :em,
                :cid, :uf, CAST(:imp AS jsonb), CAST(:apl AS jsonb), :cons,
                CASE WHEN :is_base THEN NOW() - INTERVAL '30 days' ELSE NULL END
            )
            RETURNING id::text, tipo_cliente, estagio_relacionamento, nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp;
        """, tid=user["tenant_id"], oid=owner_id, tipo=payload.tipo_cliente, est=estagio_inicial_conta, orig=payload.origem_captacao,
             contato=payload.nome_contato, emp=payload.empresa_clinica, doc=payload.documento_cro_cnpj, wa=payload.whatsapp,
             em=payload.email, cid=payload.cidade, uf=payload.uf, imp=json.dumps([payload.impressora_3d]),
             apl=json.dumps([payload.aplicacao_principal]), cons=payload.consumo_estimado_kg_mes, is_base=is_base)
        conta = rows_to_dicts(conn, c_rows)[0]

        preco_ref = 149.0 if payload.tipo_cliente == "B2B" else 189.0
        valor_est = round(float(payload.consumo_estimado_kg_mes) * preco_ref, 2)
        prefixo_titulo = "[Cliente Base • Recompra]" if is_base else "[Cliente Novo • Aquisição]"
        titulo_deal = f"{prefixo_titulo} {payload.empresa_clinica} ({payload.consumo_estimado_kg_mes}kg)"

        d_rows = conn.run("""
            INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
            VALUES (:tid, :aid, :uid, :tit, :et, :val, :prob)
            RETURNING id::text, titulo, etapa, valor_estimado::float;
        """, tid=user["tenant_id"], aid=conta["id"], uid=owner_id, tit=titulo_deal, et=etapa_inicial_deal,
             val=valor_est, prob=PROB_ETAPA[etapa_inicial_deal])
        deal_criado = rows_to_dicts(conn, d_rows)[0]

        msg_auditoria = (
            f"[{user['nome']}] Cadastrou {payload.empresa_clinica} como {'CLIENTE BASE (Ativo)' if is_base else 'NOVO LEAD'} "
            f"sob responsabilidade de {vendedor_nome}. Fluxo iniciado em {etapa_inicial_deal}."
        )
        registrar_auditoria(conn, user["tenant_id"], deal_criado["id"], msg_auditoria, None, etapa_inicial_deal)

        return {"account": conta, "deal": deal_criado, "vendedor_responsavel": vendedor_nome}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()

@app.post("/api/accounts/{account_id}/nova-oportunidade-base")
def criar_oportunidade_cliente_base(account_id: str, payload: NovaOportunidadeBaseRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        acc_rows = conn.run("""
            SELECT id::text, owner_id::text, tipo_cliente, estagio_relacionamento, empresa_clinica,
                   consumo_estimado_kg_mes::float, impressoras_3d
            FROM accounts WHERE id = :aid AND tenant_id = :tid;
        """, aid=account_id, tid=user["tenant_id"])
        if not acc_rows:
            raise HTTPException(status_code=404, detail="Cliente não encontrado")
        acc = rows_to_dicts(conn, acc_rows)[0]

        owner_id = resolve_valid_user_id(conn, user["tenant_id"], acc["owner_id"] or user["sub"])
        kg = payload.consumo_kg or acc["consumo_estimado_kg_mes"] or 2.0
        preco_ref = 149.0 if acc["tipo_cliente"] == "B2B" else 189.0
        valor_est = round(float(kg) * preco_ref, 2)
        titulo = payload.titulo_customizado or f"[Cliente Base • Nova Compra] {acc['empresa_clinica']} ({kg}kg)"

        # Cliente Base pula triagem/amostra e inicia direto em Orçamento (BUDGET_ENVIADO)
        etapa_base = "BUDGET_ENVIADO"
        d_rows = conn.run("""
            INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
            VALUES (:tid, :aid, :uid, :tit, :et, :val, :prob)
            RETURNING id::text, titulo, etapa, valor_estimado::float;
        """, tid=user["tenant_id"], aid=account_id, uid=owner_id, tit=titulo, et=etapa_base, val=valor_est, prob=PROB_ETAPA[etapa_base])
        deal = rows_to_dicts(conn, d_rows)[0]

        registrar_auditoria(
            conn, user["tenant_id"], deal["id"],
            f"[{user['nome']}] Abriu Nova Oportunidade para CLIENTE BASE '{acc['empresa_clinica']}' (histórico {acc['consumo_estimado_kg_mes']}kg/mês) direto na etapa de Orçamento.",
            None, etapa_base
        )
        return deal
    finally:
        conn.close()

# ==============================================================================
# FUNIL KANBAN + TRANSIÇÕES AUTOMÁTICAS DE CLASSIFICAÇÃO + PERDA + AUDITORIA
# ==============================================================================
@app.get("/api/deals")
def listar_deals(user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT d.id::text, d.titulo, d.etapa, d.valor_estimado::float, d.probabilidade,
                   d.motivo_perda, d.concorrente_citado, d.preco_concorrente_kg::float,
                   a.id::text AS account_id, a.tipo_cliente, a.estagio_relacionamento,
                   a.nome_contato, a.empresa_clinica, a.documento_cro_cnpj, a.whatsapp,
                   a.impressoras_3d, a.consumo_estimado_kg_mes::float,
                   u.id::text AS vendedor_id, u.nome AS vendedor_nome
            FROM deals d
            JOIN accounts a ON a.id = d.account_id
            JOIN users u ON u.id = d.user_id
            WHERE d.tenant_id = :tid
            ORDER BY d.atualizado_em DESC;
        """, tid=user["tenant_id"])
        deals = rows_to_dicts(conn, rows)
        if user["perfil"] == "vendedor":
            deals = [d for d in deals if d["vendedor_id"] == user["sub"]]
        return deals
    finally:
        conn.close()

@app.patch("/api/deals/{deal_id}/etapa")
def atualizar_etapa_deal(deal_id: str, payload: DealStageUpdateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    if payload.etapa not in PROB_ETAPA:
        raise HTTPException(status_code=400, detail="Etapa inválida")

    conn = get_db()
    try:
        d_rows = conn.run("""
            SELECT d.id::text, d.etapa, d.valor_estimado::float, d.account_id::text, d.user_id::text,
                   a.empresa_clinica, a.estagio_relacionamento
            FROM deals d
            JOIN accounts a ON a.id = d.account_id
            WHERE d.id = :did AND d.tenant_id = :tid;
        """, did=deal_id, tid=user["tenant_id"])
        if not d_rows:
            raise HTTPException(status_code=404, detail="Oportunidade não encontrada")

        deal = rows_to_dicts(conn, d_rows)[0]
        etapa_ant = deal["etapa"]
        nova_etapa = payload.etapa
        estagio_conta_atual = deal["estagio_relacionamento"]
        novo_estagio_conta = estagio_conta_atual

        conn.run("""
            UPDATE deals
            SET etapa = :et, probabilidade = :prob,
                motivo_perda = COALESCE(:mp, motivo_perda),
                concorrente_citado = COALESCE(:conc, concorrente_citado),
                preco_concorrente_kg = COALESCE(:pconc, preco_concorrente_kg),
                atualizado_em = NOW()
            WHERE id = :did;
        """, et=nova_etapa, prob=PROB_ETAPA[nova_etapa], mp=payload.motivo_perda,
             conc=payload.concorrente_citado, pconc=payload.preco_concorrente_kg, did=deal_id)

        # REGRA 1: Cliente Novo em Qualificação Técnica evolui de LEAD -> PROSPECT
        if nova_etapa == "QUALIFICACAO_TECNICA" and estagio_conta_atual == "LEAD":
            novo_estagio_conta = "PROSPECT"
            conn.run("UPDATE accounts SET estagio_relacionamento = 'PROSPECT' WHERE id = :aid;", aid=deal["account_id"])

        # REGRA 2: Venda Fechada (FECHADO_GANHO) -> Evolui PROSPECT/LEAD para CLIENTE_ATIVO (Base), alimenta histórico e gera Faturamento
        billing_created = None
        if nova_etapa == "FECHADO_GANHO" and etapa_ant != "FECHADO_GANHO":
            novo_estagio_conta = "CLIENTE_ATIVO"
            conn.run("""
                UPDATE accounts
                SET estagio_relacionamento = 'CLIENTE_ATIVO', ultima_compra_em = NOW()
                WHERE id = :aid;
            """, aid=deal["account_id"])

            b_rows = conn.run("SELECT id::text FROM budgets WHERE deal_id = :did ORDER BY criado_em DESC LIMIT 1;", did=deal_id)
            bud_id = b_rows[0][0] if b_rows else None

            bo_rows = conn.run("""
                INSERT INTO billing_orders (tenant_id, deal_id, budget_id, account_id, vendedor_id, status_faturamento, valor_faturado)
                VALUES (:tid, :did, :bid, :aid, :uid, 'AGUARDANDO_CONFERENCIA', :val)
                RETURNING id::text, status_faturamento, valor_faturado::float;
            """, tid=user["tenant_id"], did=deal_id, bid=bud_id, aid=deal["account_id"], uid=deal["user_id"], val=deal["valor_estimado"])
            billing_created = rows_to_dicts(conn, bo_rows)[0]

        # REGRA 3: Log completo de auditoria para o Gestor Comercial
        detalhe_perda = f" | Motivo: {payload.motivo_perda} (Concorrente: {payload.concorrente_citado or 'N/I'})" if nova_etapa == "FECHADO_PERDIDO" else ""
        detalhe_conta = f" | Classificação da conta: {estagio_conta_atual} -> {novo_estagio_conta}" if novo_estagio_conta != estagio_conta_atual else ""
        gatilho_txt = payload.evento_gatilho or f"[{user['nome']}] Moveu '{deal['empresa_clinica']}' de {etapa_ant} para {nova_etapa}{detalhe_conta}{detalhe_perda}"

        registrar_auditoria(conn, user["tenant_id"], deal_id, gatilho_txt, etapa_ant, nova_etapa)

        return {
            "deal_id": deal_id,
            "etapa_anterior": etapa_ant,
            "etapa_nova": nova_etapa,
            "estagio_conta": novo_estagio_conta,
            "billing_order": billing_created
        }
    finally:
        conn.close()

# ==============================================================================
# TRILHA DE AUDITORIA PARA O GESTOR COMERCIAL
# ==============================================================================
@app.get("/api/auditoria/logs")
def listar_logs_auditoria(user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT l.id::text, l.evento_gatilho, l.etapa_anterior, l.etapa_nova,
                   TO_CHAR(l.executado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY HH24:MI:SS') AS data_hora,
                   d.titulo AS deal_titulo, a.empresa_clinica, a.estagio_relacionamento,
                   u.nome AS vendedor_responsavel
            FROM automation_logs l
            JOIN deals d ON d.id = l.deal_id
            JOIN accounts a ON a.id = d.account_id
            JOIN users u ON u.id = d.user_id
            WHERE l.tenant_id = :tid
            ORDER BY l.executado_em DESC
            LIMIT 50;
        """, tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

# ==============================================================================
# ORÇAMENTO (BUDGETS)
# ==============================================================================
@app.post("/api/budgets")
def criar_budget_persistido(payload: BudgetCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        p_rows = conn.run("SELECT sku, nome, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float, upsell_sku, cross_sell_skus FROM products WHERE tenant_id = :tid AND ativo = TRUE;", tid=user["tenant_id"])
        prods = rows_to_dicts(conn, p_rows)
        catalogo_dict = {p["sku"]: p for p in prods}

        itens_list = [i.model_dump() for i in payload.itens if i.quantidade > 0]
        if not itens_list:
            raise HTTPException(status_code=400, detail="Adicione ao menos 1 item.")

        calculo = calcular_budget_inteligente(payload.tipo_cliente, itens_list, catalogo_dict)
        valor_final = round(calculo["subtotal"] * (1 - payload.desconto_extra_percent / 100.0), 2)
        codigo_bud = f"Q3D-{datetime.now().strftime('%y%m%d%H%M')}"

        b_rows = conn.run("""
            INSERT INTO budgets (tenant_id, deal_id, codigo_budget, itens, desconto_percent, frete, valor_total, status, validade_ate)
            VALUES (:tid, :did, :cod, CAST(:itens AS jsonb), :desc, 0.00, :val, 'ENVIADO', :val_ate)
            RETURNING id::text, codigo_budget, valor_total::float, status;
        """, tid=user["tenant_id"], did=payload.deal_id, cod=codigo_bud, itens=json.dumps(calculo["itens"]),
             desc=payload.desconto_extra_percent, val=valor_final, val_ate=date.today() + timedelta(days=7))
        budget_salvo = rows_to_dicts(conn, b_rows)[0]

        d_row = conn.run("SELECT etapa FROM deals WHERE id = :did;", did=payload.deal_id)
        etapa_ant = d_row[0][0] if d_row else "QUALIFICACAO_TECNICA"

        conn.run("UPDATE deals SET etapa = 'BUDGET_ENVIADO', probabilidade = 65, valor_estimado = :val, atualizado_em = NOW() WHERE id = :did;",
                 val=valor_final, did=payload.deal_id)

        registrar_auditoria(
            conn, user["tenant_id"], payload.deal_id,
            f"[{user['nome']}] Gerou Orçamento {codigo_bud} no valor de R$ {valor_final:.2f} e avançou oportunidade para Orçamento Enviado.",
            etapa_ant, "BUDGET_ENVIADO"
        )

        return {"budget": budget_salvo, "calculo": calculo, "valor_final": valor_final}
    finally:
        conn.close()

@app.get("/api/budgets")
def listar_budgets(user: dict = Depends(get_current_user)):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT b.id::text, b.codigo_budget, b.valor_total::float, b.status, a.empresa_clinica
            FROM budgets b
            JOIN deals d ON d.id = b.deal_id
            JOIN accounts a ON a.id = d.account_id
            WHERE b.tenant_id = :tid ORDER BY b.criado_em DESC LIMIT 20;
        """, tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

# ==============================================================================
# FATURAMENTO & WHATSAPP
# ==============================================================================
@app.get("/api/faturamento/fila")
def listar_fila_faturamento(user: dict = Depends(require_roles(["admin", "faturista", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            SELECT bo.id::text, bo.status_faturamento, bo.numero_nfe, bo.codigo_rastreio,
                   bo.valor_faturado::float, a.empresa_clinica AS empresa, a.documento_cro_cnpj AS documento,
                   a.tipo_cliente AS tipo, u.nome AS vendedor, b.codigo_budget
            FROM billing_orders bo
            JOIN accounts a ON a.id = bo.account_id
            JOIN users u ON u.id = bo.vendedor_id
            LEFT JOIN budgets b ON b.id = bo.budget_id
            WHERE bo.tenant_id = :tid ORDER BY bo.criado_em DESC;
        """, tid=user["tenant_id"])
        return rows_to_dicts(conn, rows)
    finally:
        conn.close()

@app.patch("/api/faturamento/{order_id}")
def atualizar_faturamento(order_id: str, payload: FaturamentoUpdateRequest, user: dict = Depends(require_roles(["admin", "faturista", "gestor"]))):
    conn = get_db()
    try:
        fat_id = resolve_valid_user_id(conn, user["tenant_id"], user["sub"])
        rows = conn.run("""
            UPDATE billing_orders
            SET status_faturamento = :st, numero_nfe = COALESCE(:nfe, numero_nfe),
                codigo_rastreio = COALESCE(:rast, codigo_rastreio), faturista_id = :fid, faturado_em = NOW()
            WHERE id = :oid AND tenant_id = :tid
            RETURNING id::text, deal_id::text, status_faturamento, numero_nfe, codigo_rastreio;
        """, st=payload.status_faturamento, nfe=payload.numero_nfe, rast=payload.codigo_rastreio, fid=fat_id, oid=order_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Ordem não encontrada")
        updated = rows_to_dicts(conn, rows)[0]
        registrar_auditoria(
            conn, user["tenant_id"], updated["deal_id"],
            f"[{user['nome']}] Faturou pedido (NF-e: {updated['numero_nfe']}, Rastreio: {updated['codigo_rastreio']}).",
            "FECHADO_GANHO", "FECHADO_GANHO"
        )
        return {"message": "Faturamento atualizado", "order": updated}
    finally:
        conn.close()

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