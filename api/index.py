import os, io, json, uuid, time, re, urllib.request, urllib.error
from urllib.parse import urlparse
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Depends, Request, UploadFile, File, Form
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from pydantic import BaseModel
import openpyxl

app = FastAPI(title="Dental3D CRM API - v6.0 Full Suite", version="6.0.0")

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

def calcular_budget_inteligente(tipo_cliente: str, itens: List[Dict[str, Any]], catalogo: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    subtotal = 0.0
    peso_total = 0.0
    itens_calculados = []

    for item in itens:
        sku = item["sku"]
        qtd = int(item["quantidade"])
        prod = catalogo.get(sku)
        if not prod or qtd <= 0:
            continue
        unit = float(prod["preco_b2b"] if tipo_cliente == "B2B" else prod["preco_b2c"])
        total_item = round(unit * qtd, 2)
        subtotal += total_item
        peso_total += float(prod.get("peso_liquido_kg", 1.0)) * qtd
        itens_calculados.append({
            "sku": sku,
            "nome": prod["nome"],
            "quantidade": qtd,
            "preco_unitario": unit,
            "total_item": total_item
        })

    return {
        "itens": itens_calculados,
        "peso_total_kg": round(peso_total, 2),
        "subtotal": round(subtotal, 2)
    }

class NeonHttpConnection:
    def __init__(self, conn_str: str):
        parsed = urlparse(conn_str)
        host = parsed.hostname or ""
        if "-pooler." in host:
            host = host.replace("-pooler.", ".")
        self.endpoint = f"https://{host}/sql"
        self.conn_str = conn_str
        self.columns = []

    def run(self, sql: str, **params):
        ordered_params = []
        def repl(match):
            key = match.group(1)
            if key not in params:
                return match.group(0)
            ordered_params.append(params[key])
            return f"${len(ordered_params)}"

        pg_sql = re.sub(r'(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)', repl, sql)
        payload = json.dumps({"query": pg_sql, "params": ordered_params}, default=str).encode("utf-8")

        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Neon-Connection-String": self.conn_str
            },
            method="POST"
        )

        last_err = None
        for attempt in range(1, 4):
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    fields = body.get("fields", [])
                    self.columns = [{"name": f["name"]} for f in fields]
                    raw_rows = body.get("rows", [])
                    col_names = [f["name"] for f in fields]
                    return [[r.get(c) for c in col_names] for r in raw_rows]
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                raise HTTPException(status_code=400, detail=f"Erro SQL Neon: {err_body}")
            except Exception as e:
                last_err = e
                if attempt < 3:
                    time.sleep(1.0 * attempt)
        raise HTTPException(status_code=503, detail=f"Falha ao comunicar com Neon HTTP: {str(last_err)}")

    def close(self):
        pass

def get_db():
    raw = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "").strip().strip("'").strip('"')
    if raw.startswith("psql "):
        raw = raw[5:].strip().strip("'").strip('"')
    if not raw:
        raise HTTPException(status_code=500, detail="DATABASE_URL não configurada na Vercel.")
    return NeonHttpConnection(raw)

def rows_to_dicts(conn, rows):
    cols = [c["name"] for c in conn.columns]
    return [dict(zip(cols, r)) for r in rows]

_schema_evolutions_checked = False

def ensure_schema_evolutions(conn):
    global _schema_evolutions_checked
    if _schema_evolutions_checked:
        return

    comandos = [
        "CREATE SEQUENCE IF NOT EXISTS seq_oportunidade_numero START WITH 1001 INCREMENT BY 1;",
        "ALTER TABLE deals ADD COLUMN IF NOT EXISTS numero_oportunidade BIGINT;",
        "ALTER TABLE deals ALTER COLUMN numero_oportunidade SET DEFAULT nextval('seq_oportunidade_numero');",
        "UPDATE deals SET numero_oportunidade = nextval('seq_oportunidade_numero') WHERE numero_oportunidade IS NULL;",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_deals_numero_oportunidade ON deals(numero_oportunidade);",
        "ALTER TABLE deals ADD COLUMN IF NOT EXISTS observacao_perda TEXT;",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS gestor_id UUID REFERENCES users(id) ON DELETE SET NULL;",
        "ALTER TABLE automation_logs ALTER COLUMN evento_gatilho TYPE TEXT;",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS cep VARCHAR(15);",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS logradouro VARCHAR(200);",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS numero VARCHAR(30);",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS complemento VARCHAR(120);",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS bairro VARCHAR(120);",
        "ALTER TABLE accounts ADD COLUMN IF NOT EXISTS especialidade VARCHAR(160);",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS transportadora VARCHAR(120);",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS data_prevista_entrega DATE;",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS data_separacao_em TIMESTAMPTZ;",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS data_despacho_em TIMESTAMPTZ;",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS data_entrega_cliente TIMESTAMPTZ;",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS recebedor_nome VARCHAR(120);",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS entregue_no_prazo BOOLEAN DEFAULT TRUE;",
        "ALTER TABLE billing_orders ADD COLUMN IF NOT EXISTS observacao_logistica TEXT;",
        """
        CREATE TABLE IF NOT EXISTS whatsapp_templates (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL,
            titulo VARCHAR(100) NOT NULL,
            conteudo TEXT NOT NULL,
            criado_em TIMESTAMPTZ DEFAULT NOW()
        );
        """
    ]
    for sql_cmd in comandos:
        try:
            conn.run(sql_cmd)
        except Exception:
            pass

    try:
        conn.run("ALTER TABLE billing_orders DROP CONSTRAINT IF EXISTS billing_orders_status_faturamento_check;")
        conn.run("""
            ALTER TABLE billing_orders ADD CONSTRAINT billing_orders_status_faturamento_check
            CHECK (status_faturamento IN (
                'AGUARDANDO_CONFERENCIA',
                'NFE_EMITIDA',
                'EM_SEPARACAO_EMBALAGEM',
                'DESPACHADO_LOGISTICA',
                'DESPACHADO_TRANSPORTADORA',
                'ENTREGUE_CLIENTE',
                'CANCELADO'
            ));
        """)
    except Exception:
        pass

    _schema_evolutions_checked = True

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
    ensure_schema_evolutions(conn)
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
    gestor_id: Optional[str] = None

class UserUpdateRequest(BaseModel):
    nome: str
    email: str
    perfil: str
    meta_mensal: float = 0.0
    comissao_percent: float = 3.0
    ativo: bool = True
    gestor_id: Optional[str] = None
    nova_senha: Optional[str] = None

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

class ProductUpdateRequest(BaseModel):
    sku: str
    nome: str
    categoria: str
    peso_liquido_kg: float
    preco_b2c: float
    preco_b2b: float
    registro_anvisa: Optional[str] = None
    ativo: bool = True

class AccountCreateRequest(BaseModel):
    owner_id: Optional[str] = None
    classificacao_inicial: str = "NOVO"
    tipo_cliente: str
    nome_contato: str
    empresa_clinica: str
    documento_cro_cnpj: str
    whatsapp: str
    email: Optional[str] = None
    cep: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    bairro: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = None
    especialidade: Optional[str] = None
    impressora_3d: str = "Phrozen Sonic Mighty 8K"
    aplicacao_principal: str = "Modelos Ortodônticos"
    consumo_estimado_kg_mes: float = 2.0
    origem_captacao: str = "CADASTRO_DIRETO"

class AccountUpdateRequest(BaseModel):
    owner_id: str
    tipo_cliente: str
    estagio_relacionamento: str
    nome_contato: str
    empresa_clinica: str
    documento_cro_cnpj: str
    whatsapp: str
    cep: Optional[str] = None
    logradouro: Optional[str] = None
    numero: Optional[str] = None
    complemento: Optional[str] = None
    bairro: Optional[str] = None
    cidade: Optional[str] = None
    uf: Optional[str] = None
    consumo_estimado_kg_mes: float

class NovaOportunidadeBaseRequest(BaseModel):
    account_id: str
    titulo_customizado: Optional[str] = None
    consumo_kg: Optional[float] = None

class DealStageUpdateRequest(BaseModel):
    etapa: str
    evento_gatilho: Optional[str] = None
    motivo_perda: Optional[str] = None
    observacao_perda: Optional[str] = None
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

class LogisticaUpdateRequest(BaseModel):
    acao: str
    transportadora: Optional[str] = None
    codigo_rastreio: Optional[str] = None
    data_prevista_entrega: Optional[str] = None
    data_entrega_real: Optional[str] = None
    recebedor_nome: Optional[str] = None
    entregue_no_prazo: bool = True
    observacao_logistica: Optional[str] = None

class WhatsAppSendRequest(BaseModel):
    account_id: str
    conteudo: str
    template_utilizado: Optional[str] = None

