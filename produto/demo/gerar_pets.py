"""Gera 36 pets sintéticos (18 cães, 18 gatos), 3 fotos cada: reg1, reg2 (cadastro) e found (achado).

Desenhos feitos por código (Pillow), estilo recorte de papel. Semente fixa. Não usa foto real.
Grava em produto/demo/sintetico/: fotos/*.jpg (108), PETS.csv, LISTA.csv.

Uso: python produto/demo/gerar_pets.py
"""
import csv
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SEMENTE = 20261221
TAM = 512
HERE = os.path.dirname(os.path.abspath(__file__))
SAIDA = os.path.join(HERE, "sintetico")
FOTOS = os.path.join(SAIDA, "fotos")

# As 7 cores oficiais (main_color). Valores RGB só para o desenho.
CORES = {
    1: ("Black", (38, 35, 32)),
    2: ("Brown", (122, 78, 45)),
    3: ("Golden", (201, 139, 43)),
    4: ("Yellow", (232, 199, 90)),
    5: ("Cream", (239, 226, 194)),
    6: ("Gray", (142, 144, 146)),
    7: ("White", (244, 242, 236)),
}
TINTA = (27, 37, 48)
# Cada pet tem o seu papel e o seu fundo de achado, para que as fotos de pets diferentes não se pareçam.
PAPEIS_CADASTRO = [(245, 239, 227), (236, 228, 210), (226, 238, 232), (240, 226, 232), (232, 232, 244),
                   (244, 236, 214), (222, 234, 210), (238, 214, 200), (214, 226, 240), (246, 246, 238),
                   (230, 218, 240), (218, 232, 218)]
FUNDOS_ACHADO = [(196, 214, 182), (201, 196, 186), (222, 205, 186), (186, 200, 214), (170, 196, 170),
                 (214, 190, 170), (190, 180, 200), (200, 214, 226), (226, 210, 160), (176, 186, 176)]
NOMES = ["Ginger", "Pepper", "Miso", "Biscuit", "Olive", "Mango", "Clover", "Pickle", "Waffle",
         "Tofu", "Nacho", "Maple", "Peanut", "Sesame", "Juniper", "Kiwi", "Basil", "Otis",
         "Luna", "Hazel", "Milo", "Poppy", "Rusty", "Dumpling", "Ember", "Pebble", "Saffron",
         "Truffle", "Cocoa", "Bramble", "Fern", "Socks", "Nutmeg", "Willow", "Turnip", "Acorn"]
AREAS = ["Demo District North", "Demo District South", "Demo District East", "Demo District West"]
PALAVRAS_SEGREDO = ["blue kite", "old tin", "red door", "green bell", "paper moon", "silver spoon",
                    "quiet river", "brass key", "tall pine", "soft drum", "white stone", "loud train",
                    "sunny lamp", "wooden boat", "bright sock", "cloudy hat", "tiny bell", "warm bread"]


def _rgb_escuro(c, f=0.62):
    return tuple(int(x * f) for x in c)


def _fundo(rng, achado, cor):
    if not achado:
        return Image.new("RGB", (TAM, TAM), cor)
    im = Image.new("RGB", (TAM, TAM), cor)
    d = ImageDraw.Draw(im)
    for _ in range(rng.randint(3, 6)):  # faixas e manchas para dar cenário
        x0, y0 = rng.randint(0, TAM), rng.randint(0, TAM)
        d.rectangle([x0, y0, x0 + rng.randint(40, 160), y0 + rng.randint(10, 40)], fill=_rgb_escuro(im.getpixel((5, 5)), 0.9))
    return im


