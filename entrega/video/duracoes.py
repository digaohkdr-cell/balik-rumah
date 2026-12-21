"""Mede as falas e monta o relogio de cada cena. Uso: python duracoes.py PASTA"""
import json, os, sys, wave
AQUI = os.path.dirname(os.path.abspath(__file__))
PAUSA = {("3", 1): 2.6, ("3", 2): 1.2, ("4", 0): 1.0, ("4", 1): 1.2, ("8", 2): 1.5}   # segundos a mais depois da fala
o = {}
for c in json.load(open(os.path.join(AQUI, "cenas.json"), encoding="utf8")):
    t, ini, dur = .4, [], []
    for i in range(len(c["say"])):
        with wave.open(os.path.join(sys.argv[1], f"v{c['id']}_{i}.wav")) as a:
            x = a.getnframes() / a.getframerate()
        ini.append(round(t, 2)); dur.append(round(x, 2)); t += x + .35 + PAUSA.get((c["id"], i), 0)
    o[c["id"]] = {"inicios": ini, "dur": dur, "total": round(t + .2, 2)}
json.dump(o, open(os.path.join(sys.argv[1], "duracoes.json"), "w"))
print("total", round(sum(x["total"] for x in o.values()), 1), "s")
