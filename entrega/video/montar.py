"""Monta o video final com as telas gravadas, a narracao e as legendas. Uso: python montar.py PASTA SAIDA.mp4"""
import html, json, os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
AQUI = os.path.dirname(os.path.abspath(__file__))
DIR, SAIDA = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"
cenas = json.load(open(os.path.join(AQUI, "cenas.json"), encoding="utf8"))
D = json.load(open(os.path.join(DIR, "duracoes.json")))
CSS = """*{box-sizing:border-box;margin:0}body{width:1920px;height:1080px;overflow:hidden;background:#F5EFE3;color:#1B2530;font-family:'Segoe UI',sans-serif;position:relative}
.marca{position:absolute;left:100px;top:64px;font:700 34px 'Palatino Linotype',Georgia,serif}.passo{position:absolute;left:100px;top:206px;font-size:34px;font-weight:600;color:#0E5A54}
h1{position:absolute;left:100px;top:262px;font:700 84px/1.14 'Palatino Linotype',Georgia,serif;white-space:pre-line}.estreito h1{width:1060px}.dois h1{width:600px;font-size:62px}
.selo{position:absolute;left:100px;bottom:340px;border:4px solid #A8321C;color:#A8321C;font-weight:700;font-size:28px;padding:10px 20px;background:#FFFCF5}
.leg{position:absolute;left:100px;bottom:80px;font-size:46px;line-height:1.34;width:1040px}.dois .leg{width:640px;font-size:40px}.largo .leg{width:1720px;font-size:40px}.largo h1{font-size:66px}
.fone{position:absolute;top:34px;width:510px;height:1012px;border:8px solid #1B2530;border-radius:26px;background:#FFFCF5}
.rot{position:absolute;top:150px;font-size:26px;font-weight:600}
.b{display:grid;grid-template-columns:640px 1fr;gap:16px 28px;align-items:center;font-size:32px;position:absolute;left:100px;top:400px;width:1640px}
.t{position:relative;height:58px;background:#E6DCC8}.t i{position:absolute;inset:0 auto 0 0;background:#0E5A54}.t i.s{background:#8D7F67}.t b{position:absolute;top:8px;font-size:32px}.t u{position:absolute;top:-8px;bottom:-8px;width:4px;background:#A8321C}
.n{position:absolute;left:100px;bottom:230px;font-size:28px;color:#55606B;width:1700px}
.c{position:absolute;left:100px;top:380px;display:grid;grid-template-columns:repeat(4,1fr);gap:36px;width:1720px}.c div{background:#FFFCF5;border:3px solid #1B2530;border-radius:4px;padding:34px 30px;font-size:30px}.c b{display:block;font:700 74px 'Palatino Linotype',Georgia,serif;margin-bottom:8px}.c .v{background:#0E5A54;color:#FFFCF5}"""


COR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def barras(linhas, nota):
    h = "".join(f'<div>{html.escape(n)}</div><div class="t"><i class="{c}" style="width:{v}%"></i>'
                f'<b style="left:calc({v}% + 16px)">{v}%</b>' + (f'<u style="left:{lim}%"></u>' if lim else "") + "</div>"
                for n, v, c, lim in linhas)
    return f'<div class="b">{h}</div><p class="n">{html.escape(nota)}</p>'


# So numeros de entrega/NUMEROS.md
GRAF = {
    ("6", 0): barras([("Our model", 81.7, "", 0), ("Exact breed and colours, from the listing", 87.2, "s", 0)],
                     "First test: 176 animals. Right pet in the top five. Rule written before the test: beat the comparison by 15 points."),
    ("6", 1): barras([("Model, species + main colour", 75.7, "", 70), ("Best simple comparison", 47.3, "s", 0)],
                     "Second test: 1,000 new animals, 3,266 photos, run once after freezing code and sample. Right pet in the top five. Red line: our limit, 70%."),
    ("6", 2): barras([("Very different backgrounds", 50.8, "", 50)],
                     "Red line: our limit, 50%. The 95% interval goes from 47.3% to 54.4%, so another sample could have failed."),
    ("6", 3): barras([("Dogs", 77.0, "", 0), ("Cats", 55.6, "", 0), ("100 animals registered", 86.4, "s", 0),
                      ("300 animals registered", 76.5, "s", 0), ("1,000 animals registered", 65.8, "s", 0)],
                     "Dogs and cats: species given. Base size: no species given. Nothing above 1,000 animals was measured."),
}
CUSTO = ('<div class="c"><div><b>RM230</b>money in: 15 supporters at RM10, and RM80 from a sponsor</div><div><b>RM20.25</b>payment fees</div>'
         '<div><b>RM20</b>hosting, paid by the sponsor</div><div class="v"><b>RM189.75</b>to shelters</div></div>'
         '<p class="n">Our assumptions, using the published fee of one payment provider. No owner was asked, and no real money moved.</p>')


