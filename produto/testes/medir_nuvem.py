"""Mede o servidor como ele vai rodar no Cloud Run: a partir de uma cópia do contexto, em outra pasta, com os
modelos de verdade, um núcleo de processador e o bucket simulado com 50 ms por pedido (suposição).

Uso: python produto/testes/medir_nuvem.py     (rode antes hospedagem/montar_contexto.py; cerca de 1 min)
Só Windows: usa a API do sistema para fixar o núcleo e ler o pico de memória.
"""
import base64
import ctypes
import http.client
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

TESTES = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTES))
from bucket_falso import BUCKET, BucketFalso  # noqa: E402

CONTEXTO = TESTES.parents[1] / "hospedagem" / "contexto"
PORTA = int(os.environ.get("BR_MEDIR_PORTA") or 8795)
ORIGEM = "https://balik-rumah.web.app"


class Mem(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("faltas", ctypes.c_uint32)] + [
        (n, ctypes.c_size_t) for n in ("pico_ws", "ws", "a", "b", "c", "d", "privada", "pico_privada")]


def memoria(proc):
    m = Mem()
    m.cb = ctypes.sizeof(m)
    ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(int(proc._handle)), ctypes.byref(m), m.cb)
    return {"residente": m.ws / 2**20, "pico residente": m.pico_ws / 2**20, "pico privada": m.pico_privada / 2**20}


class Nav:
    def __init__(self):
        self.cookie = ""

    def req(self, metodo, caminho, corpo=None, cab=None):
        con = http.client.HTTPConnection("127.0.0.1", PORTA, timeout=120)
        h = {"Origin": ORIGEM, "Content-Type": "application/json", "Cookie": self.cookie, **(cab or {})}
        con.request(metodo, caminho, None if metodo == "GET" else json.dumps(corpo or {}), h)
        r = con.getresponse()
        dados = r.read()
        if r.getheader("Set-Cookie"):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        con.close()
        return r.status, json.loads(dados) if dados[:1] in (b"{", b"[") else None