class WhatsAppTemplateCreateRequest(BaseModel):
    titulo: str
    conteudo: str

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
# HEALTH, AUTH & CONSULTA OFICIAL CNPJ (RECEITA FEDERAL / BRASILAPI)
# ==============================================================================
@app.get("/api/health")
def health_check():
    conn = get_db()
    ensure_schema_evolutions(conn)
    parsed_db = urlparse(conn.conn_str)
    u_rows = conn.run("SELECT nome, email, perfil, ativo FROM users ORDER BY perfil, nome;")
    users_list = rows_to_dicts(conn, u_rows)
    acc_cnt = conn.run("SELECT COUNT(*) FROM accounts;")[0][0]
    d_cnt = conn.run("SELECT COUNT(*) FROM deals;")[0][0]
    bo_cnt = conn.run("SELECT COUNT(*) FROM billing_orders;")[0][0]
    return {
        "status": "online",
        "build_version": "v6.0-full-suite",
        "neon_host": parsed_db.hostname,
        "counts": {"users": len(users_list), "accounts": acc_cnt, "deals": d_cnt, "billing_orders": bo_cnt},
        "users_in_db": users_list
    }

@app.get("/api/consulta-cnpj/{cnpj}")
def consultar_cnpj_receita(cnpj: str, user: dict = Depends(get_current_user)):
    digits = re.sub(r"\D", "", cnpj or "")
    if len(digits) != 14:
        raise HTTPException(status_code=400, detail="Informe um CNPJ válido com 14 dígitos para consultar na Receita Federal.")

    url = f"https://brasilapi.com.br/api/cnpj/v1/{digits}"
    req = urllib.request.Request(url, headers={"User-Agent": "Dental3D-CRM/6.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            nome_fantasia = (data.get("nome_fantasia") or "").strip()
            razao_social = (data.get("razao_social") or "").strip()
            empresa = nome_fantasia if nome_fantasia else razao_social
            tel_raw = re.sub(r"\D", "", str(data.get("ddd_telefone_1") or ""))
            if len(tel_raw) >= 10:
                tel_fmt = f"({tel_raw[:2]}) {tel_raw[2:7]}-{tel_raw[7:11]}" if len(tel_raw) == 11 else f"({tel_raw[:2]}) {tel_raw[2:6]}-{tel_raw[6:10]}"
            else:
                tel_fmt = ""
            cep_raw = re.sub(r"\D", "", str(data.get("cep") or ""))
            cep_fmt = f"{cep_raw[:5]}-{cep_raw[5:8]}" if len(cep_raw) == 8 else cep_raw
            tipo_log = (data.get("descricao_tipo_de_logradouro") or "").strip()
            logr = (data.get("logradouro") or "").strip()
            logradouro_completo = f"{tipo_log} {logr}".strip()

            return {
                "cnpj": digits,
                "razao_social": razao_social,
                "nome_fantasia": nome_fantasia,
                "empresa_sugerida": empresa,
                "situacao_cadastral": data.get("descricao_situacao_cadastral"),
                "cnae_fiscal_descricao": data.get("cnae_fiscal_descricao"),
                "cep": cep_fmt,
                "logradouro": logradouro_completo,
                "numero": str(data.get("numero") or "").strip(),
                "complemento": str(data.get("complemento") or "").strip(),
                "bairro": str(data.get("bairro") or "").strip(),
                "cidade": str(data.get("municipio") or "").strip(),
                "uf": str(data.get("uf") or "").strip(),
                "telefone": tel_fmt
            }
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise HTTPException(status_code=404, detail="CNPJ não encontrado na base da Receita Federal.")
        raise HTTPException(status_code=502, detail=f"Serviço Receita Federal/BrasilAPI indisponível ({e.code}).")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar CNPJ: {str(e)}")

@app.post("/api/auth/login")
def login(payload: LoginRequest):
    conn = get_db()
    ensure_schema_evolutions(conn)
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

# ==============================================================================
# DASHBOARD KPIS REAIS (COM FILTRO INDIVIDUAL POR VENDEDOR PARA O GESTOR)
# ==============================================================================
@app.get("/api/dashboards/resumo")
def obter_resumo_dashboards(vendedor_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    conn = get_db()
    ensure_schema_evolutions(conn)
    tid = user["tenant_id"]

    filtro_vendedor_sql = ""
    filtro_params: Dict[str, Any] = {"tid": tid}
    if vendedor_id and vendedor_id.strip() and vendedor_id != "TODOS":
        try:
            uuid.UUID(vendedor_id.strip())
            filtro_vendedor_sql = " AND d.user_id = :vid_filtro "
            filtro_params["vid_filtro"] = vendedor_id.strip()
        except Exception:
            pass

    r_fat = conn.run(f"""
        SELECT COALESCE(SUM(d.valor_estimado), 0)::float AS total_fechado,
               COUNT(*)::int AS qtd_vendas
        FROM deals d
        WHERE d.tenant_id = :tid AND d.etapa = 'FECHADO_GANHO' {filtro_vendedor_sql};
    """, **filtro_params)
    fat_geral = rows_to_dicts(conn, r_fat)[0]

    r_pipe = conn.run(f"""
        SELECT COALESCE(SUM(d.valor_estimado), 0)::float AS pipeline_bruto,
               COALESCE(SUM(d.valor_estimado * (d.probabilidade / 100.0)), 0)::float AS forecast_ponderado,
               COUNT(*) FILTER (WHERE d.etapa NOT IN ('FECHADO_GANHO', 'FECHADO_PERDIDO'))::int AS deals_abertos,
               COUNT(*) FILTER (WHERE d.etapa = 'FECHADO_GANHO')::int AS deals_ganhos,
               COUNT(*) FILTER (WHERE d.etapa = 'FECHADO_PERDIDO')::int AS deals_perdidos
        FROM deals d
        WHERE d.tenant_id = :tid {filtro_vendedor_sql};
    """, **filtro_params)
    pipe_geral = rows_to_dicts(conn, r_pipe)[0]

    r_canal = conn.run(f"""
        SELECT a.tipo_cliente,
               COALESCE(SUM(d.valor_estimado), 0)::float AS valor_total,
               COUNT(d.id)::int AS qtd_deals
        FROM deals d
        JOIN accounts a ON a.id = d.account_id
        WHERE d.tenant_id = :tid AND d.etapa != 'FECHADO_PERDIDO' {filtro_vendedor_sql}
        GROUP BY a.tipo_cliente;
    """, **filtro_params)
    canais = {row[0]: {"valor": float(row[1]), "qtd": int(row[2])} for row in r_canal}

    r_etapas = conn.run(f"""
        SELECT d.etapa, COUNT(*)::int AS qtd, COALESCE(SUM(d.valor_estimado), 0)::float AS valor
        FROM deals d
        WHERE d.tenant_id = :tid {filtro_vendedor_sql}
        GROUP BY d.etapa;
    """, **filtro_params)
    por_etapa = rows_to_dicts(conn, r_etapas)

    r_users = conn.run("""
        SELECT u.id::text, u.nome, u.perfil, u.meta_mensal::float, u.comissao_percent::float,
               u.gestor_id::text, COALESCE(g.nome, '') AS gestor_nome,
               COALESCE((SELECT SUM(d.valor_estimado) FROM deals d WHERE d.user_id = u.id AND d.tenant_id = :tid AND d.etapa = 'FECHADO_GANHO'), 0)::float AS realizado_proprio,
               (SELECT COUNT(*)::int FROM deals d WHERE d.user_id = u.id AND d.tenant_id = :tid AND d.etapa = 'FECHADO_GANHO') AS qtd_vendas_proprias,
               COALESCE((SELECT SUM(d.valor_estimado) FROM deals d WHERE d.user_id = u.id AND d.tenant_id = :tid AND d.etapa NOT IN ('FECHADO_GANHO', 'FECHADO_PERDIDO')), 0)::float AS pipeline_proprio,
               (SELECT COUNT(*)::int FROM accounts a WHERE a.owner_id = u.id AND a.tenant_id = :tid) AS clientes_proprios
        FROM users u
        LEFT JOIN users g ON g.id = u.gestor_id
        WHERE u.tenant_id = :tid AND u.ativo = TRUE AND u.perfil IN ('vendedor', 'gestor')
        ORDER BY u.nome;
    """, tid=tid)
    todos_comerciais = rows_to_dicts(conn, r_users)

    ranking_consolidado = []
    for u in todos_comerciais:
        if u["perfil"] == "gestor":
            subordinados = [sub for sub in todos_comerciais if sub["gestor_id"] == u["id"]]
            realizado_equipe = u["realizado_proprio"] + sum(s["realizado_proprio"] for s in subordinados)
            qtd_vendas_equipe = u["qtd_vendas_proprias"] + sum(s["qtd_vendas_proprias"] for s in subordinados)
            pipeline_equipe = u["pipeline_proprio"] + sum(s["pipeline_proprio"] for s in subordinados)
            clientes_equipe = u["clientes_proprios"] + sum(s["clientes_proprios"] for s in subordinados)
            meta_equipe = u["meta_mensal"] if u["meta_mensal"] > 0 else sum(s["meta_mensal"] for s in subordinados)

            ranking_consolidado.append({
                "id": u["id"],
                "nome": u["nome"],
                "perfil": "gestor",
                "gestor_nome": "Gestor Comercial (Equipe Consolidada)",
                "qtd_subordinados": len(subordinados),
                "meta_mensal": meta_equipe,
                "comissao_percent": u["comissao_percent"],
                "realizado": round(realizado_equipe, 2),
                "qtd_vendas_concluidas": qtd_vendas_equipe,
                "pipeline_ativo": round(pipeline_equipe, 2),
                "total_clientes": clientes_equipe
            })
        else:
            ranking_consolidado.append({
                "id": u["id"],
                "nome": u["nome"],
                "perfil": "vendedor",
                "gestor_nome": u["gestor_nome"] or "Sem gestor vinculado",
                "qtd_subordinados": 0,
                "meta_mensal": u["meta_mensal"],
                "comissao_percent": u["comissao_percent"],
                "realizado": round(u["realizado_proprio"], 2),
                "qtd_vendas_concluidas": u["qtd_vendas_proprias"],
                "pipeline_ativo": round(u["pipeline_proprio"], 2),
                "total_clientes": u["clientes_proprios"]
            })

    ranking_consolidado.sort(key=lambda x: (x["realizado"], x["pipeline_ativo"]), reverse=True)
    ranking_somente_vendedores = [r for r in ranking_consolidado if r["perfil"] == "vendedor"]

    uid = user["sub"]
    perfil_logado = user["perfil"]

    if perfil_logado == "gestor":
        ids_equipe = [uid] + [s["id"] for s in todos_comerciais if s["gestor_id"] == uid]
        ids_sql_list = ",".join([f"'{x}'" for x in ids_equipe])
        gestor_info = next((g for g in ranking_consolidado if g["id"] == uid), None)
        meta_ind = gestor_info["meta_mensal"] if gestor_info else 250000.0
        com_pct = gestor_info["comissao_percent"] if gestor_info else 3.0
        filtro_usuario_deals = f"d.user_id IN ({ids_sql_list})"
        filtro_usuario_accounts = f"a.owner_id IN ({ids_sql_list})"
    else:
        r_usr = conn.run("SELECT meta_mensal::float, comissao_percent::float FROM users WHERE id = :uid;", uid=uid)
        meta_ind = float(r_usr[0][0]) if r_usr and r_usr[0][0] else 90000.0
        com_pct = float(r_usr[0][1]) if r_usr and r_usr[0][1] else 3.0
        filtro_usuario_deals = f"d.user_id = '{uid}'"
        filtro_usuario_accounts = f"a.owner_id = '{uid}'"

    r_vend_mes = conn.run(f"""
        SELECT COALESCE(SUM(d.valor_estimado), 0)::float AS total_mes,
               COUNT(d.id)::int AS qtd_vendas_mes
        FROM deals d
        WHERE d.tenant_id = :tid
          AND {filtro_usuario_deals}
          AND d.etapa = 'FECHADO_GANHO'
          AND DATE_TRUNC('month', d.atualizado_em AT TIME ZONE 'America/Sao_Paulo') =
              DATE_TRUNC('month', NOW() AT TIME ZONE 'America/Sao_Paulo');
    """, tid=tid)
    vendas_mes_res = rows_to_dicts(conn, r_vend_mes)[0]
    realizado_ind = float(vendas_mes_res["total_mes"])
    qtd_vendas_mes = int(vendas_mes_res["qtd_vendas_mes"])

    r_vend_vendas_lista = conn.run(f"""
        SELECT d.id::text,
               ('#OP-' || COALESCE(d.numero_oportunidade::text, LEFT(d.id::text, 6))) AS codigo_oportunidade,
               d.titulo, d.valor_estimado::float AS valor,
               TO_CHAR(d.atualizado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_fechamento,
               a.empresa_clinica, a.tipo_cliente, u.nome AS vendedor_nome,
               COALESCE(bo.status_faturamento, 'AGUARDANDO_CONFERENCIA') AS status_faturamento,
               bo.numero_nfe,
               TO_CHAR(bo.data_entrega_cliente AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_entrega_fmt
        FROM deals d
        JOIN accounts a ON a.id = d.account_id
        JOIN users u ON u.id = d.user_id
        LEFT JOIN billing_orders bo ON bo.deal_id = d.id
        WHERE d.tenant_id = :tid
          AND {filtro_usuario_deals}
          AND d.etapa = 'FECHADO_GANHO'
          AND DATE_TRUNC('month', d.atualizado_em AT TIME ZONE 'America/Sao_Paulo') =
              DATE_TRUNC('month', NOW() AT TIME ZONE 'America/Sao_Paulo')
        ORDER BY d.atualizado_em DESC;
    """, tid=tid)
    vendas_realizadas_mes_lista = rows_to_dicts(conn, r_vend_vendas_lista)

    r_vend_pipe = conn.run(f"""
        SELECT COALESCE(SUM(valor_estimado), 0)::float AS pipe,
               COUNT(*)::int AS abertos
        FROM deals d WHERE d.tenant_id = :tid AND {filtro_usuario_deals} AND d.etapa NOT IN ('FECHADO_GANHO', 'FECHADO_PERDIDO');
    """, tid=tid)
    pipe_ind = rows_to_dicts(conn, r_vend_pipe)[0]

    r_vend_carteira = conn.run(f"""
        SELECT a.id::text, a.empresa_clinica, a.nome_contato, a.tipo_cliente, a.estagio_relacionamento,
               a.consumo_estimado_kg_mes::float, a.whatsapp,
               last_ord.status_faturamento AS ultimo_status_logistica,
               TO_CHAR(last_ord.data_entrega_cliente AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_entrega_cliente_fmt,
               COALESCE(last_ord.entregue_no_prazo, TRUE) AS entregue_no_prazo,
               last_ord.recebedor_nome,
               EXTRACT(DAY FROM (NOW() - last_ord.data_entrega_cliente))::int AS dias_desde_entrega
        FROM accounts a
        LEFT JOIN LATERAL (
            SELECT bo.status_faturamento, bo.data_entrega_cliente, bo.entregue_no_prazo, bo.recebedor_nome
            FROM billing_orders bo
            WHERE bo.account_id = a.id
            ORDER BY COALESCE(bo.data_entrega_cliente, bo.criado_em) DESC
            LIMIT 1
        ) last_ord ON TRUE
        WHERE a.tenant_id = :tid AND {filtro_usuario_accounts}
        ORDER BY (last_ord.data_entrega_cliente IS NOT NULL) DESC,
                 a.estagio_relacionamento = 'CLIENTE_ATIVO' DESC,
                 a.consumo_estimado_kg_mes DESC
        LIMIT 10;
    """, tid=tid)
    carteira_vendedor = rows_to_dicts(conn, r_vend_carteira)

    total_encerrados = pipe_geral["deals_ganhos"] + pipe_geral["deals_perdidos"]
    taxa_conversao = round((pipe_geral["deals_ganhos"] / total_encerrados) * 100, 1) if total_encerrados > 0 else 0.0

    return {
        "gestor": {
            "filtro_vendedor_id": vendedor_id or "TODOS",
            "receita_faturada": fat_geral["total_fechado"],
            "qtd_pedidos_faturados": fat_geral["qtd_vendas"],
            "pipeline_bruto": pipe_geral["pipeline_bruto"],
            "forecast_ponderado": round(pipe_geral["forecast_ponderado"], 2),
            "deals_abertos": pipe_geral["deals_abertos"],
            "deals_ganhos": pipe_geral["deals_ganhos"],
            "deals_perdidos": pipe_geral["deals_perdidos"],
            "taxa_conversao": taxa_conversao,
            "b2b_valor": canais.get("B2B", {}).get("valor", 0.0),
            "b2c_valor": canais.get("B2C", {}).get("valor", 0.0),
            "por_etapa": por_etapa,
            "ranking_consolidado": ranking_consolidado,
            "ranking_vendedores": ranking_somente_vendedores
        },
        "vendedor": {
            "mes_referencia": datetime.now().strftime("%m/%Y"),
            "escopo_equipe": perfil_logado == "gestor",
            "meta_mensal": meta_ind,
            "realizado": realizado_ind,
            "qtd_vendas_mes": qtd_vendas_mes,
            "vendas_mes_lista": vendas_realizadas_mes_lista,
            "percentual_meta": round((realizado_ind / meta_ind) * 100, 1) if meta_ind > 0 else 0.0,
            "comissao_projetada": round(realizado_ind * (com_pct / 100.0), 2),
            "comissao_percent": com_pct,
            "pipeline_ativo": pipe_ind["pipe"],
            "deals_abertos": pipe_ind["abertos"],
            "carteira": carteira_vendedor
        }
    }

# ==============================================================================
# USUÁRIOS / EQUIPE & PRODUTOS
# ==============================================================================
@app.get("/api/users/vendedores")
def listar_vendedores_disponiveis(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.run("""
        SELECT id::text, nome, email, perfil, meta_mensal::float
        FROM users
        WHERE tenant_id = :tid AND ativo = TRUE AND perfil IN ('vendedor', 'gestor')
        ORDER BY nome;
    """, tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

@app.get("/api/admin/users")
def listar_usuarios(user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    rows = conn.run("""
        SELECT u.id::text, u.nome, u.email, u.perfil, u.meta_mensal::float,
               u.comissao_percent::float, u.ativo, u.gestor_id::text,
               COALESCE(g.nome, '') AS gestor_nome
        FROM users u
        LEFT JOIN users g ON g.id = u.gestor_id
        WHERE u.tenant_id = :tid
        ORDER BY u.perfil = 'gestor' DESC, u.nome;
    """, tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

@app.post("/api/admin/users")
def criar_usuario(payload: UserCreateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    if payload.perfil not in ("admin", "gestor", "vendedor", "faturista", "logistica"):
        raise HTTPException(status_code=400, detail="Perfil inválido")
    conn = get_db()
    ensure_schema_evolutions(conn)
    try:
        gid = payload.gestor_id if (payload.perfil == "vendedor" and payload.gestor_id) else None
        rows = conn.run("""
            INSERT INTO users (tenant_id, nome, email, senha_hash, perfil, meta_mensal, comissao_percent, gestor_id)
            VALUES (:tid, :nome, :em, :senha, :perfil, :meta, :com, :gid)
            RETURNING id::text, nome, email, perfil, meta_mensal::float;
        """, tid=user["tenant_id"], nome=payload.nome, em=payload.email.lower().strip(), senha=payload.senha,
             perfil=payload.perfil, meta=payload.meta_mensal, com=payload.comissao_percent, gid=gid)
        return rows_to_dicts(conn, rows)[0]
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.patch("/api/admin/users/{user_id}")
def atualizar_usuario(user_id: str, payload: UserUpdateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    if payload.perfil not in ("admin", "gestor", "vendedor", "faturista", "logistica"):
        raise HTTPException(status_code=400, detail="Perfil inválido")
    conn = get_db()
    ensure_schema_evolutions(conn)
    try:
        gid = payload.gestor_id if (payload.perfil == "vendedor" and payload.gestor_id) else None
        if payload.nova_senha and payload.nova_senha.strip():
            rows = conn.run("""
                UPDATE users
                SET nome = :nome, email = :em, perfil = :perfil, meta_mensal = :meta,
                    comissao_percent = :com, ativo = :ativo, gestor_id = :gid, senha_hash = :senha
                WHERE id = :uid AND tenant_id = :tid
                RETURNING id::text, nome, email, perfil, meta_mensal::float, comissao_percent::float, ativo;
            """, nome=payload.nome, em=payload.email.lower().strip(), perfil=payload.perfil,
                 meta=payload.meta_mensal, com=payload.comissao_percent, ativo=payload.ativo,
                 gid=gid, senha=payload.nova_senha.strip(), uid=user_id, tid=user["tenant_id"])
        else:
            rows = conn.run("""
                UPDATE users
                SET nome = :nome, email = :em, perfil = :perfil, meta_mensal = :meta,
                    comissao_percent = :com, ativo = :ativo, gestor_id = :gid
                WHERE id = :uid AND tenant_id = :tid
                RETURNING id::text, nome, email, perfil, meta_mensal::float, comissao_percent::float, ativo;
            """, nome=payload.nome, em=payload.email.lower().strip(), perfil=payload.perfil,
                 meta=payload.meta_mensal, com=payload.comissao_percent, ativo=payload.ativo,
                 gid=gid, uid=user_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Usuário não encontrado")
        return rows_to_dicts(conn, rows)[0]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/products")
def listar_produtos(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.run("""
        SELECT id::text, sku, nome, categoria, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float,
               registro_anvisa, upsell_sku, cross_sell_skus
        FROM products WHERE tenant_id = :tid AND ativo = TRUE ORDER BY nome;
    """, tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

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

@app.patch("/api/products/{product_id}")
def atualizar_produto(product_id: str, payload: ProductUpdateRequest, user: dict = Depends(require_roles(["admin", "gestor"]))):
    conn = get_db()
    try:
        rows = conn.run("""
            UPDATE products
            SET sku = :sku, nome = :nome, categoria = :cat, peso_liquido_kg = :peso,
                preco_b2c = :b2c, preco_b2b = :b2b, registro_anvisa = :anvisa, ativo = :ativo
            WHERE id = :pid AND tenant_id = :tid
            RETURNING id::text, sku, nome, categoria, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float, registro_anvisa, ativo;
        """, sku=payload.sku.upper().strip(), nome=payload.nome, cat=payload.categoria,
             peso=payload.peso_liquido_kg, b2c=payload.preco_b2c, b2b=payload.preco_b2b,
             anvisa=payload.registro_anvisa, ativo=payload.ativo, pid=product_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Produto não encontrado")
        return rows_to_dicts(conn, rows)[0]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ==============================================================================
# CLIENTES & LEADS (COM ENDEREÇO COMPLETO + IMPORTAÇÃO DE PLANILHA XLSX)
# ==============================================================================
@app.get("/api/accounts")
def listar_clientes(user: dict = Depends(get_current_user)):
    conn = get_db()
    ensure_schema_evolutions(conn)
    rows = conn.run("""
        SELECT a.id::text, a.owner_id::text, COALESCE(u.nome, 'Não atribuído') AS vendedor_responsavel,
               a.tipo_cliente, a.estagio_relacionamento, a.origem_captacao, a.nome_contato,
               a.empresa_clinica, a.documento_cro_cnpj, a.whatsapp,
               a.cep, a.logradouro, a.numero, a.complemento, a.bairro, a.cidade, a.uf, a.especialidade,
               a.impressoras_3d, a.consumo_estimado_kg_mes::float,
               (SELECT COUNT(*) FROM billing_orders bo WHERE bo.account_id = a.id)::int AS total_pedidos_historico
        FROM accounts a
        LEFT JOIN users u ON u.id = a.owner_id
        WHERE a.tenant_id = :tid
        ORDER BY a.criado_em DESC;
    """, tid=user["tenant_id"])
    clientes = rows_to_dicts(conn, rows)
    if user["perfil"] == "vendedor":
        clientes = [c for c in clientes if c["owner_id"] == user["sub"]]
    return clientes

@app.post("/api/accounts")
def criar_cliente_com_fluxo(payload: AccountCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    try:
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
                cep, logradouro, numero, complemento, bairro, cidade, uf, especialidade,
                impressoras_3d, aplicacoes_principais, consumo_estimado_kg_mes, ultima_compra_em
            )
            VALUES (
                :tid, :oid, :tipo, :est, :orig,
                :contato, :emp, :doc, :wa, :em,
                :cep, :logr, :num, :comp, :bairro, :cid, :uf, :esp,
                CAST(:imp AS jsonb), CAST(:apl AS jsonb), :cons,
                CASE WHEN :is_base THEN NOW() - INTERVAL '30 days' ELSE NULL END
            )
            RETURNING id::text, tipo_cliente, estagio_relacionamento, nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp;
        """, tid=user["tenant_id"], oid=owner_id, tipo=payload.tipo_cliente, est=estagio_inicial_conta, orig=payload.origem_captacao,
             contato=payload.nome_contato, emp=payload.empresa_clinica, doc=payload.documento_cro_cnpj, wa=payload.whatsapp,
             em=payload.email, cep=payload.cep, logr=payload.logradouro, num=payload.numero, comp=payload.complemento,
             bairro=payload.bairro, cid=payload.cidade, uf=payload.uf, esp=payload.especialidade,
             imp=json.dumps([payload.impressora_3d]), apl=json.dumps([payload.aplicacao_principal]),
             cons=payload.consumo_estimado_kg_mes, is_base=is_base)
        conta = rows_to_dicts(conn, c_rows)[0]

        preco_ref = 149.0 if payload.tipo_cliente == "B2B" else 189.0
        valor_est = round(float(payload.consumo_estimado_kg_mes) * preco_ref, 2)
        prefixo_titulo = "[Cliente Base • Recompra]" if is_base else "[Cliente Novo • Aquisição]"
        titulo_deal = f"{prefixo_titulo} {payload.empresa_clinica} ({payload.consumo_estimado_kg_mes}kg)"

        d_rows = conn.run("""
            INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
            VALUES (:tid, :aid, :uid, :tit, :et, :val, :prob)
            RETURNING id::text, COALESCE(numero_oportunidade, 0)::int AS numero_oportunidade,
                      ('#OP-' || COALESCE(numero_oportunidade::text, LEFT(id::text, 6))) AS codigo_oportunidade,
                      titulo, etapa, valor_estimado::float;
        """, tid=user["tenant_id"], aid=conta["id"], uid=owner_id, tit=titulo_deal, et=etapa_inicial_deal,
             val=valor_est, prob=PROB_ETAPA[etapa_inicial_deal])
        deal_criado = rows_to_dicts(conn, d_rows)[0]

        msg_auditoria = (
            f"[{user['nome']}] Cadastrou {payload.empresa_clinica} ({deal_criado['codigo_oportunidade']}) como {'CLIENTE BASE' if is_base else 'NOVO LEAD'} "
            f"sob responsabilidade de {vendedor_nome}."
        )
        registrar_auditoria(conn, user["tenant_id"], deal_criado["id"], msg_auditoria, None, etapa_inicial_deal)

        return {"account": conta, "deal": deal_criado, "vendedor_responsavel": vendedor_nome}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/accounts/importar-planilha")
async def importar_clientes_planilha(
    arquivo: UploadFile = File(...),
    owner_id: Optional[str] = Form(None),
    user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))
):
    conn = get_db()
    ensure_schema_evolutions(conn)
    if not arquivo.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Envie um arquivo Excel (.xlsx) válido.")

    raw_bytes = await arquivo.read()
    wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    ws = wb["Dentistas e Clínicas BH"] if "Dentistas e Clínicas BH" in wb.sheetnames else wb.active

    rows_iter = list(ws.iter_rows(values_only=True))
    if len(rows_iter) < 2:
        raise HTTPException(status_code=400, detail="Planilha vazia ou sem linhas de dados.")

    headers = [str(h or "").strip().lower() for h in rows_iter[0]]
    def col_idx(keywords):
        for idx, h in enumerate(headers):
            if any(k in h for k in keywords):
                return idx
        return None

    idx_emp = col_idx(["razão social", "razao social", "clínica", "clinica", "dentista"])
    idx_cont = col_idx(["contato"])
    idx_doc = col_idx(["cnpj", "cro"])
    idx_wa = col_idx(["whatsapp", "telefone"])
    idx_esp = col_idx(["especialidade", "categoria"])
    idx_end = col_idx(["endereço", "endereco", "bairro"])

    if idx_emp is None:
        raise HTTPException(status_code=400, detail="Coluna 'Razão Social / Clínica ou Nome do Dentista' não encontrada na planilha.")

    candidato_owner = owner_id or (user["sub"] if user["perfil"] == "vendedor" else None)
    vendedor_id = resolve_valid_user_id(conn, user["tenant_id"], candidato_owner)

    existentes_rows = conn.run("SELECT LOWER(TRIM(empresa_clinica)) FROM accounts WHERE tenant_id = :tid;", tid=user["tenant_id"])
    existentes_set = {r[0] for r in existentes_rows if r[0]}

    importados = 0
    ignorados = 0

    for row in rows_iter[1:]:
        if not row or idx_emp >= len(row) or not row[idx_emp]:
            continue
        empresa = str(row[idx_emp]).strip()
        if not empresa or empresa.lower() in existentes_set:
            ignorados += 1
            continue

        contato_raw = str(row[idx_cont]).strip() if (idx_cont is not None and idx_cont < len(row) and row[idx_cont]) else ""
        if not contato_raw or "não informado" in contato_raw.lower():
            contato = "A identificar"
        else:
            contato = contato_raw

        doc_raw = str(row[idx_doc]).strip() if (idx_doc is not None and idx_doc < len(row) and row[idx_doc]) else ""
        doc_digits = re.sub(r"\D", "", doc_raw)
        is_cnpj = ("/" in doc_raw) or len(doc_digits) >= 13 or any(k in empresa.lower() for k in ["odontologia", "clínica", "clinica", "implantes", "saúde", "saude", "centro", "instituto", "lab", "studio", "spa"])
        tipo_cli = "B2B" if is_cnpj else "B2C"
        doc_final = doc_raw if (doc_raw and "não informado" not in doc_raw.lower()) else ("Pendente CNPJ" if tipo_cli == "B2B" else "Pendente CRO")

        wa_raw = str(row[idx_wa]).strip() if (idx_wa is not None and idx_wa < len(row) and row[idx_wa]) else ""
        wa_final = wa_raw if (wa_raw and "não informado" not in wa_raw.lower()) else "(31) 00000-0000"

        esp_raw = str(row[idx_esp]).strip() if (idx_esp is not None and idx_esp < len(row) and row[idx_esp]) else "Odontologia Geral"
        end_raw = str(row[idx_end]).strip() if (idx_end is not None and idx_end < len(row) and row[idx_end]) else ""

        c_rows = conn.run("""
            INSERT INTO accounts (
                tenant_id, owner_id, tipo_cliente, estagio_relacionamento, origem_captacao,
                nome_contato, empresa_clinica, documento_cro_cnpj, whatsapp,
                logradouro, bairro, cidade, uf, especialidade,
                impressoras_3d, aplicacoes_principais, consumo_estimado_kg_mes
            )
            VALUES (
                :tid, :oid, :tipo, 'LEAD', 'IMPORTACAO_PLANILHA',
                :contato, :emp, :doc, :wa,
                :logr, :bairro, 'Belo Horizonte', 'MG', :esp,
                '["Impressora 3D Dental"]'::jsonb, '["Resinas Odontológicas"]'::jsonb, 3.0
            )
            RETURNING id::text;
        """, tid=user["tenant_id"], oid=vendedor_id, tipo=tipo_cli, contato=contato, emp=empresa,
             doc=doc_final, wa=wa_final, logr=end_raw, bairro=end_raw[:100], esp=esp_raw[:150])

        acc_id = c_rows[0][0]
        valor_est = round(3.0 * (149.0 if tipo_cli == "B2B" else 189.0), 2)
        titulo_deal = f"[Importação BH • Aquisição] {empresa} (3.0kg)"
        d_rows = conn.run("""
            INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
            VALUES (:tid, :aid, :uid, :tit, 'NOVO_LEAD', :val, 10)
            RETURNING id::text;
        """, tid=user["tenant_id"], aid=acc_id, uid=vendedor_id, tit=titulo_deal, val=valor_est)

        existentes_set.add(empresa.lower())
        importados += 1

    return {
        "importados": importados,
        "ignorados_duplicados": ignorados,
        "arquivo": arquivo.filename
    }

@app.patch("/api/accounts/{account_id}")
def editar_cliente_e_reatribuir(account_id: str, payload: AccountUpdateRequest, user: dict = Depends(require_roles(["admin"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    try:
        ant_rows = conn.run("""
            SELECT a.id::text, a.owner_id::text, COALESCE(u.nome, 'N/A') AS vend_ant, a.empresa_clinica
            FROM accounts a
            LEFT JOIN users u ON u.id = a.owner_id
            WHERE a.id = :aid AND a.tenant_id = :tid;
        """, aid=account_id, tid=user["tenant_id"])
        if not ant_rows:
            raise HTTPException(status_code=404, detail="Cliente não encontrado.")
        ant = rows_to_dicts(conn, ant_rows)[0]

        novo_owner_id = resolve_valid_user_id(conn, user["tenant_id"], payload.owner_id)
        nv_row = conn.run("SELECT nome FROM users WHERE id = :oid;", oid=novo_owner_id)
        novo_vend_nome = nv_row[0][0] if nv_row else "Consultor"

        conn.run("""
            UPDATE accounts
            SET owner_id = :oid,
                tipo_cliente = :tipo,
                estagio_relacionamento = :est,
                nome_contato = :contato,
                empresa_clinica = :emp,
                documento_cro_cnpj = :doc,
                whatsapp = :wa,
                cep = :cep,
                logradouro = :logr,
                numero = :num,
                complemento = :comp,
                bairro = :bairro,
                cidade = :cid,
                uf = :uf,
                consumo_estimado_kg_mes = :cons
            WHERE id = :aid AND tenant_id = :tid;
        """, oid=novo_owner_id, tipo=payload.tipo_cliente, est=payload.estagio_relacionamento,
             contato=payload.nome_contato, emp=payload.empresa_clinica, doc=payload.documento_cro_cnpj,
             wa=payload.whatsapp, cep=payload.cep, logr=payload.logradouro, num=payload.numero,
             comp=payload.complemento, bairro=payload.bairro, cid=payload.cidade, uf=payload.uf,
             cons=payload.consumo_estimado_kg_mes, aid=account_id, tid=user["tenant_id"])

        deals_abertos = conn.run("""
            UPDATE deals
            SET user_id = :oid, atualizado_em = NOW()
            WHERE account_id = :aid AND tenant_id = :tid AND etapa NOT IN ('FECHADO_GANHO', 'FECHADO_PERDIDO')
            RETURNING id::text, etapa;
        """, oid=novo_owner_id, aid=account_id, tid=user["tenant_id"])

        if str(ant["owner_id"]) != str(novo_owner_id) and deals_abertos:
            for d_row in deals_abertos:
                registrar_auditoria(
                    conn, user["tenant_id"], d_row[0],
                    f"[{user['nome']}] Transferiu carteira de '{payload.empresa_clinica}' de {ant['vend_ant']} para {novo_vend_nome}.",
                    d_row[1], d_row[1]
                )

        return {"message": "Cliente atualizado com sucesso", "vendedor_responsavel": novo_vend_nome}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/accounts/{account_id}/nova-oportunidade-base")
def criar_oportunidade_cliente_base(account_id: str, payload: NovaOportunidadeBaseRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    acc_rows = conn.run("""
        SELECT id::text, owner_id::text, tipo_cliente, estagio_relacionamento, empresa_clinica,
               consumo_estimado_kg_mes::float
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

    etapa_base = "BUDGET_ENVIADO"
    d_rows = conn.run("""
        INSERT INTO deals (tenant_id, account_id, user_id, titulo, etapa, valor_estimado, probabilidade)
        VALUES (:tid, :aid, :uid, :tit, :et, :val, :prob)
        RETURNING id::text, COALESCE(numero_oportunidade, 0)::int AS numero_oportunidade,
                  ('#OP-' || COALESCE(numero_oportunidade::text, LEFT(id::text, 6))) AS codigo_oportunidade,
                  titulo, etapa, valor_estimado::float;
    """, tid=user["tenant_id"], aid=account_id, uid=owner_id, tit=titulo, et=etapa_base, val=valor_est, prob=PROB_ETAPA[etapa_base])
    deal = rows_to_dicts(conn, d_rows)[0]

    registrar_auditoria(
        conn, user["tenant_id"], deal["id"],
        f"[{user['nome']}] Abriu Nova Oportunidade {deal['codigo_oportunidade']} para CLIENTE BASE '{acc['empresa_clinica']}'.",
        None, etapa_base
    )
    return deal

# ==============================================================================
# DEALS, DESFAZER ÚLTIMA AÇÃO, EXCLUSÃO, AUDITORIA & ORÇAMENTOS
# ==============================================================================
@app.get("/api/deals")
def listar_deals(user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    rows = conn.run("""
        SELECT d.id::text,
               COALESCE(d.numero_oportunidade, 0)::int AS numero_oportunidade,
               ('#OP-' || COALESCE(d.numero_oportunidade::text, LEFT(d.id::text, 6))) AS codigo_oportunidade,
               d.titulo, d.etapa, d.valor_estimado::float, d.probabilidade,
               d.motivo_perda, d.observacao_perda, d.concorrente_citado, d.preco_concorrente_kg::float,
               TO_CHAR(COALESCE((to_jsonb(d)->>'criado_em')::timestamptz, d.atualizado_em) AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY HH24:MI') AS criado_em_fmt,
               TO_CHAR(d.atualizado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY HH24:MI') AS atualizado_em_fmt,
               a.id::text AS account_id, a.tipo_cliente, a.estagio_relacionamento,
               a.nome_contato, a.empresa_clinica, a.documento_cro_cnpj, a.whatsapp,
               to_jsonb(a)->>'cep' AS cep,
               to_jsonb(a)->>'logradouro' AS logradouro,
               to_jsonb(a)->>'numero' AS numero,
               to_jsonb(a)->>'bairro' AS bairro,
               a.cidade, a.uf,
               u.id::text AS vendedor_id, u.nome AS vendedor_nome,
               b.codigo_budget, b.itens AS itens_budget,
               bo.status_faturamento, bo.numero_nfe, bo.codigo_rastreio,
               to_jsonb(bo)->>'transportadora' AS transportadora,
               TO_CHAR((to_jsonb(bo)->>'data_entrega_cliente')::timestamptz AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_entrega_fmt
        FROM deals d
        JOIN accounts a ON a.id = d.account_id
        JOIN users u ON u.id = d.user_id
        LEFT JOIN LATERAL (
            SELECT codigo_budget, itens FROM budgets WHERE deal_id = d.id ORDER BY criado_em DESC LIMIT 1
        ) b ON TRUE
        LEFT JOIN LATERAL (
            SELECT * FROM billing_orders WHERE deal_id = d.id ORDER BY criado_em DESC LIMIT 1
        ) bo ON TRUE
        WHERE d.tenant_id = :tid
        ORDER BY d.atualizado_em DESC;
    """, tid=user["tenant_id"])
    deals = rows_to_dicts(conn, rows)
    if user["perfil"] == "vendedor":
        deals = [d for d in deals if d["vendedor_id"] == user["sub"]]
    return deals

@app.patch("/api/deals/{deal_id}/etapa")
def atualizar_etapa_deal(deal_id: str, payload: DealStageUpdateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    if payload.etapa not in PROB_ETAPA:
        raise HTTPException(status_code=400, detail="Etapa inválida")

    conn = get_db()
    ensure_schema_evolutions(conn)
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
            observacao_perda = COALESCE(:obsp, observacao_perda),
            concorrente_citado = COALESCE(:conc, concorrente_citado),
            preco_concorrente_kg = COALESCE(:pconc, preco_concorrente_kg),
            atualizado_em = NOW()
        WHERE id = :did;
    """, et=nova_etapa, prob=PROB_ETAPA[nova_etapa], mp=payload.motivo_perda,
         obsp=payload.observacao_perda, conc=payload.concorrente_citado,
         pconc=payload.preco_concorrente_kg, did=deal_id)

    if nova_etapa == "QUALIFICACAO_TECNICA" and estagio_conta_atual == "LEAD":
        novo_estagio_conta = "PROSPECT"
        conn.run("UPDATE accounts SET estagio_relacionamento = 'PROSPECT' WHERE id = :aid;", aid=deal["account_id"])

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
            INSERT INTO billing_orders (tenant_id, deal_id, budget_id, account_id, vendedor_id, status_faturamento, valor_faturado, data_prevista_entrega)
            VALUES (:tid, :did, :bid, :aid, :uid, 'AGUARDANDO_CONFERENCIA', :val, CURRENT_DATE + INTERVAL '3 days')
            RETURNING id::text, status_faturamento, valor_faturado::float;
        """, tid=user["tenant_id"], did=deal_id, bid=bud_id, aid=deal["account_id"], uid=deal["user_id"], val=deal["valor_estimado"])
        billing_created = rows_to_dicts(conn, bo_rows)[0]

    obs_txt = f" | Obs: {payload.observacao_perda}" if payload.observacao_perda else ""
    detalhe_perda = f" | Motivo: {payload.motivo_perda} (Concorrente: {payload.concorrente_citado or 'N/I'}){obs_txt}" if nova_etapa == "FECHADO_PERDIDO" else ""
    detalhe_conta = f" | Conta: {estagio_conta_atual} -> {novo_estagio_conta}" if novo_estagio_conta != estagio_conta_atual else ""
    gatilho_txt = payload.evento_gatilho or f"[{user['nome']}] Moveu '{deal['empresa_clinica']}' de {etapa_ant} para {nova_etapa}{detalhe_conta}{detalhe_perda}"

    registrar_auditoria(conn, user["tenant_id"], deal_id, gatilho_txt, etapa_ant, nova_etapa)

    return {
        "deal_id": deal_id,
        "etapa_anterior": etapa_ant,
        "etapa_nova": nova_etapa,
        "estagio_conta": novo_estagio_conta,
        "billing_order": billing_created
    }

@app.post("/api/deals/{deal_id}/desfazer")
def desfazer_ultima_acao_deal(deal_id: str, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)

    d_rows = conn.run("""
        SELECT d.id::text, d.etapa, d.account_id::text, d.user_id::text, a.empresa_clinica
        FROM deals d
        JOIN accounts a ON a.id = d.account_id
        WHERE d.id = :did AND d.tenant_id = :tid;
    """, did=deal_id, tid=user["tenant_id"])
    if not d_rows:
        raise HTTPException(status_code=404, detail="Oportunidade não encontrada.")
    deal = rows_to_dicts(conn, d_rows)[0]

    if user["perfil"] == "vendedor" and deal["user_id"] != user["sub"]:
        raise HTTPException(status_code=403, detail="Você só pode desfazer ações da sua própria carteira.")

    # Busca o último log com etapa_anterior diferente da atual
    log_rows = conn.run("""
        SELECT id::text, etapa_anterior, etapa_nova
        FROM automation_logs
        WHERE deal_id = :did AND tenant_id = :tid AND etapa_anterior IS NOT NULL AND etapa_anterior <> :et_atual
        ORDER BY executado_em DESC
        LIMIT 1;
    """, did=deal_id, tid=user["tenant_id"], et_atual=deal["etapa"])

    # Fallback para ordem sequencial do funil se não houver log com etapa_anterior
    ordem_etapas = ["NOVO_LEAD", "QUALIFICACAO_TECNICA", "AMOSTRA_CALIBRACAO", "BUDGET_ENVIADO", "NEGOCIACAO", "FECHADO_GANHO"]
    if log_rows:
        etapa_destino = log_rows[0][1]
    elif deal["etapa"] in ordem_etapas and ordem_etapas.index(deal["etapa"]) > 0:
        etapa_destino = ordem_etapas[ordem_etapas.index(deal["etapa"]) - 1]
    elif deal["etapa"] == "FECHADO_PERDIDO":
        etapa_destino = "NEGOCIACAO"
    else:
        raise HTTPException(status_code=400, detail="A oportunidade já está na etapa inicial (Novo Lead) e não possui ação anterior para desfazer.")

    # Se estava em FECHADO_GANHO e ainda não foi entregue/faturado com NF-e, remove ordem pendente de faturamento
    if deal["etapa"] == "FECHADO_GANHO":
        bo_check = conn.run("SELECT COUNT(*)::int FROM billing_orders WHERE deal_id = :did AND numero_nfe IS NOT NULL;", did=deal_id)
        if bo_check and int(bo_check[0][0]) > 0:
            raise HTTPException(status_code=400, detail="Não é possível desfazer fechamento de oportunidade que já possui NF-e emitida.")
        conn.run("DELETE FROM billing_orders WHERE deal_id = :did AND numero_nfe IS NULL;", did=deal_id)

    conn.run("""
        UPDATE deals
        SET etapa = :et_dest,
            probabilidade = :prob,
            motivo_perda = CASE WHEN :et_atual = 'FECHADO_PERDIDO' THEN NULL ELSE motivo_perda END,
            observacao_perda = CASE WHEN :et_atual = 'FECHADO_PERDIDO' THEN NULL ELSE observacao_perda END,
            atualizado_em = NOW()
        WHERE id = :did;
    """, et_dest=etapa_destino, prob=PROB_ETAPA.get(etapa_destino, 10), et_atual=deal["etapa"], did=deal_id)

    if etapa_destino == "NOVO_LEAD":
        conn.run("UPDATE accounts SET estagio_relacionamento = 'LEAD' WHERE id = :aid;", aid=deal["account_id"])
    elif etapa_destino in ("QUALIFICACAO_TECNICA", "AMOSTRA_CALIBRACAO", "BUDGET_ENVIADO", "NEGOCIACAO"):
        # Só rebaixa para PROSPECT se não houver outras vendas ganhas daquela conta
        outras_ganhas = conn.run("SELECT COUNT(*)::int FROM deals WHERE account_id = :aid AND etapa = 'FECHADO_GANHO' AND id <> :did;", aid=deal["account_id"], did=deal_id)
        if not outras_ganhas or int(outras_ganhas[0][0]) == 0:
            conn.run("UPDATE accounts SET estagio_relacionamento = 'PROSPECT' WHERE id = :aid;", aid=deal["account_id"])

    registrar_auditoria(
        conn, user["tenant_id"], deal_id,
        f"[{user['nome']}] Desfez última ação de '{deal['empresa_clinica']}': retornou de {deal['etapa']} para {etapa_destino}.",
        deal["etapa"], etapa_destino
    )

    return {"deal_id": deal_id, "etapa_anterior": deal["etapa"], "etapa_restaurada": etapa_destino}

@app.delete("/api/deals/{deal_id}")
def excluir_oportunidade_negocio(deal_id: str, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    try:
        d_rows = conn.run("""
            SELECT d.id::text, d.titulo, d.user_id::text, a.empresa_clinica
            FROM deals d
            JOIN accounts a ON a.id = d.account_id
            WHERE d.id = :did AND d.tenant_id = :tid;
        """, did=deal_id, tid=user["tenant_id"])
        if not d_rows:
            raise HTTPException(status_code=404, detail="Oportunidade não encontrada.")
        deal = rows_to_dicts(conn, d_rows)[0]

        if user["perfil"] == "vendedor" and deal["user_id"] != user["sub"]:
            raise HTTPException(status_code=403, detail="Você só pode excluir oportunidades da sua própria carteira.")

        bo_rows = conn.run("SELECT COUNT(*)::int FROM billing_orders WHERE deal_id = :did;", did=deal_id)
        if bo_rows and int(bo_rows[0][0]) > 0:
            raise HTTPException(status_code=400, detail="Esta oportunidade já possui ordem de faturamento e não pode ser excluída.")

        conn.run("DELETE FROM automation_logs WHERE deal_id = :did AND tenant_id = :tid;", did=deal_id, tid=user["tenant_id"])
        conn.run("DELETE FROM budgets WHERE deal_id = :did AND tenant_id = :tid;", did=deal_id, tid=user["tenant_id"])
        conn.run("DELETE FROM deals WHERE id = :did AND tenant_id = :tid;", did=deal_id, tid=user["tenant_id"])

        return {"status": "deleted", "deal_id": deal_id, "empresa": deal["empresa_clinica"]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/api/auditoria/logs")
def listar_logs_auditoria(vendedor_id: Optional[str] = None, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    filtro_sql = ""
    params: Dict[str, Any] = {"tid": user["tenant_id"]}
    if vendedor_id and vendedor_id.strip() and vendedor_id != "TODOS":
        try:
            uuid.UUID(vendedor_id.strip())
            filtro_sql = " AND d.user_id = :vid "
            params["vid"] = vendedor_id.strip()
        except Exception:
            pass

    rows = conn.run(f"""
        SELECT l.id::text, l.evento_gatilho, l.etapa_anterior, l.etapa_nova,
               TO_CHAR(l.executado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY HH24:MI:SS') AS data_hora,
               d.titulo AS deal_titulo, a.empresa_clinica, a.estagio_relacionamento,
               u.nome AS vendedor_responsavel
        FROM automation_logs l
        JOIN deals d ON d.id = l.deal_id
        JOIN accounts a ON a.id = d.account_id
        JOIN users u ON u.id = d.user_id
        WHERE l.tenant_id = :tid {filtro_sql}
        ORDER BY l.executado_em DESC
        LIMIT 50;
    """, **params)
    return rows_to_dicts(conn, rows)

@app.post("/api/budgets")
def criar_budget_persistido(payload: BudgetCreateRequest, user: dict = Depends(require_roles(["admin", "gestor", "vendedor"]))):
    conn = get_db()
    p_rows = conn.run("SELECT sku, nome, peso_liquido_kg::float, preco_b2c::float, preco_b2b::float FROM products WHERE tenant_id = :tid AND ativo = TRUE;", tid=user["tenant_id"])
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
        f"[{user['nome']}] Gerou Orçamento {codigo_bud} no valor de R$ {valor_final:.2f}.",
        etapa_ant, "BUDGET_ENVIADO"
    )

    return {"budget": budget_salvo, "calculo": calculo, "valor_final": valor_final}

@app.get("/api/budgets")
def listar_budgets(user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.run("""
        SELECT b.id::text, b.codigo_budget, b.itens, b.desconto_percent::float,
               b.valor_total::float, b.status,
               TO_CHAR(b.validade_ate, 'DD/MM/YYYY') AS validade_fmt,
               TO_CHAR(b.criado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS criado_fmt,
               a.empresa_clinica, a.nome_contato, a.documento_cro_cnpj, a.tipo_cliente,
               a.whatsapp, a.cidade, a.uf,
               u.nome AS vendedor_nome,
               ('#OP-' || COALESCE(d.numero_oportunidade::text, LEFT(d.id::text, 6))) AS codigo_oportunidade
        FROM budgets b
        JOIN deals d ON d.id = b.deal_id
        JOIN accounts a ON a.id = d.account_id
        JOIN users u ON u.id = d.user_id
        WHERE b.tenant_id = :tid
        ORDER BY b.criado_em DESC
        LIMIT 25;
    """, tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

# ==============================================================================
# FATURAMENTO & LOGÍSTICA
# ==============================================================================
@app.get("/api/faturamento/fila")
def listar_fila_faturamento(user: dict = Depends(require_roles(["admin", "faturista", "gestor", "vendedor", "logistica"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)

    conn.run("""
        INSERT INTO billing_orders (tenant_id, deal_id, budget_id, account_id, vendedor_id, status_faturamento, valor_faturado, data_prevista_entrega)
        SELECT d.tenant_id,
               d.id,
               (SELECT b.id FROM budgets b WHERE b.deal_id = d.id ORDER BY b.criado_em DESC LIMIT 1),
               d.account_id,
               d.user_id,
               'AGUARDANDO_CONFERENCIA',
               d.valor_estimado,
               CURRENT_DATE + INTERVAL '3 days'
        FROM deals d
        WHERE d.tenant_id = :tid
          AND d.etapa = 'FECHADO_GANHO'
          AND NOT EXISTS (SELECT 1 FROM billing_orders bo WHERE bo.deal_id = d.id);
    """, tid=user["tenant_id"])

    base_select = """
        SELECT bo.id::text, bo.account_id::text, bo.vendedor_id::text, bo.status_faturamento, bo.numero_nfe, bo.codigo_rastreio,
               bo.valor_faturado::float, bo.transportadora, bo.recebedor_nome, bo.observacao_logistica,
               COALESCE(bo.entregue_no_prazo, TRUE) AS entregue_no_prazo,
               TO_CHAR(bo.data_prevista_entrega, 'YYYY-MM-DD') AS data_prevista_iso,
               TO_CHAR(bo.data_prevista_entrega, 'DD/MM/YYYY') AS data_prevista_fmt,
               TO_CHAR(bo.data_entrega_cliente AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_entrega_fmt,
               a.empresa_clinica AS empresa, a.nome_contato AS contato, a.documento_cro_cnpj AS documento,
               a.tipo_cliente AS tipo, a.logradouro, a.numero, a.bairro, a.cidade, a.uf, a.whatsapp,
               u.nome AS vendedor, b.codigo_budget, b.itens AS itens_pedido,
               ('#OP-' || COALESCE(d.numero_oportunidade::text, LEFT(d.id::text, 6))) AS codigo_oportunidade
        FROM billing_orders bo
        JOIN accounts a ON a.id = bo.account_id
        JOIN users u ON u.id = bo.vendedor_id
        LEFT JOIN deals d ON d.id = bo.deal_id
        LEFT JOIN budgets b ON b.id = bo.budget_id
    """
    if user["perfil"] == "vendedor":
        rows = conn.run(base_select + " WHERE bo.tenant_id = :tid AND bo.vendedor_id = :uid ORDER BY bo.criado_em DESC;",
                        tid=user["tenant_id"], uid=user["sub"])
    else:
        rows = conn.run(base_select + " WHERE bo.tenant_id = :tid ORDER BY bo.criado_em DESC;",
                        tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

@app.patch("/api/faturamento/{order_id}")
def atualizar_faturamento(order_id: str, payload: FaturamentoUpdateRequest, user: dict = Depends(require_roles(["admin", "faturista", "gestor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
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

@app.patch("/api/logistica/{order_id}")
def atualizar_etapa_logistica(order_id: str, payload: LogisticaUpdateRequest, user: dict = Depends(require_roles(["admin", "logistica", "gestor"]))):
    conn = get_db()
    ensure_schema_evolutions(conn)
    acao = payload.acao.upper().strip()

    if acao == "SEPARAR_EMBALAR":
        rows = conn.run("""
            UPDATE billing_orders
            SET status_faturamento = 'EM_SEPARACAO_EMBALAGEM',
                data_separacao_em = NOW(),
                data_prevista_entrega = COALESCE(NULLIF(:prev, '')::date, data_prevista_entrega, CURRENT_DATE + INTERVAL '3 days'),
                observacao_logistica = COALESCE(:obs, observacao_logistica)
            WHERE id = :oid AND tenant_id = :tid
            RETURNING id::text, deal_id::text, account_id::text, status_faturamento;
        """, prev=payload.data_prevista_entrega or "", obs=payload.observacao_logistica, oid=order_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Ordem não encontrada")
        upd = rows_to_dicts(conn, rows)[0]
        registrar_auditoria(conn, user["tenant_id"], upd["deal_id"], f"[{user['nome']} • Logística] Realizou separação e embalagem.", "FECHADO_GANHO", "FECHADO_GANHO")
        return {"status": "EM_SEPARACAO_EMBALAGEM", "order": upd}

    elif acao == "DESPACHAR_TRANSPORTADORA":
        rows = conn.run("""
            UPDATE billing_orders
            SET status_faturamento = 'DESPACHADO_TRANSPORTADORA',
                transportadora = COALESCE(NULLIF(:transp, ''), transportadora, 'Jadlog / Correios Sedex'),
                codigo_rastreio = COALESCE(NULLIF(:rast, ''), codigo_rastreio),
                data_prevista_entrega = COALESCE(NULLIF(:prev, '')::date, data_prevista_entrega, CURRENT_DATE + INTERVAL '2 days'),
                data_despacho_em = NOW(),
                observacao_logistica = COALESCE(:obs, observacao_logistica)
            WHERE id = :oid AND tenant_id = :tid
            RETURNING id::text, deal_id::text, account_id::text, status_faturamento, transportadora, codigo_rastreio;
        """, transp=payload.transportadora or "", rast=payload.codigo_rastreio or "", prev=payload.data_prevista_entrega or "", obs=payload.observacao_logistica, oid=order_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Ordem não encontrada")
        upd = rows_to_dicts(conn, rows)[0]
        registrar_auditoria(conn, user["tenant_id"], upd["deal_id"], f"[{user['nome']} • Logística] Despachou via {upd['transportadora']}.", "FECHADO_GANHO", "FECHADO_GANHO")
        return {"status": "DESPACHADO_TRANSPORTADORA", "order": upd}

    elif acao == "CONFIRMAR_ENTREGA":
        data_ent_param = payload.data_entrega_real.strip() if payload.data_entrega_real else ""
        rows = conn.run("""
            UPDATE billing_orders
            SET status_faturamento = 'ENTREGUE_CLIENTE',
                data_entrega_cliente = CASE WHEN :dt_ent <> '' THEN (:dt_ent || ' 14:00:00')::timestamp AT TIME ZONE 'America/Sao_Paulo' ELSE NOW() END,
                recebedor_nome = COALESCE(NULLIF(:rec, ''), 'Recebido na Clínica/Lab'),
                entregue_no_prazo = :no_prazo,
                observacao_logistica = COALESCE(:obs, observacao_logistica)
            WHERE id = :oid AND tenant_id = :tid
            RETURNING id::text, deal_id::text, account_id::text, status_faturamento,
                      TO_CHAR(data_entrega_cliente AT TIME ZONE 'America/Sao_Paulo', 'DD/MM/YYYY') AS data_entrega_fmt,
                      recebedor_nome, entregue_no_prazo;
        """, dt_ent=data_ent_param, rec=payload.recebedor_nome or "", no_prazo=payload.entregue_no_prazo, obs=payload.observacao_logistica, oid=order_id, tid=user["tenant_id"])
        if not rows:
            raise HTTPException(status_code=404, detail="Ordem não encontrada")
        upd = rows_to_dicts(conn, rows)[0]
        registrar_auditoria(conn, user["tenant_id"], upd["deal_id"], f"[{user['nome']} • Logística] Confirmou entrega em {upd['data_entrega_fmt']}.", "FECHADO_GANHO", "FECHADO_GANHO")
        return {"status": "ENTREGUE_CLIENTE", "order": upd}

    else:
        raise HTTPException(status_code=400, detail="Ação logística inválida.")

# ==============================================================================
# WHATSAPP & CADASTRO DE TEMPLATES PERSONALIZADOS
# ==============================================================================
@app.get("/api/whatsapp-templates")
def listar_templates_whatsapp(user: dict = Depends(get_current_user)):
    conn = get_db()
    ensure_schema_evolutions(conn)
    rows = conn.run("SELECT id::text, titulo, conteudo FROM whatsapp_templates WHERE tenant_id = :tid ORDER BY criado_em ASC;", tid=user["tenant_id"])
    return rows_to_dicts(conn, rows)

@app.post("/api/whatsapp-templates")
def criar_template_whatsapp(payload: WhatsAppTemplateCreateRequest, user: dict = Depends(get_current_user)):
    if not payload.titulo.strip() or not payload.conteudo.strip():
        raise HTTPException(status_code=400, detail="Informe título e texto da mensagem.")
    conn = get_db()
    ensure_schema_evolutions(conn)
    rows = conn.run("""
        INSERT INTO whatsapp_templates (tenant_id, titulo, conteudo)
        VALUES (:tid, :tit, :msg)
        RETURNING id::text, titulo, conteudo;
    """, tid=user["tenant_id"], tit=payload.titulo.strip(), msg=payload.conteudo.strip())
    return rows_to_dicts(conn, rows)[0]

@app.get("/api/whatsapp/{account_id}")
def listar_mensagens_whatsapp(account_id: str, user: dict = Depends(get_current_user)):
    conn = get_db()
    rows = conn.run("""
        SELECT id::text, direcao, conteudo, template_utilizado,
               TO_CHAR(enviado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM HH24:MI') AS hora
        FROM whatsapp_messages
        WHERE tenant_id = :tid AND account_id = :aid
        ORDER BY enviado_em ASC;
    """, tid=user["tenant_id"], aid=account_id)
    return rows_to_dicts(conn, rows)

@app.post("/api/whatsapp/enviar")
def enviar_mensagem_whatsapp(payload: WhatsAppSendRequest, user: dict = Depends(get_current_user)):
    if not payload.conteudo.strip():
        raise HTTPException(status_code=400, detail="Mensagem vazia.")
    conn = get_db()
    rows = conn.run("""
        INSERT INTO whatsapp_messages (tenant_id, account_id, direcao, conteudo, template_utilizado)
        VALUES (:tid, :aid, 'OUTBOUND', :msg, :tpl)
        RETURNING id::text, direcao, conteudo, template_utilizado,
                  TO_CHAR(enviado_em AT TIME ZONE 'America/Sao_Paulo', 'DD/MM HH24:MI') AS hora;
    """, tid=user["tenant_id"], aid=payload.account_id, msg=payload.conteudo.strip(), tpl=payload.template_utilizado)
    return rows_to_dicts(conn, rows)[0]