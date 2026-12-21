"""Testes do módulo de modelo do produto (T1). Rodar: python produto/modelo/teste_modelo.py

Imprime OK no fim, ou a lista de falhas (sai com código 1). Não relaxa limite algum.
(a) top_candidates à mão; (b) near_duplicate nos dois critérios; (c) paridade com o .npz do processar.py
congelado; (d) EXIF de rotação 6; (e) arquivo de texto com nome .jpg; (f) clean_images sem EXIF;
(g) FakeEmbedder determinístico com norma 1. Depois, medidas informativas do acervo sintético.
"""
import csv
import json
import io
import os
import sys
import time

import numpy as np
from PIL import Image, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.normpath(os.path.join(HERE, "..", ".."))
DEMO = os.path.join(RAIZ, "produto", "demo", "sintetico")
sys.path.insert(0, HERE)
import embed  # noqa: E402
import rank  # noqa: E402

FALHAS = []


def checar(nome, ok, detalhe=""):
    print(("  ok   " if ok else "  FALHA ") + nome + (f" | {detalhe}" if detalhe else ""))
    if not ok:
        FALHAS.append(nome)


def unit(i, n=384):
    v = np.zeros(n, np.float32)
    v[i] = 1.0
    return v


def teste_a_top_candidates():
    q = unit(0)
    G = np.stack([unit(0) * 0.9, unit(0) * 0.2, unit(0) * 0.9, unit(0) * 0.5,
                  unit(0) * 0.5 - unit(1) * 0.3, unit(1)])
    pet = np.array([7, 7, 3, 5, 5, 9])  # pet 7: melhor 0.9; pet 3: 0.9 (empate); pet 5: 0.5; pet 9: 0
    r5 = rank.top_candidates(q, G, pet, k=5)
    checar("a1 ordem por nota e empate para o menor pet_idx",
           [p for p, _ in r5] == [3, 7, 5, 9], str([p for p, _ in r5]))
    checar("a2 nota é o máximo das fotos do pet", abs(r5[2][1] - 0.5) < 1e-6 and abs(r5[0][1] - 0.9) < 1e-5,
           f"pet5={r5[2][1]:.3f} pet3={r5[0][1]:.3f}")
    checar("a3 k limita a lista", [p for p, _ in rank.top_candidates(q, G, pet, k=2)] == [3, 7])
    checar("a4 sem linhas devolve lista vazia", rank.top_candidates(q, G[:0], pet[:0], k=5) == [])
    ok_tipo = all(isinstance(p, int) and isinstance(s, float) for p, s in r5)
    checar("a5 tipos de saída (int, float)", ok_tipo)


def teste_b_near_duplicate():
    dh = np.zeros(64, bool)
    dh6 = dh.copy(); dh6[:6] = True
    dh7 = dh.copy(); dh7[:7] = True
    e = unit(0)
    f = np.zeros(384, np.float32); f[0] = 0.96; f[1] = np.sqrt(1 - 0.96 ** 2)
    g = np.zeros(384, np.float32); g[0] = 0.94; g[1] = np.sqrt(1 - 0.94 ** 2)
    checar("b1 dh a 6 bits de distância conta como quase igual", rank.near_duplicate(dh, e, dh6, unit(5)) is True)
    checar("b2 dh a 7 bits não conta", rank.near_duplicate(dh, e, dh7, unit(5)) is False)
    checar("b3 orig acima de 0,95 conta, dh longe", rank.near_duplicate(dh7, e, np.zeros(64, bool), f) is True)
    checar("b4 orig de 0,94 não conta", rank.near_duplicate(dh7, e, np.zeros(64, bool), g) is False)


def ler_npz():
    z = np.load(os.path.join(DEMO, "vetores.npz"))
    return {k: z[k] for k in z.files}


