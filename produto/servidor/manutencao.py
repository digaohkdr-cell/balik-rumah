"""Limpeza por prazo (PLANO_CONSTRUCAO.md, 2.1 e REGRAS.md, seção 2). Prazos são suposições, a calibrar.

Roda na partida, de hora em hora e, com bucket, junto de pedidos. Pode ser chamada com um relógio falso (BR_NOW nos testes).
"""
from datetime import timedelta

from config import LIMITES, iso


def renovar_demo(c, agora) -> int:
    """As assinaturas e o patrocínio de demonstração são mensais: sem isto, o painel ficaria zerado na virada do
    mês. Copia os pagamentos semeados mais recentes para o mês atual, ainda marcados como semeados."""
    mes = agora.strftime("%Y-%m")
    ult = c.execute("SELECT MAX(month) FROM payment WHERE seeded=1").fetchone()[0]
    if ult is None or ult >= mes:
        return 0
    return c.execute(
        "INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name, amount_sen, fee_sen,"
        " status, month, created_at, seeded) SELECT payment_id || '_' || ?, 1, kind, owner_id, shelter_id,"
        " sponsor_name, amount_sen, fee_sen, status, ?, ?, 1 FROM payment WHERE seeded=1 AND month=?",
        (mes, mes, iso(agora), ult)).rowcount


def limpar(banco, midia, agora) -> dict:
    cont = {"uploads": 0, "fotos_achado": 0, "matches": 0, "conversas": 0, "sessoes": 0,
            "eventos": 0, "taxas_limite": 0, "contas": 0}
    arquivos = []
    with banco.tx() as c:
        corte_up = iso(agora - timedelta(hours=LIMITES["retencao_upload_horas"]))
        linhas = c.execute("SELECT file_path, thumb_path FROM upload WHERE created_at < ?", (corte_up,)).fetchall()
        for l in linhas:
            arquivos += [l["file_path"], l["thumb_path"]]
        c.execute("DELETE FROM upload WHERE created_at < ?", (corte_up,))
        cont["uploads"] = len(linhas)

        # Conversa sem mensagem nova dentro do prazo é encerrada, para não guardar foto e texto para sempre.
        corte_msg = iso(agora - timedelta(days=LIMITES["retencao_mensagens_dias"]))
        c.execute("UPDATE thread SET state='closed', closed_at=? WHERE state!='closed' AND created_at < ?"
                  " AND NOT EXISTS (SELECT 1 FROM message m WHERE m.thread_id=thread.thread_id AND m.sent_at >= ?)",
                  (iso(agora), corte_msg, corte_msg))
        corte_foto = iso(agora - timedelta(days=LIMITES["retencao_foto_achado_dias"]))
        linhas = c.execute(
            "SELECT sighting_id, file_path, thumb_path FROM sighting WHERE photo_deleted_at IS NULL"
            " AND created_at < ? AND sighting_id NOT IN (SELECT sighting_id FROM thread WHERE state!='closed')", (corte_foto,)).fetchall()
        for l in linhas:
            arquivos += [l["file_path"], l["thumb_path"]]
            c.execute("UPDATE sighting SET photo_deleted_at=?, file_path=NULL, thumb_path=NULL WHERE sighting_id=?",
                      (iso(agora), l["sighting_id"]))
        cont["fotos_achado"] = len(linhas)

        cur = c.execute("DELETE FROM \"match\" WHERE created_at < ?",
                        (iso(agora - timedelta(days=LIMITES["retencao_match_dias"])),))
        cont["matches"] = cur.rowcount
        cur = c.execute("DELETE FROM thread WHERE state='closed' AND closed_at < ?",
                        (iso(agora - timedelta(days=LIMITES["retencao_mensagens_dias"])),))
        cont["conversas"] = cur.rowcount
        cur = c.execute("DELETE FROM rate_event WHERE at < ?",
                        (iso(agora - timedelta(days=LIMITES["retencao_rate_dias"])),))
        cont["taxas_limite"] = cur.rowcount
        cur = c.execute("DELETE FROM session WHERE expires_at < ?", (iso(agora),))
        cont["sessoes"] = cur.rowcount
        # Conta sem sessão é inalcançável até para o dono: sai com pets, fotos e conversas.
        orfaos = "SELECT owner_id FROM owner WHERE is_demo=0 AND owner_id NOT IN (SELECT owner_id FROM session)"
        for tabela, elo in (("pet_photo ph JOIN pet pe ON pe.pet_id=ph.pet_id", "pe.owner_id"), ("upload ph", "ph.owner_id")):
            for l in c.execute(f"SELECT ph.file_path, ph.thumb_path FROM {tabela} WHERE {elo} IN ({orfaos})").fetchall():
                arquivos += [l["file_path"], l["thumb_path"]]
        cont["contas"] = c.execute(f"DELETE FROM owner WHERE owner_id IN ({orfaos})").rowcount
        cur = c.execute("DELETE FROM event WHERE at < ?",
                        (iso(agora - timedelta(days=LIMITES["retencao_evento_dias"])),))
        cont["eventos"] = cur.rowcount
        c.execute("DELETE FROM browser_sighting WHERE expires_at < ?", (iso(agora),))
        renovar_demo(c, agora)
    midia.apagar([n for n in arquivos if n], banco.marca())
    return cont
