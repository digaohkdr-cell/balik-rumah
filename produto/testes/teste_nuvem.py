"""Testes do que muda no ar: cookie único, cache, cópia no bucket, exclusão, limites e corpo do pedido.

Uso: python produto/testes/teste_nuvem.py      (cerca de 30 s; bucket simulado em 127.0.0.1, sem rede)
"""
import base64
import io
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone

TESTES = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTES)
sys.path.insert(0, os.path.join(TESTES, "..", "servidor"))
import teste_servidor as T  # noqa: E402  (cliente e conferência usados também aqui)
import app  # noqa: E402
import armazem as A  # noqa: E402
import config as C  # noqa: E402
import semear  # noqa: E402
from bucket_falso import BUCKET, BucketFalso  # noqa: E402
from PIL import Image  # noqa: E402

ok = T.ok
A.ESPERAS = (0.01, 0.02, 0.03)
A.INTERVALO_BANCO = A.PAUSA_FALHA = 0
TMP = tempfile.mkdtemp(prefix="br_nuvem_t_")
SEMENTE = os.path.join(TMP, "semente")
BANCO = A.OBJETO_BANCO


def foto(i):
    im = Image.effect_noise((320, 320), 40 + i).convert("RGB")
    b = io.BytesIO()
    im.save(b, "PNG")
    return {"data_b64": base64.b64encode(b.getvalue()).decode()}


def ligar(balde=None, **env):
    e = {"BR_EMBEDDER": "fake", "BR_SEED_DIR": SEMENTE}
    if balde:
        e.update(BR_BUCKET=BUCKET, BR_GCS_ENDPOINT=balde.endereco)
    e.update(env)
    pasta = tempfile.mkdtemp(dir=TMP)
    cfg = C.carregar_config(env=e, host="127.0.0.1", porta=0, db_path=os.path.join(pasta, "app.db"),
                            media_dir=os.path.join(pasta, "media"))
    srv = app.criar_servidor(cfg)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def desligar(srv):
    srv.shutdown()
    srv.server_close()
    srv.ctx.fechar()


def cli(srv):
    return T.Cli(srv.server_address[1])


def pet(x, i=1, nome="Zyxofu"):
    x.req("POST", "/api/session", {})
    s, u, _ = x.req("POST", "/api/photos", foto(i))
    if s != 201:
        return s, u
    s, o, _ = x.req("POST", "/api/pets", {"name": nome, "species": "cat", "main_color": 1, "area": "Demo",
                                          "secret_mark": "left ear", "upload_ids": [u["upload_id"]]})
    return s, o


def achado(x, i=2):
    u = x.req("POST", "/api/photos", foto(i))[1]
    return x.req("POST", "/api/sightings", {"species": "cat", "area": "Demo", "upload_id": u["upload_id"]})[1]


