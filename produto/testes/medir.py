"""Medições reais deste computador (T7). Grava produto/medicoes/medicoes.json.

Uso:  python produto/testes/medir.py        (cerca de 1 minuto; sequencial, um thread de trabalho)

Cada número tem: valor (= mediana), unidade, mediana, p95, repetições e como foi medido.
Nada é estimado: quando um número vem de tamanho de arquivo ou de memória, o método está escrito.

Fontes:
  - embed.embed_bytes: 20 imagens sintéticas de produto/demo/sintetico/fotos (espaçadas entre as 108).
  - busca com 36 pets: vetores 'animal' das fotos de cadastro (reg1, reg2) de produto/demo/sintetico/vetores.npz,
    consulta com a foto de achado de cada pet; mesmo caminho do servidor (filtro de espécie + rank.top_candidates).
  - busca com 3.266 vetores: teste2/dados/vetores.npz, lido SÓ para medir velocidade (não há julgamento aqui).
  - vetores aleatórios de 1.000, 10.000 e 100.000: rótulo 'vetores aleatórios, mede só tempo'.
  - memória: RSS do processo do servidor (subido com BR_DB e BR_MEDIA temporários, banco semeado) e deste script.
  - tamanho do front: bytes de produto/web/ lidos do disco; gzip calculado pela biblioteca padrão.
  - bytes por foto: banco (soma dos BLOBs de pet_photo) e disco (JPEG grande e miniatura de cada foto semeada).
"""
import datetime as dt
import gzip
import json
import os
import platform
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
PRODUTO = RAIZ / "produto"
WEB = PRODUTO / "web"
SINT = PRODUTO / "demo" / "sintetico"
VETORES_TESTE2 = RAIZ / "teste2" / "dados" / "vetores.npz"
SAIDA = PRODUTO / "medicoes" / "medicoes.json"
SEMEAR = PRODUTO / "demo" / "semear.py"
APP = PRODUTO / "servidor" / "app.py"
PORTA = 8793

sys.path.insert(0, str(PRODUTO / "modelo"))
sys.path.insert(0, str(PRODUTO / "servidor"))
import embed  # noqa: E402
import rank  # noqa: E402

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None


def estatisticas(xs):
    xs = np.asarray(xs, dtype=np.float64)
    return {"mediana": float(np.median(xs)), "p95": float(np.percentile(xs, 95)),
            "minimo": float(xs.min()), "maximo": float(xs.max()), "repeticoes": int(xs.size)}


def bloco(xs, unidade, como, **extra):
    e = estatisticas(xs)
    out = {"valor": round(e["mediana"], 3), "unidade": unidade, "mediana": round(e["mediana"], 3),
           "p95": round(e["p95"], 3), "minimo": round(e["minimo"], 3), "maximo": round(e["maximo"], 3),
           "repeticoes": e["repeticoes"], "como_foi_medido": como}
    out.update(extra)
    return out


def ms(f):
    t0 = time.perf_counter()
    f()
    return (time.perf_counter() - t0) * 1000.0


# ------------------------------------------------------------------ análise por foto

def medir_analise_foto(reps=3):
    fotos = sorted((SINT / "fotos").glob("*.jpg"))
    idx = np.linspace(0, len(fotos) - 1, 20).astype(int)
    escolhidas = [fotos[i] for i in idx]
    dados = [p.read_bytes() for p in escolhidas]
    t0 = time.perf_counter()
    embed.load()
    carga_s = time.perf_counter() - t0
    embed.embed_bytes(dados[0])  # aquecimento, fora da medição
    tempos = []
    for _ in range(reps):
        for d in dados:
            tempos.append(ms(lambda d=d: embed.embed_bytes(d)))
    return bloco(tempos, "ms por foto",
                 f"embed.embed_bytes sobre 20 imagens sintéticas (de 108, espaçadas), {reps} rodadas; "
                 "inclui leitura, rotação EXIF, segmentação U2Net e dois passos DINOv2 e dHash. "
                 "Uma inferência por vez (Lock). Aquecimento de 1 foto fora da medição.",
                 imagens=20, rodadas=reps, carga_dos_modelos_s=round(carga_s, 2))


# ------------------------------------------------------------------ busca

def carregar_sintetico():
    z = np.load(SINT / "vetores.npz", allow_pickle=False)
    arq = [str(a) for a in z["arq"]]
    animal = z["animal"].astype(np.float32)
    return arq, animal