def pagina(c, i):
    k, corpo, extra = c["kind"], "", ""
    if k == "phone":
        cl, extra = "estreito", '<div class="fone" style="left:1270px"></div>'
    elif k == "two":
        cl = "dois"
        extra = ('<div class="fone" style="left:800px"></div><div class="fone" style="left:1350px"></div>')
    else:
        cl, corpo = "largo", GRAF.get((c["id"], i), CUSTO)
    if k == "two":
        extra += '<p class="n" style="width:600px;bottom:400px">Left phone: the person who found the dog.<br>Right phone: the owner.</p>'
    if c.get("note"):
        extra += f'<div class="selo">{html.escape(c["note"])}</div>'
    if c["id"] == "8":
        extra += ('<p style="position:absolute;left:100px;top:470px;font-size:64px;font-weight:700;color:#0E5A54">balik-rumah.web.app</p>'
                  '<p class="n" style="width:960px;bottom:360px">All payments and shelters are simulated. Pets shown are drawings. The voice is computer-generated.</p>')
    return (f'<!doctype html><meta charset="utf8"><style>{CSS}</style><body class="{cl}"><div class="marca">Balik Rumah</div>'
            f'<div class="passo">{html.escape(c["step"])}</div><h1>{html.escape(c["title"])}</h1>{corpo}{extra}<p class="leg">{html.escape(c["say"][i])}</p>')


def quadro(a):
    c, i = a
    base = os.path.join(DIR, f"s{c['id']}_{i}")
    with open(base + ".html", "w", encoding="utf8") as f:
        f.write(pagina(c, i))
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={base}_p", "--window-size=1920,1080",
                    f"--screenshot={base}.png", "file:///" + (base + ".html").replace("\\", "/")], check=True, capture_output=True)


def cena(c):
    n, d = c["id"], D[c["id"]]
    lista = os.path.join(DIR, f"f{n}.txt")
    fim = d["inicios"][1:] + [d["total"]]
    with open(lista, "w") as f:
        f.write("ffconcat version 1.0\n")
        ant = 0
        for i, x in enumerate(fim):
            f.write(f"file s{n}_{i}.png\nduration {x - ant:.3f}\n"); ant = x
        f.write(f"file s{n}_{len(fim) - 1}.png\n")
    ent, filt, v = ["-safe", "0", "-i", lista], "[0]fps=30,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1[b0];", "b0"
    fones = {"phone": [("1278", None)], "two": [("808", "achou"), ("1358", "dono")]}.get(c["kind"], [])
    k = 1
    for x, nome in fones:
        nome = nome or next(o for o in ("achou", "dono") if os.path.isdir(os.path.join(DIR, f"q{n}_{o}")))
        ent += ["-safe", "0", "-i", os.path.join(DIR, f"q{n}_{nome}", "lista.txt")]
        filt += (f"[{k}]fps=30,scale=494:-2:flags=lanczos:in_color_matrix=bt601:in_range=pc:out_color_matrix=bt709:out_range=tv,crop=494:996:0:0,tpad=stop_mode=clone:stop_duration=30,format=yuv420p[p{k}];"
                 f"[{v}][p{k}]overlay={x}:42[b{k}];")
        v = f"b{k}"; k += 1
    a0 = k
    for i in range(len(d["dur"])):
        ent += ["-i", os.path.join(DIR, f"v{n}_{i}.wav")]
        ms = int(d["inicios"][i] * 1000)
        filt += f"[{a0 + i}]adelay={ms}:all=1[a{i}];"
    filt += "".join(f"[a{i}]" for i in range(len(d["dur"]))) + f"amix=inputs={len(d['dur'])}:normalize=0,apad[a]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *ent, "-filter_complex", filt, "-map", f"[{v}]", "-map", "[a]", "-t", str(d["total"]),
                    "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-r", "30", *COR, "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
                    os.path.join(DIR, f"cena{n}.mkv")], check=True)


with ThreadPoolExecutor(4) as p:
    list(p.map(quadro, [(c, i) for c in cenas for i in range(len(c["say"]))]))
with ThreadPoolExecutor(2) as p:
    list(p.map(cena, cenas))
ent = [x for c in cenas for x in ("-i", os.path.join(DIR, f"cena{c['id']}.mkv"))]
filt = "".join(f"[{i}:v][{i}:a]" for i in range(len(cenas))) + f"concat=n={len(cenas)}:v=1:a=1[v][x];[x]loudnorm=I=-16:TP=-1.5[a]"
subprocess.run(["ffmpeg", "-v", "error", "-y", *ent, "-filter_complex", filt, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "20",
                "-pix_fmt", "yuv420p", *COR, "-ar", "48000", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", SAIDA], check=True)
print("PRONTO", SAIDA)