def no_balde(balde, sql):
    arq = os.path.join(TMP, "conferir.db")
    with open(arq, "wb") as f:
        f.write(balde.objetos[BANCO][0])
    con = sqlite3.connect(arq)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def cookies():
    print("\nCookie único")
    srv = ligar(BR_PUBLIC_ORIGIN="https://balik.example")
    try:
        x = cli(srv)
        s, _, h = x.req("GET", "/api/visit")
        sc = h.msg.get_all("Set-Cookie")
        ok(s == 204 and len(sc) == 1 and sc[0].startswith("__session="), "visita: um cookie, __session")
        ok(all(p in sc[0] for p in ("HttpOnly", "SameSite=Lax", "Secure", "Path=/", "Max-Age=7776000")),
           "cookie: HttpOnly, SameSite=Lax, Secure e 90 dias")
        chave = x.cookies["__session"]
        # em paralelo: conta e quatro fotos, cada resposta gravando o cookie em qualquer ordem
        out = []
        fios = [threading.Thread(target=lambda: out.append(x.req("POST", "/api/session", {})))] + [
            threading.Thread(target=lambda i=i: out.append(x.req("POST", "/api/photos", foto(i)))) for i in range(4)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        ok(all(r[0] == 201 for r in out) and x.cookies["__session"] == chave, "cinco pedidos em paralelo: mesmo código")
        ups = [r[1]["upload_id"] for r in out if r[1].get("upload_id")]
        ok(x.req("GET", "/api/me")[0] == 200 and all(x.req("GET", f"/media/{u}.jpg")[0] == 200 for u in ups),
           "depois dos paralelos: a conta e as quatro fotos continuam acessíveis")
        ids = {x.req("POST", "/api/session", {})[1]["owner_id"] for _ in range(3)}
        ok(len(ids) == 1, "criar conta de novo no mesmo navegador devolve a mesma conta")
        a1, a2 = achado(x, 10), achado(x, 11)
        ok(all(x.req("GET", f"/media/{a['sighting_id']}.jpg")[0] == 200 for a in (a1, a2))
           and x.req("GET", "/api/me")[0] == 200, "dois achados seguidos: as duas fotos abertas e a conta mantida")
        ok(cli(srv).req("GET", f"/media/{a1['sighting_id']}.jpg")[0] == 403, "outro navegador não vê a foto do achado")
        for ruim in ("x", "a" * 5000, "'; DROP TABLE owner;--", "á" * 43, chave[:-1], chave + "a", chave.swapcase()):
            y = cli(srv)
            y.cookies["__session"] = ruim.encode("utf-8").decode("latin-1")
            ok(y.req("GET", "/api/me")[0] == 401, f"cookie inválido ({ruim[:12]!r}, {len(ruim)}): 401, sem erro")
        y = cli(srv)
        y.cookies["__session"] = "curto"
        y.req("POST", "/api/session", {})
        ok(len(y.cookies["__session"]) == 43, "cookie fora do formato é trocado por um código do servidor")
        dono = srv.ctx.banco.um("SELECT token_hash FROM session")["token_hash"]
        ok(chave not in dono and len(dono) == 64, "o banco guarda só o hash do código")
        srv.ctx.relogio.fixar(datetime.now(timezone.utc) + timedelta(days=31))
        ok(x.req("GET", f"/media/{a1['sighting_id']}.jpg")[0] == 403 and x.req("GET", "/api/me")[0] == 200,
           "31 dias: o acesso à foto do achado venceu, a conta não")
        srv.ctx.relogio.fixar(datetime.now(timezone.utc) + timedelta(days=91))
        s, _, h = x.req("GET", "/api/me")
        ok(s == 200 and h.getheader("Set-Cookie"), "91 dias, com uso no caminho: a conta foi renovada, e o cookie também")
        pet(x, 60)
        url = x.req("GET", "/api/pets")[1]["pets"][0]["photos"][0]
        srv.ctx.relogio.fixar(datetime.now(timezone.utc) + timedelta(days=260))
        ok(x.req("GET", "/api/me")[0] == 401, "sem uso por mais de 90 dias: a conta venceu")
        app.manutencao.limpar(srv.ctx.banco, srv.ctx.midia, srv.ctx.agora())
        ok(cli(srv).req("GET", url)[0] == 404 and srv.ctx.banco.um("SELECT COUNT(*) AS n FROM owner WHERE is_demo=0")["n"] == 0
           and srv.ctx.banco.um("SELECT COUNT(*) AS n FROM pet")["n"] == 36, "conta vencida sai com pets e fotos; os de demonstração ficam")
        ok(x.req("POST", "/api/session", {})[0] == 201 and x.req("GET", "/api/me")[0] == 200,
           "conta vencida: uma nova é criada com o mesmo código")
    finally:
        desligar(srv)


def cache():
    print("\nCache")
    srv = ligar(BR_PUBLIC_ORIGIN="https://balik.example")
    try:
        x = cli(srv)
        pet(x)
        p = x.req("GET", "/api/pets")[1]["pets"][0]
        a = achado(x)
        respostas = [x.req(*r) for r in (
            ("GET", "/api/config"), ("GET", "/api/me"), ("GET", "/api/health"), ("GET", "/api/panel"),
            ("GET", "/api/visit"), ("GET", "/api/nada"), ("GET", p["photos"][0]), ("GET", "/media/ph_naoexiste1.jpg"),
            ("GET", f"/media/{a['sighting_id']}.jpg"), ("GET", "/api/lost"), ("POST", "/api/session", {}),
            ("POST", "/api/reports", {}), ("GET", "/nao-existe.html"), ("GET", "/demo/samples.json"))]
        cs = [r[2].getheader("Cache-Control") for r in respostas]
        ok(set(cs) == {"private, no-store"}, f"api, fotos, erros e respostas com cookie: private, no-store {set(cs)}")
        est = [x.req("GET", c)[2] for c in ("/", "/found.html", "/css/base.css", "/js/api.js", "/textos.json")]
        ok(all(h.getheader("Cache-Control").startswith("public") and not h.getheader("Set-Cookie") for h in est),
           "arquivos de tela: cache público e sem cookie")
    finally:
        desligar(srv)


def bucket():
    print("\nCópia no bucket e restauração")
    b = BucketFalso()
    srv = ligar(b)
    ok(b.nomes() == [BANCO] and no_balde(b, "SELECT COUNT(*) FROM pet")[0][0] == 36,
       "bucket vazio: começa pelo banco de demonstração e já grava a cópia")
    x = cli(srv)
    s, o = pet(x)
    pid = o["pet"]["pet_id"]
    ok(s == 201 and no_balde(b, f"SELECT name FROM pet WHERE pet_id='{pid}'") == [("Zyxofu",)],
       "quando a resposta chega, o cadastro já está no bucket")
    fotos = b.nomes("media/")
    ok(len(fotos) == 2, "as duas versões da foto estão no bucket")
    demo = srv.ctx.banco.um("SELECT photo_id FROM pet_photo WHERE photo_id LIKE 'ph_demo%'")["photo_id"]
    ok(x.req("GET", f"/media/{demo}.jpg")[0] == 200 and len(b.nomes("media/")) == 2,
       "foto de demonstração vem da própria máquina, sem ocupar o bucket")
    n = len(b.pedidos)
    x.req("GET", "/api/pets"); x.req("GET", "/api/panel"); x.req("GET", "/api/config")
    ok(len(b.pedidos) == n, "pedidos que só leem não gravam nada no bucket")
    desligar(srv)

    srv = ligar(b)
    try:
        ok(x_novo(srv, x).req("GET", "/api/pets")[1]["pets"][0]["pet_id"] == pid, "máquina nova: conta e pet restaurados")
        x = x_novo(srv, x)
        url = x.req("GET", "/api/pets")[1]["pets"][0]["photos"][0]
        ok(x.req("GET", url)[0] == 200, "máquina nova: a foto volta do bucket")
        ok(srv.ctx.indice.snap.n == 73, "máquina nova: a busca inclui o pet restaurado")

        # tentativa errada da marca secreta: responde erro, mas precisa ficar guardada
        q = cli(srv)
        a = achado(q)
        cab = {"X-Finder-Token": a["finder_token"]}
        t = q.req("POST", "/api/threads", {"sighting_id": a["sighting_id"], "pet_id": a["candidates"][0]["pet_id"]},
                  cabs=cab)[1]
        srv.ctx.banco.con.execute("UPDATE pet SET owner_id=(SELECT owner_id FROM pet WHERE pet_id=?)"
                                  " WHERE pet_id=?", (pid, a["candidates"][0]["pet_id"]))
        s, c, _ = x.cod("POST", f"/api/threads/{t['thread_id']}/confirm", {"secret_mark": "errado"})
        ok(c == "MARK_MISMATCH" and no_balde(b, "SELECT MAX(mark_attempts) FROM pet")[0][0] == 1,
           "marca errada: a tentativa contada fica guardada, então reiniciar não dá novas chances")

        print("\nExclusão de ponta a ponta")
        antes = set(b.nomes("media/"))
        s, _, _ = q.req("DELETE", f"/api/sightings/{a['sighting_id']}", {}, cabs=cab)
        ok(s == 204 and len(antes - set(b.nomes("media/"))) == 2, "quem achou apaga o envio: foto some do bucket")
        ok(no_balde(b, "SELECT (SELECT COUNT(*) FROM sighting), (SELECT COUNT(*) FROM thread)")[0] == (0, 0),
           "e some do banco guardado, com a conversa")
        ok(q.req("GET", f"/media/{a['sighting_id']}.jpg")[0] == 404, "e a foto não abre mais")
        a = achado(q, 5)
        ok(q.req("DELETE", f"/api/sightings/{a['sighting_id']}", {})[0] == 403
           and x.req("DELETE", f"/api/sightings/{a['sighting_id']}", {}, cabs={"X-Finder-Token": "x" * 43})[0] == 403,
           "sem o código do achado ninguém apaga")
        q.req("DELETE", f"/api/sightings/{a['sighting_id']}", {}, cabs={"X-Finder-Token": a["finder_token"]})
        s1 = x.req("DELETE", f"/api/pets/{pid}", {})[0]
        ok(s1 == 204 and b.nomes("media/") == [], "apagar o pet: fotos somem do bucket")
        ok(b"Zyxofu" not in b.objetos[BANCO][0], "o nome apagado não fica escondido no arquivo do banco")
        pet(x, 7, "Zyxiso")
        ok(len(b.nomes("media/")) == 2, "outro pet na mesma conta")
        ok(x.req("DELETE", "/api/me", {})[0] == 204 and b.nomes("media/") == [] and b"Zyxiso" not in b.objetos[BANCO][0],
           "apagar a conta: fotos e dados somem do bucket")

        pet(x, 8, "Zyxopi")
        b.falhas += [("DELETE", "media/", 500)] * 8
        s = x.req("DELETE", "/api/me", {})[0]
        sobrou = len(b.nomes("media/"))
        x.req("GET", "/api/health")
        ok(s == 204 and sobrou == 2 and b.nomes("media/") == [],
           "bucket recusa apagar: a foto entra na fila e sai no pedido seguinte")
        b.por("media/up_orfa1234567.jpg", b"x", datetime.now(timezone.utc) - timedelta(hours=2))
        b.por("media/up_nova1234567.jpg", b"x")
        srv.ctx._ultima_faxina -= 3601
        x.req("GET", "/api/health")
        ok("media/up_orfa1234567.jpg" not in b.nomes() and b.nomes("media/") == ["media/up_nova1234567.jpg"],
           "faxina: foto que o banco não cita sai depois de 1 hora; a recente fica")
        b.objetos.pop("media/up_nova1234567.jpg")
    finally:
        desligar(srv)


def x_novo(srv, x):
    y = cli(srv)
    y.cookies = dict(x.cookies)
    return y


def falhas():
    print("\nFalhas do bucket")
    b = BucketFalso()
    srv = ligar(b)
    x = cli(srv)
    pet(x)
    desligar(srv)
    bom = b.objetos[BANCO]

    def recusa(nome, balde, **env):
        try:
            desligar(ligar(balde, **env))
            ok(False, nome)
        except (A.ErroArmazem, sqlite3.DatabaseError):
            ok(b.objetos.get(BANCO, bom) == bom, nome)

    b.falhas += [("GET", "estado/", 503)] * 4
    recusa("restauração com erro 503: não sobe e não toca na cópia boa", b)
    b.falhas += [("GET", "estado/", 403)]
    recusa("sem permissão (403): não sobe", b)
    b.falhas += [("GET", "estado/", "derruba")] * 4
    recusa("rede fora: não sobe", b)
    b.por(BANCO, bom[0][:5000])
    estragado = b.objetos[BANCO]
    try:
        desligar(ligar(b))
        ok(False, "cópia corrompida: não sobe")
    except (A.ErroArmazem, sqlite3.DatabaseError):
        ok(b.objetos[BANCO] == estragado, "cópia corrompida: não sobe nem sobrescreve")
    del b.objetos[BANCO]
    try:
        desligar(ligar(b))
        ok(False, "banco sumiu, mas há fotos: não sobe")
    except A.ErroArmazem:
        ok(BANCO not in b.objetos, "banco sumiu, mas há fotos: não sobe com banco vazio")
    b.objetos[BANCO] = bom
    try:
        desligar(ligar(b, BR_BUCKET="outro-balde"))
        ok(False, "nome de bucket errado: não sobe")
    except A.ErroArmazem:
        ok(True, "nome de bucket errado: não sobe")
    b.falhas += [("GET", "estado/", 503), ("GET", "estado/", "derruba")]
    srv = ligar(b)
    try:
        x = x_novo(srv, x)
        ok(x.req("GET", "/api/me")[0] == 200, "duas falhas passageiras: insiste e sobe com os dados")

        b.falhas += [("POST", "estado/", "perde")]
        s = x.req("POST", "/api/sponsor", {"sponsor_name": "Ana", "amount_sen": 2000, "simulate": "approved"})[0]
        ok(s == 201 and len(no_balde(b, "SELECT 1 FROM payment WHERE sponsor_name='Ana'")) == 1 and srv.ctx.banco.epoca == 0,
           "gravou mas a resposta se perdeu: reconhece a própria gravação, sem repetir")
        pid = x.req("GET", "/api/pets")[1]["pets"][0]["pet_id"]
        b.falhas += [("POST", "estado/", 503)] * 4
        s, c, _ = x.cod("POST", f"/api/pets/{pid}/lost", {})
        ok(s == 503 and c == "SAVE_FAILED", "bucket fora do ar: responde SAVE_FAILED, não finge que guardou")
        ok(x.req("GET", "/api/pets")[0] == 200 and no_balde(b, f"SELECT status FROM pet WHERE pet_id='{pid}'") == [("lost",)],
           "bucket voltou: o pedido seguinte grava o que faltava")
        b.falhas += [("POST", "media/", 503)] * 4
        ok(x.cod("POST", "/api/photos", foto(20))[1] == "SAVE_FAILED", "foto não gravada: SAVE_FAILED")
    finally:
        desligar(srv)


def duas_maquinas():
    print("\nDuas máquinas ao mesmo tempo")
    b = BucketFalso()
    velha = ligar(b)
    nova = ligar(b)
    try:
        x, y = cli(velha), cli(nova)
        ok(pet(x, 1, "Velha")[0] == 201, "a antiga grava")
        ok(pet(y, 2, "Nova")[0] == 201, "a nova grava em cima de dados que não tinha: recarrega e refaz sozinha")
        ok({r[0] for r in no_balde(b, "SELECT name FROM pet WHERE is_demo=0")} == {"Velha", "Nova"},
           "nenhum dos dois cadastros se perdeu")
        ok(nova.ctx.indice.snap.n == 74, "a busca da nova inclui o cadastro feito na antiga")
        ok(x.req("DELETE", "/api/me", {})[0] == 204, "a antiga apaga uma conta")
        ok(pet(cli(nova), 3, "Terceira")[0] == 201, "a nova grava de novo")
        ok({r[0] for r in no_balde(b, "SELECT name FROM pet WHERE is_demo=0")} == {"Nova", "Terceira"}
           and len(b.nomes("media/")) == 4, "a conta apagada não ressuscita, nem as fotos")
        for n in b.nomes("media/"):       # fotos com mais de uma hora, e a antiga com o banco atrasado
            b.objetos[n] = b.objetos[n][:2] + (datetime.now(timezone.utc) - timedelta(hours=3),)
        ok(velha.ctx.armazem.apagar_orfas() == 0 and len(b.nomes("media/")) == 4,
           "faxina da máquina atrasada não apaga foto que ela desconhece")
        res = []

        def cria(srv, i):
            z = cli(srv)
            res.append((pet(z, 30 + i, f"P{i}")[0], f"P{i}"))
        fios = [threading.Thread(target=cria, args=((velha, nova)[i % 2], i)) for i in range(8)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        guardados = [r[0] for r in no_balde(b, "SELECT name FROM pet WHERE is_demo=0")]
        certos = [n for s, n in res if s == 201]
        ok(all(guardados.count(n) == 1 for n in certos),
           f"8 cadastros disputados entre as duas: cada 201 está guardado uma vez ({len(certos)} de 8 aceitos)")
    finally:
        desligar(velha)
        desligar(nova)


def simultaneos():
    print("\nMuitos pedidos em uma máquina, com rede de 50 ms")
    b = BucketFalso()
    srv = ligar(b)
    b.atraso = 0.05
    try:
        res = []
        fios = [threading.Thread(target=lambda i=i: res.append(pet(cli(srv), 40 + i, f"Zyx{i}")[0])) for i in range(9)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        ok(res == [201] * 9 and no_balde(b, "SELECT COUNT(*) FROM pet WHERE name LIKE 'Zyx%'")[0][0] == 9,
           "9 cadastros ao mesmo tempo: todos aceitos e guardados")
        g = sum(1 for m, c in b.pedidos if m == "POST" and "/upload/" in c)
        ok(srv.ctx.banco.versao > len(srv.ctx.armazem.tempos), f"gravações agrupadas: {srv.ctx.banco.versao} mudanças"
           f" em {len(srv.ctx.armazem.tempos)} gravações do banco ({g} envios no total)")
    finally:
        desligar(srv)


def limites():
    print("\nLimites, posição do IP e medição")
    srv = ligar(BR_TRUST_PROXY="1", BR_XFF_POSITION="2", BR_DIAG_KEY="k" * 30)
    try:
        x = cli(srv)
        base = {"sponsor_name": "Ana", "amount_sen": 2000, "simulate": "approved"}

        def manda(xff):
            return x.req("POST", "/api/sponsor", base, cabs={"X-Forwarded-For": xff})[0]
        r = [manda("9.9.9.9, 1.1.1.1, 10.0.0.1") for _ in range(3)]
        ok(r == [201] * 3 and manda("8.8.8.8, 1.1.1.1, 10.0.0.2") == 429, "posição 2 do fim: o limite segue o visitante")
        ok(manda("1.1.1.2, 10.0.0.1") == 201, "outro visitante pelo mesmo proxy tem cota própria")
        r = [manda(f"2001:db8:1:2::{i}, 10.0.0.1") for i in range(1, 5)]
        ok(r == [201, 201, 201, 429], "IPv6: a rede /64 conta como um visitante")
        ok(manda("lixo<script>, 10.0.0.1") == 201, "endereço inválido não quebra")
        s, o, h = x.req("GET", "/api/diag/xff", cabs={
            "X-Diag-Key": "k" * 30, "X-Diag-My-IP": "1.2.3.4", "X-Forwarded-For": "203.0.113.77, 1.2.3.4, 10.0.0.1"})
        ok(s == 200 and [p["is_you"] for p in o["positions"]] == [False, True, False]
           and o["positions"][2]["is_forged_test"] and "1.2.3.4" not in json.dumps(o),
           "medição: aponta a posição do visitante e a do endereço inventado, sem devolver endereço")
        ok(x.req("GET", "/api/diag/xff")[0] == 404 and x.req("GET", "/api/diag/xff", cabs={"X-Diag-Key": "é"})[0] == 404,
           "medição sem a chave: 404")
        for i in range(30):
            cli(srv).req("POST", "/api/photos", {}, cabs={"X-Forwarded-For": f"6.6.6.{i}, 10.0.0.1"})
        ok(srv.ctx.banco.um("SELECT COUNT(*) AS n FROM rate_event WHERE action='ok_envio'")["n"] == 0,
           "pedidos vazios não gastam o teto geral")
        e, C.ESCRITAS_HORA = C.ESCRITAS_HORA, 12
        y = cli(srv)
        r = [y.req("POST", "/api/subscription", {}, cabs={"X-Forwarded-For": "5.5.5.5, 10.0.0.1"})[0] for _ in range(14)]
        C.ESCRITAS_HORA = e
        ok(r == [401] * 12 + [429] * 2, "mudanças demais do mesmo visitante: 429, em qualquer rota")
        teto, C.TETOS_HORA["sessao"] = C.TETOS_HORA["sessao"], 5
        r = [cli(srv).cod("POST", "/api/session", {}, {"X-Forwarded-For": f"7.7.7.{i}, 10.0.0.1"}) for i in range(6)]
        C.TETOS_HORA["sessao"] = teto
        ok([q[0] for q in r] == [201] * 5 + [503] and r[5][1] == "DEMO_BUSY",
           "endereços inventados não passam do teto geral por hora")
    finally:
        desligar(srv)
    srv = ligar()
    try:
        ok(cli(srv).req("GET", "/api/diag/xff", cabs={"X-Diag-Key": ""})[0] == 404, "sem BR_DIAG_KEY a medição não existe")
    finally:
        desligar(srv)


def corpos():
    print("\nCorpo do pedido e fotos hostis")
    srv = ligar()
    prazo, espera = C.PRAZO_CORPO_S, C.ESPERA_VAGA_S
    try:
        x = cli(srv)
        ok(x.cod("POST", "/api/session", bruto_grande())[0] == 413, "corpo grande fora do envio de foto: 413")
        ok(x.req("POST", "/api/session", bruto=b'{"a":' + b"[" * 30000)[0] == 400, "JSON aninhado demais: 400")
        b = io.BytesIO()
        Image.new("1", (12000, 12000)).save(b, "PNG")
        s, c, _ = x.cod("POST", "/api/photos", {"data_b64": base64.b64encode(b.getvalue()).decode()})
        ok(s == 413 and c == "TOO_LARGE", f"imagem de {len(b.getvalue()) // 1024} KB que abriria 144 milhões de pixels: 413")
        for f in ("TIFF", "PPM", "ICO"):
            b = io.BytesIO()
            Image.new("RGB", (64, 64)).save(b, f)
            ok(x.cod("POST", "/api/photos", {"data_b64": base64.b64encode(b.getvalue()).decode()})[1] == "BAD_FILE",
               f"formato {f}: recusado")
        b = io.BytesIO()
        Image.new("L", (900, 900), 128).save(b, "JPEG", progressive=True)
        d = b.getvalue()
        ini = d.rfind(b"\xff\xda")
        d = d[:-2] + d[ini:-2] * 200 + b"\xff\xd9"
        ok(x.cod("POST", "/api/photos", {"data_b64": base64.b64encode(d).decode()})[1] == "BAD_FILE",
           f"JPEG de {len(d) // 1024} KB com 200 varreduras a mais: recusado sem abrir")
        b = io.BytesIO()
        Image.effect_noise((900, 900), 50).convert("RGB").save(b, "JPEG", progressive=True, comment=b"SEGREDOCOM")
        s, u, _ = x.req("POST", "/api/photos", {"data_b64": base64.b64encode(b.getvalue()).decode()})
        ok(s == 201 and "SEGREDOCOM" not in (x.req("GET", u["thumb_url"]), T.CORPOS[-1])[1],
           "JPEG progressivo comum: aceito, e o comentário do arquivo não sai na foto")
        video = os.urandom(2000) + b"\xff\xda\x00\x02" * 500
        ok(x.req("POST", "/api/photos", {"data_b64": base64.b64encode(b.getvalue() + video).decode()})[0] == 201,
           "foto de celular com vídeo grudado no fim: aceita")
        s = x.req("POST", "/api/session", bruto=b'{"area":"\\ud800"}')[0]
        ok(s == 400, "texto que não existe em Unicode: 400, não 500")
        s, _, h = x.req("HEAD", "/found.html")
        ok(s == 200 and T.CORPOS[-1] == "", "HEAD: 200 sem corpo")
        s, _, h = x.req("TRACE", "/")
        ok(s == 501 and h.getheader("Cache-Control") == "private, no-store", "método estranho: 501 sem cache")
        C.PRAZO_CORPO_S, C.ESPERA_VAGA_S = 1.5, 0.3
        porta = srv.server_address[1]

        def aberto(caminho, n):
            s = socket.create_connection(("127.0.0.1", porta))
            s.sendall((f"POST {caminho} HTTP/1.1\r\nHost: 127.0.0.1:{porta}\r\nOrigin: http://127.0.0.1:{porta}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {n}\r\n\r\n{{").encode())
            return s
        base = threading.active_count()
        lentos = [aberto("/api/photos", 9000) for _ in range(5)] + [aberto("/api/session", 10**9) for _ in range(5)]
        time.sleep(0.3)
        presas = threading.active_count() - base
        ok(x.req("POST", "/api/photos", foto(1))[0] == 201, "dez envios a conta-gotas abertos: a foto de outra pessoa entra")
        for _ in range(16):
            time.sleep(0.2)
            for s in lentos:
                try:
                    s.sendall(b" ")
                except OSError:
                    pass
        ok(presas >= 10 and threading.active_count() <= base, f"em 3 s o servidor larga as {presas} conexões lentas")
        [s.close() for s in lentos]
    finally:
        C.PRAZO_CORPO_S, C.ESPERA_VAGA_S = prazo, espera
        desligar(srv)


def bruto_grande():
    return {"area": "x" * 70000}


def painel_mes():
    print("\nPainel na virada do mês e abuso de assinatura")
    srv = ligar(BR_NOW=(datetime.now(timezone.utc) + timedelta(days=62)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    try:
        o = cli(srv).req("GET", "/api/panel")[1]
        ok(o["gross_sen"] == 23000 and o["includes_seeded"], "dois meses depois, o painel de demonstração não fica zerado")
        x = cli(srv)
        x.req("POST", "/api/session", {})
        for i in range(5):
            x.req("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve", "wall_name": "Ana"})
            x.req("DELETE", "/api/subscription", {})
        ok(len(x.req("GET", "/api/my-payments")[1]["payments"]) == 1, "assinar e cancelar cinco vezes no mês: um pagamento só")
        for ruim in ("ligue 012 345 6789", "veja golpe.com/x", "http://a"):
            ok(x.cod("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve",
                                                   "tribute": ruim})[1] == "CONTACT_DETAILS", f"dedicatória pública recusada: {ruim}")
        ok(x.req("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve",
                                               "tribute": "For Mr. Tan, thank you."})[0] == 201, "dedicatória comum aceita")
        n = srv.ctx.banco.um("SELECT COUNT(*) AS n FROM payment")["n"]
        app.manutencao.limpar(srv.ctx.banco, srv.ctx.midia, srv.ctx.agora())
        ok(srv.ctx.banco.um("SELECT COUNT(*) AS n FROM payment")["n"] == n, "repetir a limpeza não duplica pagamentos")
    finally:
        desligar(srv)


def main():
    t0 = time.time()
    try:
        semear.semear(C.carregar_config(env={}, db_path=os.path.join(SEMENTE, "app.db"),
                                        media_dir=os.path.join(SEMENTE, "media")))
        for f in (cookies, cache, bucket, falhas, duas_maquinas, simultaneos, limites, corpos, painel_mes):
            f()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\ntempo: {time.time() - t0:.0f} s")
    if T.FALHAS:
        print(f"FALHAS: {len(T.FALHAS)}")
        [print(" - " + f) for f in T.FALHAS]
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