def _silhueta_e_detalhes(species, p):
    """Desenha o animal em volta de (256, 256). Devolve (silhueta L, máscara de padrão L, máscara de olhos L)."""
    sil = Image.new("L", (TAM, TAM), 0)
    pat = Image.new("L", (TAM, TAM), 0)
    olhos = Image.new("L", (TAM, TAM), 0)
    dm = ImageDraw.Draw(sil)
    dp, do = ImageDraw.Draw(pat), ImageDraw.Draw(olhos)
    cx, cy, b = 256, 256, p["corpo"]
    if species == "dog":
        for x in (cx + 60, cx - 95):  # pernas
            dm.rounded_rectangle([x, cy + 50, x + 26, cy + 180], radius=12, fill=255)
        dm.ellipse([cx - 110 * b, cy - 30, cx + 110 * b, cy + 95], fill=255)  # tronco
        dm.ellipse([cx + 40, cy - 135, cx + 170, cy + 0], fill=255)  # cabeca
        dm.ellipse([cx + 130, cy - 80, cx + 200, cy - 20], fill=255)  # focinho
        if p["orelha"] == "caida":
            dm.ellipse([cx + 60, cy - 135, cx + 100, cy - 45], fill=255)
        else:
            dm.polygon([(cx + 70, cy - 120), (cx + 95, cy - 190), (cx + 112, cy - 110)], fill=255)
        dm.line([(cx - 100, cy - 5), (cx - 150, cy - 60), (cx - 175, cy - 110)], fill=255, width=22)
        do.ellipse([cx + 112, cy - 92, cx + 124, cy - 80], fill=255)
        do.ellipse([cx + 186, cy - 66, cx + 200, cy - 52], fill=255)  # nariz
    else:
        for x in (cx + 45, cx - 70):  # patas curtas
            dm.rounded_rectangle([x, cy + 50, x + 24, cy + 118], radius=10, fill=255)
        dm.ellipse([cx - 85 * b, cy - 20, cx + 85 * b, cy + 85], fill=255)  # tronco
        dm.ellipse([cx + 25, cy - 125, cx + 135, cy - 15], fill=255)  # cabeca
        if p["orelha"] == "caida":
            dm.polygon([(cx + 35, cy - 100), (cx + 48, cy - 150), (cx + 80, cy - 112)], fill=255)
            dm.polygon([(cx + 80, cy - 112), (cx + 112, cy - 150), (cx + 120, cy - 96)], fill=255)
        else:
            dm.polygon([(cx + 30, cy - 110), (cx + 42, cy - 175), (cx + 78, cy - 118)], fill=255)
            dm.polygon([(cx + 78, cy - 118), (cx + 118, cy - 175), (cx + 126, cy - 104)], fill=255)
        dm.line([(cx - 80, cy + 60), (cx - 150, cy + 20), (cx - 140, cy - 60)], fill=255, width=16)
        do.ellipse([cx + 52, cy - 90, cx + 66, cy - 76], fill=255)
        do.ellipse([cx + 92, cy - 90, cx + 106, cy - 76], fill=255)
        do.polygon([(cx + 76, cy - 66), (cx + 84, cy - 56), (cx + 92, cy - 66)], fill=255)  # nariz
    # padrão de pelagem
    tipo = p["padrao"]
    r = random.Random(p["semente_padrao"])
    if tipo == "manchas":
        for _ in range(r.randint(6, 10)):
            x, y, t = cx + r.randint(-120, 120), cy + r.randint(-120, 100), r.randint(20, 46)
            dp.ellipse([x, y, x + t, y + t], fill=255)
    elif tipo == "listras":
        for k in range(-4, 6):
            x = cx - 150 + k * 40 + r.randint(-6, 6)
            dp.line([(x, cy - 160), (x + 30, cy + 160)], fill=255, width=14)
    elif tipo == "mascara":
        dp.ellipse([cx + 60, cy - 120 if species == "cat" else cy - 125, cx + 200, cy - 20], fill=255)
    elif tipo == "meias":
        for x in (cx + 60, cx - 95) if species == "dog" else (cx + 45, cx - 70):
            dp.rectangle([x - 2, cy + 115, x + 30, cy + 190], fill=255)
    return sil, pat, olhos


