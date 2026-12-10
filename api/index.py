import os
from datetime import datetime, timedelta, timezone
from typing import List, Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from pydantic import BaseModel
from api.services.budget_engine import calcular_budget_inteligente, calcular_indice_posicionamento

app = FastAPI(title="Dental3D CRM API - Multi-Tenant RBAC", version="1.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SECRET_KEY = os.getenv("JWT_SECRET", "quantum3d-dental-crm-secret-2026")
DATABASE_URL = os.getenv("DATABASE_URL")
ALGORITHM = "HS256"
security = HTTPBearer()

def get_db_conn():
    if not DATABASE_URL:
        return None
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)

# Fallback em memória caso DATABASE_URL não esteja configurada no ambiente
FALLBACK_USERS = {
    "gestor@quantum3d.com.br": {
        "id": "u-gestor-01", "tenant_id": "11111111-1111-1111-1111-111111111111",
        "nome": "Carlos Eduardo (Gestor)", "email": "gestor@quantum3d.com.br",
        "senha_hash": "123", "perfil": "gestor"
    },
    "vendedor@quantum3d.com.br": {
        "id": "u-vend-01", "tenant_id": "11111111-1111-1111-1111-111111111111",
        "nome": "Fernanda Alves (Consultora)", "email": "vendedor@quantum3d.com.br",
        "senha_hash": "123", "perfil": "vendedor"
    },
    "faturista@quantum3d.com.br": {
        "id": "u-fat-01", "tenant_id": "11111111-1111-1111-1111-111111111111",
        "nome": "Roberto Lima (Faturamento)", "email": "faturista@quantum3d.com.br",
        "senha_hash": "123", "perfil": "faturista"
    }
}

MOCK_BILLING_QUEUE = [
    {
        "id": "FAT-2026-089",
        "empresa": "Lab. Prótese Digital BH",
        "documento": "38.912.440/0001-12",
        "tipo": "B2B",
        "vendedor": "Fernanda Alves",
        "itens_resumo": "3x Bombona Resina Modelos 5kg + 2x Guia Cirúrgico 500g",
        "valor_faturado": 2310.00,
        "status_faturamento": "AGUARDANDO_CONFERENCIA",
        "numero_nfe": None,
        "codigo_rastreio": None
    },
    {
        "id": "FAT-2026-088",
        "empresa": "Consultório Dra. Camila Mendes",
        "documento": "CRO-MG 48.920",
        "tipo": "B2C",
        "vendedor": "Fernanda Alves",
        "itens_resumo": "3x Resina Lavável Modelos 1kg",
        "valor_faturado": 567.00,
        "status_faturamento": "NFE_EMITIDA",
        "numero_nfe": "000.014.892",
        "codigo_rastreio": "BR984512304MG"
    }
]

class LoginRequest(BaseModel):
    email: str
    senha: str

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
            raise HTTPException(
                status_code=403,
                detail=f"Acesso negado para o perfil '{user.get('perfil')}'."
            )
        return user
    return role_checker

@app.get("/api/health")
def health_check():
    db_status = "disconnected"
    try:
        conn = get_db_conn()
        if conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) AS total FROM users;")
            total_users = cur.fetchone()["total"]
            cur.close()
            conn.close()
            db_status = f"connected (users={total_users})"
    except Exception as e:
        db_status = f"error: {str(e)}"
    return {"status": "online", "database": db_status, "perfis": ["gestor", "vendedor", "faturista"]}

@app.post("/api/auth/login")
def login(payload: LoginRequest):
    email_clean = payload.email.lower().strip()
    user_record = None

    try:
        conn = get_db_conn()
        if conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id::text, tenant_id::text, nome, email, senha_hash, perfil FROM users WHERE LOWER(email) = %s AND ativo = TRUE LIMIT 1;",
                (email_clean,)
            )
            user_record = cur.fetchone()
            cur.close()
            conn.close()
    except Exception:
        user_record = None

    if not user_record:
        user_record = FALLBACK_USERS.get(email_clean)

    if not user_record or user_record["senha_hash"] != payload.senha:
        raise HTTPException(status_code=401, detail="E-mail ou senha inválidos")

    exp = datetime.now(timezone.utc) + timedelta(hours=12)
    token = jwt.encode(
        {
            "sub": str(user_record["id"]),
            "tenant_id": str(user_record["tenant_id"]),
            "nome": user_record["nome"],
            "email": user_record["email"],
            "perfil": user_record["perfil"],
            "exp": exp
        },
        SECRET_KEY,
        algorithm=ALGORITHM
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user_record["id"]),
            "nome": user_record["nome"],
            "email": user_record["email"],
            "perfil": user_record["perfil"],
            "tenant_id": str(user_record["tenant_id"])
        }
    }

@app.get("/api/faturamento/fila")
def listar_fila_faturamento(user: dict = Depends(require_roles(["faturista", "gestor", "vendedor"]))):
    if user["perfil"] == "vendedor":
        primeiro_nome = user["nome"].split()[0]
        return [p for p in MOCK_BILLING_QUEUE if primeiro_nome in p["vendedor"]]
    return MOCK_BILLING_QUEUE

@app.patch("/api/faturamento/{order_id}")
def atualizar_faturamento(
    order_id: str,
    payload: FaturamentoUpdateRequest,
    user: dict = Depends(require_roles(["faturista", "gestor"]))
):
    for item in MOCK_BILLING_QUEUE:
        if item["id"] == order_id:
            item["status_faturamento"] = payload.status_faturamento
            if payload.numero_nfe:
                item["numero_nfe"] = payload.numero_nfe
            if payload.codigo_rastreio:
                item["codigo_rastreio"] = payload.codigo_rastreio
            if payload.observacao_faturista:
                item["observacao_faturista"] = payload.observacao_faturista
            return {"message": "Ordem de faturamento atualizada", "order": item}
    raise HTTPException(status_code=404, detail="Ordem não encontrada")