def teste_c_paridade(vet):
    arq = list(vet["arq"])
    idx = [0, 20, 40, 60, 80, 100]
    piores = []
    for i in idx:
        nome = arq[i]
        with open(os.path.join(DEMO, "fotos", nome), "rb") as f:
            e = embed.embed_bytes(f.read())
        s_orig = float(e.orig @ vet["orig"][i])
        s_anim = float(e.animal @ vet["animal"][i])
        dh_ok = bool(np.array_equal(e.dh, vet["dh"][i].astype(bool)))
        d_area = abs(e.area - float(vet["area"][i]))
        piores.append((nome, s_orig, s_anim, dh_ok, d_area))
    min_o = min(p[1] for p in piores)
    min_a = min(p[2] for p in piores)
    checar("c1 orig: semelhança >= 0,9999 nas 6 imagens", min_o >= 0.9999, f"mínimo {min_o:.6f}")
    checar("c2 animal: semelhança >= 0,9999 nas 6 imagens", min_a >= 0.9999, f"mínimo {min_a:.6f}")
    checar("c3 dh idêntico nas 6 imagens", all(p[3] for p in piores))
    checar("c4 area com diferença < 1e-6", max(p[4] for p in piores) < 1e-6, f"maior {max(p[4] for p in piores):.2e}")


def teste_d_exif():
    base = Image.open(os.path.join(DEMO, "fotos", "synthetic_dog_01_reg1.jpg")).convert("RGB")
    ref = io.BytesIO(); base.save(ref, "PNG")
    girada = base.transpose(Image.Transpose.ROTATE_90)  # pixels guardados deitados
    exif = Image.Exif(); exif[0x0112] = 6                # marca "girar para exibir"
    com = io.BytesIO(); girada.save(com, "PNG", exif=exif.tobytes())
    im_exif = Image.open(io.BytesIO(com.getvalue()))
    desfeita = ImageOps.exif_transpose(im_exif).convert("RGB")
    checar("d1 exif_transpose desfaz a rotação exatamente", np.array_equal(np.asarray(desfeita), np.asarray(base)))
    e_ref = embed.embed_bytes(ref.getvalue())
    e_exif = embed.embed_bytes(com.getvalue())
    s = float(e_ref.animal @ e_exif.animal)
    s2 = float(e_ref.orig @ e_exif.orig)
    checar("d2 EXIF 6 dá o mesmo vetor da imagem girada de verdade (animal e orig >= 0,9999)",
           s >= 0.9999 and s2 >= 0.9999, f"animal {s:.6f} orig {s2:.6f}")
    sem_exif = io.BytesIO(); girada.save(sem_exif, "PNG")
    e_sem = embed.embed_bytes(sem_exif.getvalue())
    print(f"     (info) sem tratar o EXIF, animal fica em {float(e_ref.animal @ e_sem.animal):.4f} da referência")


def teste_e_bad_file():
    try:
        embed.embed_bytes(b"isto nao e uma imagem, e so texto" * 10)
        checar("e1 texto com nome .jpg dá BAD_FILE", False, "não levantou")
    except embed.ImageRejected as ex:
        checar("e1 texto com nome .jpg dá BAD_FILE", ex.code == "BAD_FILE", ex.code)
    try:
        embed.embed_bytes(b"0" * (embed.MAX_BYTES + 1))
        checar("e2 arquivo acima de 10 MB dá TOO_LARGE", False, "não levantou")
    except embed.ImageRejected as ex:
        checar("e2 arquivo acima de 10 MB dá TOO_LARGE", ex.code == "TOO_LARGE", ex.code)


def teste_f_limpeza():
    base = Image.open(os.path.join(DEMO, "fotos", "synthetic_cat_01_reg1.jpg")).convert("RGB")
    b = io.BytesIO(); exif = Image.Exif(); exif[0x0112] = 1; exif[0x010F] = "teste"
    base.save(b, "JPEG", exif=exif.tobytes(), quality=95)
    grande, mini = embed.clean_images(b.getvalue())
    g = Image.open(io.BytesIO(grande)); m = Image.open(io.BytesIO(mini))
    checar("f1 JPEG sem EXIF nem XMP", len(g.getexif()) == 0 and "xmp" not in g.info and "exif" not in g.info)
    checar("f2 lado máximo 1024 e miniatura 512", max(g.size) <= 1024 and max(m.size) <= 512, f"{g.size} {m.size}")