def _pet_img(species, p, achado, rng):
    sil, pat, olhos = _silhueta_e_detalhes(species, p)
    cor_principal = CORES[p["cor"]][1]
    clara = sum(cor_principal) > 450
    cor_padrao = (255, 252, 245) if (not clara or p["padrao"] == "mascara") else _rgb_escuro(cor_principal, 0.55)
    if p["padrao"] == "meias":
        cor_padrao = (250, 248, 242) if not clara else (60, 46, 36)
    corpo = Image.new("RGB", (TAM, TAM), cor_principal)
    pelagem = Image.new("RGB", (TAM, TAM), cor_padrao)
    corpo.paste(pelagem, (0, 0), ImageChops.multiply(pat, sil))
    rgb = Image.new("RGB", (TAM, TAM), TINTA)
    rgb.paste(corpo, (0, 0), sil)
    rgb.paste(TINTA, (0, 0), olhos)
    borda = ImageChops.subtract(sil.filter(ImageFilter.MaxFilter(13)), sil)
    alfa = ImageChops.add(sil, borda)
    rgba = rgb.convert("RGBA")
    rgba.putalpha(alfa)
    # pose
    rgba = rgba.rotate(p["giro"], resample=Image.BICUBIC, center=(256, 256))
    if p["espelho"]:
        rgba = rgba.transpose(Image.FLIP_LEFT_RIGHT)
    e = p["escala"]
    rgba = rgba.resize((int(TAM * e), int(TAM * e)), Image.LANCZOS)
    fundo = _fundo(rng, achado, p["papel_achado"] if achado else p["papel"])
    if p.get("luz"):
        fundo = Image.eval(fundo, lambda v: min(255, int(v * p["luz"])))
    x = (TAM - rgba.width) // 2 + p["dx"]
    y = (TAM - rgba.height) // 2 + p["dy"]
    fundo.paste(rgba, (x, y), rgba)
    return fundo.convert("RGB")


def _parametros_pet(rng, species, i):
    return {
        "cor": rng.randint(1, 7),
        "corpo": rng.uniform(0.92, 1.1),
        "orelha": rng.choice(["caida", "em_pe"]),
        "padrao": rng.choice(["liso", "manchas", "listras", "mascara", "meias"]),
        "semente_padrao": rng.randint(0, 10**6),
        "papel": rng.choice(PAPEIS_CADASTRO),
        "papel_achado": rng.choice(FUNDOS_ACHADO),
    }


def _pose(rng, achado):
    if not achado:
        return {"escala": rng.uniform(0.95, 1.0), "giro": rng.uniform(-4, 4), "espelho": rng.random() < 0.5,
                "dx": rng.randint(-10, 10), "dy": rng.randint(-8, 8), "luz": None}
    return {"escala": rng.uniform(0.78, 0.95), "giro": rng.uniform(-18, 18), "espelho": rng.random() < 0.5,
            "dx": rng.randint(-50, 50), "dy": rng.randint(-40, 40), "luz": rng.uniform(0.85, 1.08)}


def main():
    os.makedirs(FOTOS, exist_ok=True)
    rng = random.Random(SEMENTE)
    pets, lista = [], []
    usados = set()
    segredos = rng.sample(PALAVRAS_SEGREDO, len(PALAVRAS_SEGREDO))
    nomes = rng.sample(NOMES, len(NOMES))
    for especie in ("dog", "cat"):
        for i in range(1, 19):
            codigo = f"{especie}_{i:02d}"
            p = _parametros_pet(rng, especie, i)
            if especie == "dog" and i == 2:  # par propositalmente parecido com dog_01
                p = dict(pets[0]["p"]); p["semente_padrao"] += 1
            pets.append({"codigo": codigo, "especie": especie, "p": p})
    for n, pet in enumerate(pets):
        p, especie, codigo = pet["p"], pet["especie"], pet["codigo"]
        r = random.Random(SEMENTE + n)
        area = AREAS[n % len(AREAS)]
        segredo = f"{segredos[n % len(segredos)]} {n + 1}" if n >= len(segredos) else segredos[n]
        pet.update(cor=p["cor"], nome=nomes[n], area=area, segredo=segredo)
        for vista in ("reg1", "reg2", "found"):
            achado = vista == "found"
            pose = _pose(r, achado)
            img = _pet_img(especie, {**p, **pose}, achado, r)
            arq = f"synthetic_{especie}_{codigo[-2:]}_{vista}.jpg"
            img.save(os.path.join(FOTOS, arq), "JPEG", quality=92)
            lista.append((codigo, arq))
    with open(os.path.join(SAIDA, "PETS.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pet_code", "species", "main_color", "name", "area", "secret_mark"])
        for pet in pets:
            w.writerow([pet["codigo"], pet["especie"], pet["cor"], pet["nome"], pet["area"], pet["segredo"]])
    with open(os.path.join(SAIDA, "LISTA.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["PetID", "arquivo"])
        w.writerows(lista)
    print(f"pets: {len(pets)} | fotos: {len(lista)} | saida: {SAIDA}")


if __name__ == "__main__":
    main()
