"""Pagamento simulado, assinatura Shelter Supporter e painel F7 (PLANO_CONSTRUCAO.md, 2.7).

Tudo é simulado: payment.simulated = 1 é imposto pelo banco. Valores em sen (inteiro).
"""
from config import ABRIGOS, LIMITES, PATROCINIO_VALORES_SEN, iso
from regras import ErroApi, invalido, novo_id, validar_nome_patrocinador, validar_texto_publico


MURAL_MAX = 60


def mes_de(agora) -> str:
    return agora.strftime("%Y-%m")


def assinar(c, ctx, dono: str, corpo: dict, agora) -> dict:
    """Tenta a assinatura. Devolve {'status': 'approved'|'declined', ...}; quem chama trata a recusa
    depois do COMMIT, para que a recusa fique gravada."""
    abrigo = corpo.get("shelter_id")
    if not isinstance(abrigo, str):
        raise invalido("shelter_id")
    simular = corpo.get("simulate")
    if simular not in ("approve", "decline"):
        raise invalido("simulate")
    nome = validar_texto_publico(corpo.get("wall_name"), "wall_name", LIMITES["mural_chars"])
    dedicatoria = validar_texto_publico(corpo.get("tribute"), "tribute", LIMITES["dedicatoria_chars"])

    if c.execute("SELECT 1 FROM shelter WHERE shelter_id=?", (abrigo,)).fetchone() is None:
        raise invalido("shelter_id")
    if c.execute("SELECT 1 FROM subscription WHERE owner_id=? AND status='active'", (dono,)).fetchone():
        raise ErroApi(409, "ALREADY_ACTIVE", {})
    dia = iso(agora)[:10]
    recusas = c.execute(
        "SELECT COUNT(*) FROM payment WHERE owner_id=? AND status='declined' AND created_at LIKE ?",
        (dono, dia + "%")).fetchone()[0]
    if recusas >= LIMITES["recusas_dia"]:
        # As recusas contam por dia UTC: esperar até a próxima meia-noite UTC.
        espera = max(1, 86400 - (agora.hour * 3600 + agora.minute * 60 + agora.second))
        raise ErroApi(429, "DECLINE_LIMIT", {"retry_after_s": espera})

    aprovado = simular == "approve"
    # Quem cancela e assina de novo no mesmo mês não paga duas vezes.
    pago = c.execute("SELECT * FROM payment WHERE owner_id=? AND kind='subscription' AND status='approved'"
                     " AND month=?", (dono, mes_de(agora))).fetchone() if aprovado else None
    status = "approved" if aprovado else "declined"
    valor = LIMITES["assinatura_sen"]
    taxa = LIMITES["taxa_sen"] if aprovado else 0
    agora_iso = iso(agora)
    pid = pago["payment_id"] if pago else novo_id("pay")
    if pago:
        # O pagamento do mês passa a creditar o abrigo escolhido agora, não o da assinatura cancelada.
        c.execute("UPDATE payment SET shelter_id=? WHERE payment_id=?", (abrigo, pid))
    else:
        c.execute(
            "INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name, amount_sen, fee_sen,"
            " status, month, created_at, seeded) VALUES (?,1,'subscription',?,?,NULL,?,?,?,?,?,0)",
            (pid, dono, abrigo, valor, taxa, status, mes_de(agora), agora_iso))
    pagamento = {"payment_id": pid, "status": status, "amount_sen": valor, "fee_sen": taxa,
                 "simulated": True, "month": mes_de(agora)}
    if not aprovado:
        return {"status": "declined", "payment": pagamento}

    existe = c.execute("SELECT subscription_id FROM subscription WHERE owner_id=?", (dono,)).fetchone()
    if existe:
        c.execute("UPDATE subscription SET shelter_id=?, status='active', wall_name=?, tribute=?, started_at=?,"
                  " cancelled_at=NULL WHERE owner_id=?", (abrigo, nome, dedicatoria, agora_iso, dono))
        sid = existe["subscription_id"]
    else:
        sid = novo_id("sub")
        c.execute("INSERT INTO subscription (subscription_id, owner_id, shelter_id, status, wall_name, tribute,"
                  " started_at, cancelled_at) VALUES (?,?,?,'active',?,?,?,NULL)",
                  (sid, dono, abrigo, nome, dedicatoria, agora_iso))
    assinatura = {"subscription_id": sid, "shelter_id": abrigo, "status": "active",
                  "wall_name": nome, "tribute": dedicatoria, "started_at": agora_iso, "cancelled_at": None}
    return {"status": "approved", "payment": pagamento, "subscription": assinatura}


def taxa_patrocinio() -> int:
    """Patrocínio não paga taxa de pagamento (CUSTOS.md; parametros.json, patrocinio). Mesma regra do semeado."""
    return 0


def validar_patrocinio(corpo: dict):
    """Devolve (nome, valor_sen, simulado) ou levanta ErroApi. Não grava nada."""
    nome = validar_nome_patrocinador(corpo.get("sponsor_name"))
    valor = corpo.get("amount_sen")
    if isinstance(valor, bool) or not isinstance(valor, int) or valor not in PATROCINIO_VALORES_SEN:
        raise invalido("amount_sen")
    simular = corpo.get("simulate")
    if simular not in ("approved", "declined"):
        raise invalido("simulate")
    return nome, valor, simular