def foto_grande(semente, w, h, f):
    base = Image.open(CONTEXTO / "produto/demo/sintetico/fotos/synthetic_dog_03_found.jpg").convert("RGB").resize((w, h))
    ruido = np.random.default_rng(semente).integers(0, 26, (h // 4, w // 4, 3), dtype=np.uint8)
    im = Image.fromarray(np.asarray(base) // 2 + np.asarray(Image.fromarray(ruido).resize((w, h), 0)))
    b = io.BytesIO()
    im.save(b, f, **({"quality": 85} if f == "JPEG" else {"compress_level": 1}))
    return b.getvalue()


def buscar(nav, dados, saida):
    t = time.perf_counter()
    s, u = nav.req("POST", "/api/photos", {"data_b64": base64.b64encode(dados).decode()})
    if s != 201:
        saida.append((s, u, time.perf_counter() - t))
        return
    s, o = nav.req("POST", "/api/sightings", {"species": "dog", "area": "Demo", "upload_id": u["upload_id"]})
    saida.append((s, len(o.get("candidates", [])), time.perf_counter() - t))


def ligar(app, env):
    t = time.perf_counter()
    proc = subprocess.Popen([sys.executable, "produto/servidor/app.py"], cwd=app, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    ctypes.windll.kernel32.SetProcessAffinityMask(ctypes.c_void_p(int(proc._handle)), 1)
    while time.perf_counter() - t < 60:
        if proc.poll() is not None:
            sys.exit("o servidor não subiu:\n" + proc.stderr.read())
        try:
            s, o = Nav().req("GET", "/api/health")
            if s == 200:
                return proc, time.perf_counter() - t, o
        except OSError:
            time.sleep(0.02)
    sys.exit("sem resposta em 60 s")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="br_medir_"))
    proc = None
    try:
        app = tmp / "app"
        shutil.copytree(CONTEXTO, app)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BR_", "PORT", "PYTHON"))}
        env.update(PYTHONUTF8="1", OMP_NUM_THREADS="1", BR_MODELS_DIR=str(app / "modelos"),
                   BR_SEED_DIR=str(app / "semente"), PORT=str(PORTA), BR_PUBLIC_ORIGIN=ORIGEM)
        t = time.perf_counter()
        r = subprocess.run([sys.executable, "produto/demo/semear.py"], cwd=app, text=True, capture_output=True,
                           env={**env, "BR_DB": str(app / "semente/app.db"), "BR_MEDIA": str(app / "semente/media")})
        print("semear (passo do Dockerfile):", r.stdout.strip() or r.stderr, f"{time.perf_counter() - t:.1f} s")
        subprocess.run([sys.executable, "-m", "compileall", "-q", "produto", "equipe"], cwd=app, env=env, check=True)
        balde = BucketFalso()
        balde.atraso = 0.05
        env.update(BR_BUCKET=BUCKET, BR_GCS_ENDPOINT=balde.endereco)

        proc, seg, saude = ligar(app, env)
        print(f"1a partida (bucket vazio): {seg:.1f} s até /api/health responder; {saude}")
        proc.terminate(); proc.wait()
        tempos = []
        for _ in range(3):
            proc, seg, _ = ligar(app, env)
            tempos.append(seg)
            if len(tempos) < 3:
                proc.terminate(); proc.wait()
        print("partidas seguintes (restaurando):", ", ".join(f"{x:.1f} s" for x in tempos))
        print("memória parado:", {k: f"{v:.0f} MB" for k, v in memoria(proc).items()})

        pequena = (app / "produto/demo/sintetico/fotos/synthetic_dog_05_found.jpg").read_bytes()
        s = []
        buscar(Nav(), pequena, s)
        s = []
        buscar(Nav(), pequena, s)
        print("uma foto pequena + busca:", s)
        grandes = [("12 MP, JPEG", 4000, 3000, "JPEG"), ("39 MP, JPEG", 7200, 5400, "JPEG")]
        for nome, w, h, f in grandes:
            ds = [foto_grande(i, w, h, f) for i in range(2)]
            s = []
            fios = [threading.Thread(target=buscar, args=(Nav(), d, s)) for d in ds]
            [x.start() for x in fios]; [x.join() for x in fios]
            print(f"duas buscas ao mesmo tempo, {nome} ({len(ds[0]) / 1e6:.1f} MB):",
                  [(a, b, f"{c:.1f} s") for a, b, c in s], {k: f"{v:.0f} MB" for k, v in memoria(proc).items()})
        # pior caso: PNG no limite de pixels (abre inteiro na memória), quatro ao mesmo tempo
        im = Image.new("RGBA", (7300, 5400), (120, 90, 60, 255))
        im.paste(Image.open(io.BytesIO(pequena)).convert("RGBA").resize((4000, 4000)), (1500, 700))
        b = io.BytesIO()
        im.quantize(64).convert("RGBA").save(b, "PNG", compress_level=6)
        s = []
        if len(b.getvalue()) <= 10 * 2**20:
            fios = [threading.Thread(target=buscar, args=(Nav(), b.getvalue(), s)) for _ in range(4)]
            [x.start() for x in fios]; [x.join() for x in fios]
        print(f"quatro PNG de 39 MP com transparência ({len(b.getvalue()) / 1e6:.1f} MB):",
              [(a, c, f"{d:.1f} s") for a, c, d in s], {k: f"{v:.0f} MB" for k, v in memoria(proc).items()})

        n = Nav()
        n.req("GET", "/api/visit")
        n.req("POST", "/api/session")
        ts = []
        for i in range(9):     # o limite é de 10 denúncias por hora; acima disso nada é gravado
            t = time.perf_counter()
            n.req("POST", "/api/subscription", {"shelter_id": "x"})   # recusado: não grava
            a = time.perf_counter()
            n.req("POST", "/api/reports", {"target_type": "pet", "target_id": f"p_nada_{i}", "reason": "x"})
            ts.append((time.perf_counter() - a) - (a - t))
        print(f"guardar o banco antes de responder, rede de {balde.atraso * 1000:.0f} ms: +{statistics.median(ts) * 1000:.0f} ms"
              f" (mediana; banco de {len(balde.objetos['estado/app.db'][0]) / 1e6:.2f} MB)")
        proc.terminate()
        erros = proc.stderr.read().strip()
        print("erros no registro:", erros or "nenhum")
    finally:
        if proc and proc.poll() is None:
            proc.kill()
        time.sleep(0.5)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