def medir_busca_36(reps=200):
    arq, animal = carregar_sintetico()
    def codigo(nome):  # synthetic_dog_01_reg1.jpg -> dog_01
        return nome.replace(".jpg", "").replace("synthetic_", "").rsplit("_", 1)[0]
    pet_codigos = sorted({codigo(a) for a in arq})
    G_linhas, G_pet, queries, sp_linhas = [], [], [], []
    mapa = {c: i for i, c in enumerate(pet_codigos)}
    for i, a in enumerate(arq):
        base = a.replace(".jpg", "")
        code = codigo(a)
        pet = mapa[code]
        especie = code.split("_")[0]
        if base.endswith(("_reg1", "_reg2")):
            G_linhas.append(animal[i])
            G_pet.append(pet)
            sp_linhas.append(especie)
        elif base.endswith("_found"):
            queries.append((animal[i], especie))
    G = np.vstack(G_linhas)
    G_pet = np.asarray(G_pet)
    SP = np.asarray(sp_linhas)
    tempos = []
    for _ in range(reps // len(queries) + 1):
        for q, especie in queries:
            def busca(q=q, especie=especie):
                mask = SP == especie
                rank.top_candidates(q, G[mask], G_pet[mask], k=5)
            tempos.append(ms(busca))
    tempos = tempos[:reps]
    return bloco(tempos, "ms por busca",
                 "filtro de espécie + rank.top_candidates(k=5) sobre os vetores 'animal' das 72 fotos de cadastro "
                 "dos 36 pets (sintéticos); consulta = foto de achado de cada pet, em rodada.",
                 pets=len(pet_codigos), vetores_no_acervo=int(G.shape[0]), consultas_distintas=len(queries))


def medir_busca_3266(reps=60):
    z = np.load(VETORES_TESTE2, allow_pickle=False)
    animal = z["animal"]          # lido só para medir velocidade (teste2 não é reavaliado aqui)
    pets = z["pet"]
    _, pet_idx = np.unique(pets, return_inverse=True)
    rng = random.Random(7)
    indices = [rng.randrange(animal.shape[0]) for _ in range(reps)]
    tempos = []
    for i in indices:
        q = animal[i]
        tempos.append(ms(lambda q=q: rank.top_candidates(q, animal, pet_idx, k=5)))
    return bloco(tempos, "ms por busca",
                 "rank.top_candidates(k=5) sobre todas as 3.266 fotos de teste2/dados/vetores.npz "
                 "(vetores 'animal'); consultas sorteadas com semente 7. Arquivo lido só para medir tempo.",
                 vetores=int(animal.shape[0]), pets_distintos=int(np.unique(pets).size), consultas=reps)


def medir_busca_sintetica(n, reps):
    rng = np.random.default_rng(11)
    G = rng.standard_normal((n, 384)).astype(np.float32)
    G /= np.linalg.norm(G, axis=1, keepdims=True)
    pet_idx = np.arange(n) // 3
    qs = rng.standard_normal((reps, 384)).astype(np.float32)
    qs /= np.linalg.norm(qs, axis=1, keepdims=True)
    tempos = [ms(lambda q=q: rank.top_candidates(q, G, pet_idx, k=5)) for q in qs]
    return bloco(tempos, "ms por busca",
                 "vetores aleatórios, mede só tempo: rank.top_candidates(k=5), "
                 f"{n} vetores, pet a cada 3 fotos; {reps} consultas aleatórias.",
                 vetores=n, rotulo="vetores aleatórios, mede só tempo")


# ------------------------------------------------------------------ front e memória

def medir_front():
    arquivos = [p for p in WEB.rglob("*") if p.is_file()]
    corpo = [p for p in arquivos if p.suffix in (".html", ".css", ".js")]
    total = sum(p.stat().st_size for p in arquivos)
    corpo_b = sum(p.stat().st_size for p in corpo)
    gz = sum(len(gzip.compress(p.read_bytes(), 9)) for p in corpo)
    return {
        "valor": corpo_b, "unidade": "bytes (html + css + js de produto/web)",
        "como_foi_medido": "soma tamanho em disco; gzip nível 9 pela biblioteca padrão; sem minificação",
        "html_css_js_bytes": corpo_b, "html_css_js_gzip_bytes": gz, "todos_arquivos_web_bytes": total,
        "arquivos_html_css_js": len(corpo), "orcamento_meta_bytes": 150 * 1024,
        "dentro_do_orcamento": corpo_b <= 150 * 1024,
    }


def porta_livre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def medir_banco_e_servidor(tmp):
    banco, midia = tmp / "app.db", tmp / "media"
    e = dict(os.environ, BR_DB=str(banco), BR_MEDIA=str(midia), BR_EMBEDDER="onnx")
    e.pop("BR_NOW", None)
    r = subprocess.run([sys.executable, str(SEMEAR)], env=e, capture_output=True, text=True, timeout=120,
                       cwd=str(RAIZ))
    if r.returncode != 0:
        raise RuntimeError("semear falhou: " + r.stderr[-300:])
    con = sqlite3.connect(str(banco))
    linhas = con.execute("SELECT file_path, thumb_path, length(animal)+length(orig)+length(dh) FROM pet_photo").fetchall()
    con.close()
    n = len(linhas)
    blob = [x[2] for x in linhas]
    disco = []
    for g, t, _ in linhas:
        disco.append((midia / g).stat().st_size + (midia / t).stat().st_size)
    db_bytes = banco.stat().st_size + sum(p.stat().st_size for p in tmp.glob("app.db-*"))
    b_banco = bloco(blob, "bytes por foto (BLOBs)",
                    "length() de animal + orig + dh em cada linha de pet_photo após semear.py; "
                    "metadados de texto não entram.", fotos=n)
    b_disco = bloco(disco, "bytes por foto (JPEG grande + miniatura)",
                    "tamanho em disco dos dois arquivos de cada foto semeada (sem o banco).", fotos=n)
    b_disco["banco_arquivo_total_bytes"] = db_bytes
    b_disco["banco_por_foto_bytes"] = round(db_bytes / n, 1)
    b_disco["banco_por_foto_como"] = "arquivo app.db + WAL dividido pelo número de fotos (inclui índices e tabelas vazias)"

    # memória do processo do servidor: sobe, espera o /api/health, lê RSS
    porta = PORTA
    srv = subprocess.Popen([sys.executable, str(APP), "--port", str(porta)], env=e,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(RAIZ))
    mem_srv = None
    try:
        fim = time.time() + 90
        while time.time() < fim:
            try:
                with socket.create_connection(("127.0.0.1", porta), timeout=2) as s:
                    s.sendall(b"GET /api/health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
                    if b"200" in s.recv(200):
                        break
            except OSError:
                time.sleep(0.5)
        time.sleep(1.0)
        if psutil is not None:
            p = psutil.Process(srv.pid)
            info_mem = p.memory_info()
            pico = getattr(info_mem, "peak_wset", None)
            mem_srv = {"rss_mb": round(info_mem.rss / 2**20, 1),
                       "pico_working_set_mb": round(pico / 2**20, 1) if pico else None,
                       "como_foi_medido": "psutil.Process(PID).memory_info().rss do processo do servidor, "
                                          "1 s depois de /api/health responder, com o banco de 36 pets semeado "
                                          "e o embedder ONNX carregado.",
                       "processos": 1}
    finally:
        srv.terminate()
        try:
            srv.wait(15)
        except subprocess.TimeoutExpired:
            srv.kill()
    return b_banco, b_disco, mem_srv


def memoria_deste_script():
    if psutil is None:
        return None
    rss = psutil.Process().memory_info().rss / 2**20
    return {"valor": round(rss, 1), "unidade": "MB (RSS)",
            "como_foi_medido": "psutil RSS deste script depois de carregar os modelos ONNX e medir as fotos",
            "repeticoes": 1}


def info_computador():
    cpu = platform.processor() or "desconhecido"
    if os.name == "nt":
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "(Get-CimInstance Win32_Processor).Name"], capture_output=True, text=True, timeout=30)
            if r.stdout.strip():
                cpu = r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    info = {"processador": cpu, "nucleos_logicos": os.cpu_count(),
            "sistema": platform.platform(), "python": platform.python_version(),
            "numpy": np.__version__}
    try:
        import onnxruntime
        info["onnxruntime"] = onnxruntime.__version__
    except ImportError:
        pass
    if psutil is not None:
        info["ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
    return info


def main():
    inicio = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="br_medir_"))
    try:
        resultado = {"gerado_em": dt.datetime.now().strftime("%d/%m/%Y %H:%M"),
                     "computador": info_computador(),
                     "threads_de_trabalho": 1,
                     "observacao": "Medições sequenciais, sem outros programas de propósito. Números medidos, "
                                   "não estimados. Pets desenhados não medem acerto de busca."}
        print("analise por foto...", flush=True)
        resultado["tempo_analise_por_foto_ms"] = medir_analise_foto()
        print("busca com 36 pets...", flush=True)
        resultado["tempo_busca_36_pets_ms"] = medir_busca_36()
        print("busca com 3.266 vetores...", flush=True)
        resultado["tempo_busca_3266_vetores_ms"] = medir_busca_3266()
        for n, reps in ((1000, 50), (10000, 30), (100000, 10)):
            print(f"vetores aleatorios {n}...", flush=True)
            resultado[f"tempo_busca_vetores_aleatorios_{n}_ms"] = medir_busca_sintetica(n, reps)
        print("front, banco e memoria...", flush=True)
        resultado["tamanho_front"] = medir_front()
        b_banco, b_disco, mem_srv = medir_banco_e_servidor(tmp)
        resultado["bytes_por_foto_banco"] = b_banco
        resultado["bytes_por_foto_disco"] = b_disco
        if mem_srv:
            resultado["memoria_servidor_depois_de_semear"] = mem_srv
        resultado["memoria_deste_script"] = memoria_deste_script()
        resultado["duracao_total_s"] = round(time.time() - inicio, 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    json.loads(SAIDA.read_text(encoding="utf-8"))  # confere que é JSON válido
    print(f"OK medicoes gravadas em {SAIDA} ({resultado['duracao_total_s']} s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