def registrar_patrocinio(c, nome: str, valor: int, simular: str, agora) -> dict:
    """Grava o patrocínio simulado (sem conta; owner_id e shelter_id ficam vazios). O nome fica no banco
    mas nunca sai em painel nem em listas públicas: calcular_painel só lê o patrocínio pelo valor."""
    aprovado = simular == "approved"
    status = "approved" if aprovado else "declined"
    taxa = taxa_patrocinio() if aprovado else 0
    agora_iso = iso(agora)
    pid = novo_id("pay")
    c.execute(
        "INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name, amount_sen, fee_sen,"
        " status, month, created_at, seeded) VALUES (?,1,'sponsor',NULL,NULL,?,?,?,?,?,?,0)",
        (pid, nome, valor, taxa, status, mes_de(agora), agora_iso))
    pagamento = {"payment_id": pid, "status": status, "amount_sen": valor, "fee_sen": taxa,
                 "sponsor_name": nome, "simulated": True, "month": mes_de(agora)}
    return {"status": status, "payment": pagamento}


def meus_pagamentos(c, dono: str, limite: int) -> list:
    """Pagamentos do próprio dono, mais recentes primeiro. Recusados não têm líquido (0)."""
    linhas = c.execute(
        "SELECT p.created_at, s.name AS shelter_name, p.amount_sen, p.fee_sen, p.status"
        " FROM payment p LEFT JOIN shelter s ON s.shelter_id = p.shelter_id"
        " WHERE p.owner_id=? ORDER BY p.created_at DESC, p.rowid DESC LIMIT ?", (dono, limite)).fetchall()
    out = []
    for l in linhas:
        aprovado = l["status"] == "approved"
        out.append({"paid_at": l["created_at"], "shelter_name": l["shelter_name"],
                    "amount_sen": l["amount_sen"], "fee_sen": l["fee_sen"],
                    "net_sen": (l["amount_sen"] - l["fee_sen"]) if aprovado else 0, "status": l["status"]})
    return out


def cancelar(c, dono: str, agora) -> bool:
    cur = c.execute("UPDATE subscription SET status='cancelled', cancelled_at=? WHERE owner_id=? AND status='active'",
                    (iso(agora), dono))
    return cur.rowcount == 1


def calcular_painel(mes, pagos, abrigos, hospedagem_sen, semeado=False, quantidade_assinantes=None):
    """Função pura do painel. pagos: aprovados, dicts com kind, amount_sen, fee_sen, shelter_id, wall_name, tribute."""
    assin = [p for p in pagos if p["kind"] == "subscription"]
    spons = [p for p in pagos if p["kind"] == "sponsor"]
    subs_sen = sum(p["amount_sen"] for p in assin)
    spons_sen = sum(p["amount_sen"] for p in spons)
    taxas = sum(p["fee_sen"] for p in assin)
    bruto = subs_sen + spons_sen
    operador = max(0, hospedagem_sen - spons_sen)
    sobra = max(0, spons_sen - hospedagem_sen)
    ids = [a["shelter_id"] for a in abrigos]
    liquido = {i: 0 for i in ids}
    apoio = {i: [] for i in ids}
    tributos = {i: [] for i in ids}
    for p in assin:
        sid = p["shelter_id"]
        if sid not in liquido:
            continue
        liquido[sid] += p["amount_sen"] - p["fee_sen"]
        if p.get("wall_name"):
            apoio[sid].append(p["wall_name"])
        if p.get("tribute"):
            tributos[sid].append(p["tribute"])
    total_liq = sum(liquido.values())
    partes = {}
    if ids:
        if total_liq > 0:
            partes = {i: sobra * liquido[i] // total_liq for i in ids}
        else:
            partes = {i: sobra // len(ids) for i in ids}
        partes[ids[0]] += sobra - sum(partes.values())
    lista = []
    for a in abrigos:
        i = a["shelter_id"]
        lista.append({"shelter_id": i, "name": a["name"], "is_demo": bool(a["is_demo"]),
                      "amount_sen": liquido[i] + partes.get(i, 0),
                      "supporters": apoio[i], "tributes": tributos[i]})
    return {
        "month": mes,
        "simulated": True,
        "includes_seeded": bool(semeado),
        "gross_sen": bruto,
        "subscriptions_sen": subs_sen,
        "sponsor_sen": spons_sen,
        "fees_sen": taxas,
        "hosting_sen": hospedagem_sen,
        "operator_covers_sen": operador,
        "to_shelters_sen": (subs_sen - taxas) + sobra,
        "subscribers": len(assin) if quantidade_assinantes is None else quantidade_assinantes,
        "shelters": lista,
    }


def painel(c, mes: str, hospedagem_sen: int) -> dict:
    linhas = c.execute(
        "SELECT p.kind, p.amount_sen, p.fee_sen, p.shelter_id, p.seeded, s.wall_name, s.tribute"
        " FROM payment p LEFT JOIN subscription s ON s.owner_id = p.owner_id"
        " WHERE p.month=? AND p.status='approved'", (mes,)).fetchall()
    pagos = [dict(l) for l in linhas]
    semeado = any(l["seeded"] for l in linhas)
    abrigos = [dict(l) for l in c.execute(
        "SELECT shelter_id, name, is_demo FROM shelter ORDER BY shelter_id").fetchall()]
    out = calcular_painel(mes, pagos, abrigos, hospedagem_sen, semeado)
    for a in out["shelters"]:      # a página não cresce sem fim
        a["supporters"], a["tributes"] = a["supporters"][-MURAL_MAX:], a["tributes"][-MURAL_MAX:]
    return out
