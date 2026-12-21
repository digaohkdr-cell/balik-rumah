"""Tres desenhos novos de um cachorro que nao esta na base de demonstracao: dois para cadastrar, um para buscar."""
import os, random, sys
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(AQUI, "..", "..", "produto", "demo"))
import gerar_pets as G
p = {"cor": 3, "corpo": 1.05, "orelha": "caida", "padrao": "manchas", "semente_padrao": 77,
     "papel": G.PAPEIS_CADASTRO[1], "papel_achado": G.FUNDOS_ACHADO[3]}
r = random.Random(20261222)
for v in ("reg1", "reg2", "found"):
    a = v == "found"
    G._pet_img("dog", {**p, **G._pose(r, a)}, a, r).save(os.path.join(sys.argv[1], f"tofu_{v}.jpg"), quality=92)
