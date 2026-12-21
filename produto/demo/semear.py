"""Semeadura da demonstração: só por linha de comando (nunca por HTTP).

Uso: python produto/demo/semear.py [--reset]     (usa BR_DB e BR_MEDIA, como o servidor)

Lê sintetico/PETS.csv, sintetico/vetores.npz (saída do processar.py congelado) e as fotos de cadastro.
Grava 36 pets de 12 contas demo (3 por bairro), 12 contas que recebem alerta, 15 assinaturas semeadas
e o patrocinador de demonstração, com o cenário base de custos/parametros.json (RM230 de bruto).
"""
import argparse
import csv
import os
import sys

import numpy as np

DEMO_DIR = os.path.dirname(os.path.abspath(__file__))
SERVIDOR_DIR = os.path.normpath(os.path.join(DEMO_DIR, "..", "servidor"))
MODELO_DIR = os.path.normpath(os.path.join(DEMO_DIR, "..", "modelo"))
sys.path.insert(0, SERVIDOR_DIR)
sys.path.insert(0, MODELO_DIR)
import config as C  # noqa: E402
import db as D  # noqa: E402
import embed  # noqa: E402
import regras as R  # noqa: E402

SINTETICO = os.path.join(DEMO_DIR, "sintetico")
SPONSOR_SEN = 8000          # RM80, cenário base de custos/parametros.json
N_ASSINANTES = 15
N_CONTAS_ALERTA = 12


def _apagar_demo(banco, media_dir):
    from armazem import MidiaLocal
    arquivos = []
    for r in banco.ler("SELECT ph.file_path, ph.thumb_path FROM pet_photo ph JOIN pet pe ON pe.pet_id=ph.pet_id"
                       " WHERE pe.is_demo=1"):
        arquivos += [r["file_path"], r["thumb_path"]]
    with banco.tx() as c:
        c.execute("DELETE FROM payment WHERE seeded=1")
        c.execute("DELETE FROM owner WHERE is_demo=1")
        c.execute("DELETE FROM shelter WHERE is_demo=1")
    MidiaLocal(media_dir).apagar(arquivos)


