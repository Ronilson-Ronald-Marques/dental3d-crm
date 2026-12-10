from typing import List, Dict, Any

def calcular_budget_inteligente(
    tipo_cliente: str,
    itens_solicitados: List[Dict[str, Any]],
    catalogo: Dict[str, Dict[str, Any]]
) -> Dict[str, Any]:
    itens_calculados = []
    recomendacoes_upsell = []
    recomendacoes_cross_sell = []
    skus_no_carrinho = {item["sku"] for item in itens_solicitados}
    subtotal_geral = 0.0
    peso_total_kg = 0.0

    for item in itens_solicitados:
        prod = catalogo.get(item["sku"])
        if not prod:
            continue

        qtd = item["quantidade"]
        preco_base = float(prod["preco_b2b"] if tipo_cliente == "B2B" else prod["preco_b2c"])
        peso_item = float(prod["peso_liquido_kg"]) * qtd
        peso_total_kg += peso_item

        desconto_vol = 0.0
        if tipo_cliente == "B2B" and peso_item >= 10.0:
            desconto_vol = 0.08
        elif tipo_cliente == "B2C" and peso_item >= 3.0:
            desconto_vol = 0.05

        preco_final_unit = round(preco_base * (1 - desconto_vol), 2)
        subtotal = round(preco_final_unit * qtd, 2)
        subtotal_geral += subtotal

        itens_calculados.append({
            "sku": prod["sku"],
            "nome": prod["nome"],
            "quantidade": qtd,
            "preco_unitario": preco_final_unit,
            "desconto_volume_pct": round(desconto_vol * 100, 1),
            "subtotal": subtotal
        })

        if prod["upsell_sku"] and qtd >= 3 and prod["upsell_sku"] not in skus_no_carrinho:
            up_prod = catalogo.get(prod["upsell_sku"])
            if up_prod:
                recomendacoes_upsell.append({
                    "tipo": "UPSELL_VOLUME",
                    "sku_sugerido": up_prod["sku"],
                    "nome": up_prod["nome"],
                    "argumento": f"Economize até 14% por kg migrando de {qtd}x frascos avulsos para {up_prod['nome']}."
                })

        for cs_sku in prod.get("cross_sell_skus", []):
            if cs_sku not in skus_no_carrinho and cs_sku in catalogo:
                cs_prod = catalogo[cs_sku]
                recomendacoes_cross_sell.append({
                    "tipo": "CROSS_SELL_TECNICO",
                    "sku_sugerido": cs_prod["sku"],
                    "nome": cs_prod["nome"],
                    "preco_aplicavel": float(cs_prod["preco_b2b"] if tipo_cliente == "B2B" else cs_prod["preco_b2c"]),
                    "argumento": f"Complemento ideal para {prod['nome']}."
                })

    return {
        "tipo_cliente": tipo_cliente,
        "peso_total_kg": round(peso_total_kg, 2),
        "itens": itens_calculados,
        "subtotal": round(subtotal_geral, 2),
        "frete_gratis_elegivel": subtotal_geral >= (1200.0 if tipo_cliente == "B2B" else 450.0),
        "oportunidades_upsell": recomendacoes_upsell,
        "oportunidades_cross_sell": recomendacoes_cross_sell
    }

def calcular_indice_posicionamento(deals_fechados: List[Dict], deals_perdidos: List[Dict]) -> Dict[str, Any]:
    total_decididos = len(deals_fechados) + len(deals_perdidos)
    win_rate = (len(deals_fechados) / total_decididos * 100) if total_decididos > 0 else 50.0
    precos_empresa = [d["preco_medio_kg"] for d in deals_fechados if d.get("preco_medio_kg")]
    precos_conc = [d["preco_concorrente_kg"] for d in deals_perdidos if d.get("preco_concorrente_kg")]

    media_empresa = sum(precos_empresa) / len(precos_empresa) if precos_empresa else 185.0
    media_conc = sum(precos_conc) / len(precos_conc) if precos_conc else 178.0
    spread_pct = ((media_empresa - media_conc) / media_conc * 100) if media_conc > 0 else 0.0
    score = min(100, max(0, round((win_rate * 0.6) + (50 - abs(spread_pct)) * 0.8, 1)))

    quadrante = "Líder de Valor (Premium Sustentável)" if score >= 75 else ("Competitivo em Expansão" if score >= 55 else "Alerta de Pressão por Preço")
    return {
        "indice_geral": score,
        "quadrante_mercado": quadrante,
        "win_rate_pct": round(win_rate, 1),
        "preco_medio_kg_empresa": round(media_empresa, 2),
        "preco_medio_kg_concorrencia": round(media_conc, 2),
        "diferencial_preco_pct": round(spread_pct, 1)
    }
