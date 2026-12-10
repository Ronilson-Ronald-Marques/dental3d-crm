from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from api.services.budget_engine import calcular_budget_inteligente, calcular_indice_posicionamento

app = FastAPI(title="Dental3D CRM API - Multi-Tenant", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

MOCK_CATALOGO = {
    "Q3D-MOD-1KG": {
        "sku": "Q3D-MOD-1KG", "nome": "Resina Lavável Modelos Odontológicos 1kg",
        "preco_b2c": 189.00, "preco_b2b": 149.00, "peso_liquido_kg": 1.0,
        "upsell_sku": "Q3D-MOD-5KG", "cross_sell_skus": ["Q3D-GUIA-500G", "Q3D-FEP-PRO"]
    },
    "Q3D-MOD-5KG": {
        "sku": "Q3D-MOD-5KG", "nome": "Bombona Resina Lavável Modelos 5kg",
        "preco_b2c": 820.00, "preco_b2b": 640.00, "peso_liquido_kg": 5.0,
        "upsell_sku": None, "cross_sell_skus": ["Q3D-GUIA-500G"]
    },
    "Q3D-GUIA-500G": {
        "sku": "Q3D-GUIA-500G", "nome": "Resina Biocompatível Guia Cirúrgico 500g",
        "preco_b2c": 245.00, "preco_b2b": 195.00, "peso_liquido_kg": 0.5,
        "upsell_sku": None, "cross_sell_skus": ["Q3D-PROV-A2"]
    },
    "Q3D-PROV-A2": {
        "sku": "Q3D-PROV-A2", "nome": "Resina Provisórios Dentários Cor A2 500g",
        "preco_b2c": 260.00, "preco_b2b": 210.00, "peso_liquido_kg": 0.5,
        "upsell_sku": None, "cross_sell_skus": []
    },
    "Q3D-FEP-PRO": {
        "sku": "Q3D-FEP-PRO", "nome": "Película FEP Alta Transmitância (Kit 3 un)",
        "preco_b2c": 110.00, "preco_b2b": 85.00, "peso_liquido_kg": 0.2,
        "upsell_sku": None, "cross_sell_skus": []
    }
}

class ItemBudgetInput(BaseModel):
    sku: str
    quantidade: int

class BudgetRequest(BaseModel):
    tipo_cliente: str
    itens: List[ItemBudgetInput]

@app.get("/api/health")
def health_check(x_tenant_id: Optional[str] = Header(default="quantum-3d")):
    return {"status": "online", "tenant": x_tenant_id, "engine": "FastAPI Vercel Serverless"}

@app.post("/api/budgets/simular")
def simular_budget(payload: BudgetRequest):
    if payload.tipo_cliente not in ("B2B", "B2C"):
        raise HTTPException(status_code=400, detail="tipo_cliente deve ser B2B ou B2C")
    return calcular_budget_inteligente(payload.tipo_cliente, [i.model_dump() for i in payload.itens], MOCK_CATALOGO)

@app.get("/api/market-positioning")
def obter_posicionamento():
    return calcular_indice_posicionamento([{"preco_medio_kg": 168.0}], [{"preco_concorrente_kg": 152.0}])