def teste_g_fake():
    f = embed.FakeEmbedder()
    x = f.embed_bytes(b"foto A")
    y = f.embed_bytes(b"foto A")
    z = f.embed_bytes(b"foto B")
    checar("g1 mesmo arquivo, mesmo vetor", np.array_equal(x.animal, y.animal) and np.array_equal(x.dh, y.dh))
    checar("g2 arquivo diferente, vetor diferente", not np.array_equal(x.animal, z.animal))
    checar("g3 norma 1 e area 0,5", abs(np.linalg.norm(x.animal) - 1) < 1e-5 and abs(np.linalg.norm(x.orig) - 1) < 1e-5
           and x.area == 0.5 and x.dh.shape == (64,))


def medidas_acervo(vet):
    with open(os.path.join(DEMO, "vetores.resumo.json"), encoding="utf-8") as f:
        resumo = json.load(f)
    checar("k1 resumo completo, 108 fotos e 36 animais",
           resumo["completo"] is True and resumo["processadas_total"] == 108 and resumo["animais_na_saida"] == 36)
    area = vet["area"].astype(float)
    checar("k2 area de todas as 108 entre 0,03 e 0,90", bool(((area >= 0.03) & (area <= 0.90)).all()),
           f"min {area.min():.3f} max {area.max():.3f}")
    pets = vet["pet"].astype(str)
    arq = vet["arq"].astype(str)
    with open(os.path.join(DEMO, "PETS.csv"), encoding="utf-8") as f:
        especie = {r["pet_code"]: r["species"] for r in csv.DictReader(f)}
    reg = np.array(["_found" not in a for a in arq])
    achado = ~reg
    ids = np.unique(pets[reg])
    pi = np.searchsorted(ids, pets)
    hits = {1: 0, 5: 0}
    erros = []
    for i in np.flatnonzero(achado):
        esp = especie[pets[i]]
        mask = reg & np.array([especie[p] == esp for p in pets])
        top = rank.top_candidates(vet["animal"][i], vet["animal"][mask], pi[mask], k=5)
        proprio = int(np.searchsorted(ids, pets[i]))
        ordem = [p for p, _ in top]
        pos = ordem.index(proprio) + 1 if proprio in ordem else None
        for k in hits:
            hits[k] += int(pos is not None and pos <= k)
        if pos != 1:
            erros.append((str(pets[i]), pos))
    print(f"     (info) found achou o próprio pet: top1 {hits[1]}/36, top5 {hits[5]}/36 (filtro só de espécie, rank.py)")
    print(f"     (info) pets com erro em top1 (pet, posição): {erros}")
    print("     (info) par parecido: dog_01 e dog_02 (mesmos parâmetros de desenho, só a semente do padrão difere)")


def main():
    t0 = time.time()
    info = embed.load()
    print(f"modelo: {info['model_id']} | processar.py SHA-256 confere: {info['frozen_ok']}")
    if not info["frozen_ok"]:
        checar("processar.py congelado tem o SHA-256 de CONGELAMENTO.md", False, info["processar_sha256"])
    print("(a) top_candidates");   teste_a_top_candidates()
    print("(b) near_duplicate");   teste_b_near_duplicate()
    vet = ler_npz()
    print("(c) paridade com o processar.py congelado"); teste_c_paridade(vet)
    print("(d) rotação EXIF");     teste_d_exif()
    print("(e) arquivo inválido"); teste_e_bad_file()
    print("(f) limpeza de imagem"); teste_f_limpeza()
    print("(g) FakeEmbedder");     teste_g_fake()
    print("acervo sintético");     medidas_acervo(vet)
    dt = time.time() - t0
    print(f"tempo: {dt:.1f} s")
    if FALHAS:
        print("FALHAS: " + "; ".join(FALHAS))
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