def semear(cfg, reset=False, sintetico=SINTETICO):
    banco = D.Banco(cfg.db_path)
    try:
        ja = banco.um("SELECT COUNT(*) AS n FROM owner WHERE is_demo=1")["n"]
        if ja and not reset:
            return {"ja_semeado": True}
        if ja and reset:
            _apagar_demo(banco, cfg.media_dir)
        os.makedirs(cfg.media_dir, exist_ok=True)
        z = np.load(os.path.join(sintetico, "vetores.npz"), allow_pickle=False)
        arq_idx = {str(a): i for i, a in enumerate(z["arq"])}
        with open(os.path.join(sintetico, "PETS.csv"), encoding="utf-8", newline="") as f:
            pets = list(csv.DictReader(f))
        agora = C.Relogio(cfg.agora_fixa).agora()
        agora_s = C.iso(agora)
        mes = agora.strftime("%Y-%m")
        distritos = sorted({p["area"] for p in pets})

        escritos = []
        fotos_total = 0
        with banco.tx() as c:
            for ab in C.ABRIGOS:
                c.execute("INSERT OR IGNORE INTO shelter (shelter_id, name, kind, is_demo) VALUES (?,?,?,1)",
                          (ab["shelter_id"], ab["name"], ab["kind"]))
            c.execute("INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name,"
                      " amount_sen, fee_sen, status, month, created_at, seeded)"
                      " VALUES ('pay_demo_sponsor', 1, 'sponsor', NULL, NULL, ?, ?, 0, 'approved', ?, ?, 1)",
                      (C.PATROCINADOR_DEMO, SPONSOR_SEN, mes, agora_s))

            # contas que recebem alerta: 3 por bairro, e são donas dos pets do bairro
            contas_por_bairro = {}
            for d_i, bairro in enumerate(distritos):
                lista = []
                for k in range(N_CONTAS_ALERTA // len(distritos)):
                    oid = f"u_demo_alerta_{d_i}_{k}"
                    c.execute("INSERT INTO owner (owner_id, created_at, area, alerts_opt_in, is_demo)"
                              " VALUES (?,?,?,1,1)", (oid, agora_s, bairro))
                    lista.append(oid)
                contas_por_bairro[bairro] = lista

            usados = {b: 0 for b in distritos}
            for pt in pets:
                code, bairro = pt["pet_code"], pt["area"]
                dono = contas_por_bairro[bairro][usados[bairro] % len(contas_por_bairro[bairro])]
                usados[bairro] += 1
                salt = os.urandom(16)
                voltas = C.LIMITES["pbkdf2_voltas"]
                c.execute("INSERT INTO pet (pet_id, owner_id, name, species, main_color, area, status, secret_salt,"
                          " secret_hash, secret_iters, mark_attempts, mark_locked_until, created_at, is_demo)"
                          " VALUES (?,?,?,?,?,?,'home',?,?,?,0,NULL,?,1)",
                          (f"p_demo_{code}", dono, pt["name"], pt["species"], int(pt["main_color"]), bairro, salt,
                           R.hash_sinal(R.normalizar_sinal(pt["secret_mark"]), salt, voltas), voltas, agora_s))
                for kind in ("reg1", "reg2"):
                    arq = f"synthetic_{code}_{kind}.jpg"
                    i = arq_idx[arq]
                    with open(os.path.join(sintetico, "fotos", arq), "rb") as f:
                        grande, mini = embed.clean_images(f.read())
                    base = f"ph_demo_{code}_{kind}"
                    nome_g, nome_t = f"{base}.jpg", f"{base}_t.jpg"
                    for nome, dados in ((nome_g, grande), (nome_t, mini)):
                        with open(os.path.join(cfg.media_dir, nome), "wb") as f:
                            f.write(dados)
                        escritos.append(nome)
                    c.execute("INSERT INTO pet_photo (photo_id, pet_id, file_path, thumb_path, animal, orig, dh,"
                              " area_frac, model_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (base, f"p_demo_{code}", nome_g, nome_t,
                               z["animal"][i].astype(np.float32).tobytes(),
                               z["orig"][i].astype(np.float32).tobytes(),
                               np.asarray(z["dh"][i], dtype=np.uint8).tobytes(),
                               float(z["area"][i]), C.MODEL_ID, agora_s))
                    fotos_total += 1

            # assinaturas semeadas: 15 contas, 5 por abrigo, cenário base
            for i in range(N_ASSINANTES):
                oid = f"u_demo_assinante_{i:02d}"
                bairro = distritos[i % len(distritos)]
                c.execute("INSERT INTO owner (owner_id, created_at, area, alerts_opt_in, is_demo)"
                          " VALUES (?,?,?,1,1)", (oid, agora_s, bairro))
                shelter = C.ABRIGOS[i % len(C.ABRIGOS)]["shelter_id"]
                mural = f"Demo Supporter {i + 1:02d}" if i % 3 != 0 else None
                homenagem = f"In honour of Demo Pet {i + 1:02d}" if i % 5 == 0 else None
                c.execute("INSERT INTO subscription (subscription_id, owner_id, shelter_id, status, wall_name, tribute,"
                          " started_at, cancelled_at) VALUES (?,?,?,'active',?,?,?,NULL)",
                          (f"sub_demo_{i:02d}", oid, shelter, mural, homenagem, agora_s))
                c.execute("INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name,"
                          " amount_sen, fee_sen, status, month, created_at, seeded)"
                          " VALUES (?,1,'subscription',?,?,NULL,?,?,'approved',?,?,1)",
                          (f"pay_demo_sub_{i:02d}", oid, shelter, C.LIMITES["assinatura_sen"],
                           C.LIMITES["taxa_sen"], mes, agora_s))
        return {"pets": len(pets), "fotos_pet": fotos_total, "contas_alerta": N_CONTAS_ALERTA,
                "assinaturas": N_ASSINANTES, "patrocinio_sen": SPONSOR_SEN, "mes": mes}
    finally:
        banco.fechar()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Semeia a demonstração (sem HTTP)")
    ap.add_argument("--reset", action="store_true", help="apaga os dados demo antes de semear")
    a = ap.parse_args(argv)
    cfg = C.carregar_config()
    resultado = semear(cfg, reset=a.reset)
    print(resultado)


if __name__ == "__main__":
    main()
