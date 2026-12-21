"""Testes do servidor (PLANO_CONSTRUCAO.md, T4). Sobe o servidor em porta livre, com BR_EMBEDDER=fake,
banco e mídia temporários, semeadura real e relógio fixo. Imprime OK ou a lista de falhas.

Uso: python produto/servidor/teste_servidor.py
"""
import base64
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone

SERVIDOR = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.normpath(os.path.join(SERVIDOR, "..", "demo"))
sys.path.insert(0, SERVIDOR)
sys.path.insert(0, DEMO)
import config as C  # noqa: E402
from PIL import Image  # noqa: E402
import app  # noqa: E402
import manutencao  # noqa: E402
import pagamentos  # noqa: E402
import semear  # noqa: E402

FALHAS = []
CORPOS = []   # respostas JSON e textos brutos, para varredura de vazamento
PROIBIDAS = {"score", "animal", "orig", "dh", "secret_hash", "secret_salt", "secret_iters", "finder_token_hash",
             "file_path", "thumb_path", "ip", "candidates_json", "mark_attempts", "mark_locked_until", "contact"}
FOTOS = os.path.join(C.SINTETICO_DIR, "fotos")
SENHA_A1 = "Old Tin"   # normaliza para "old tin"


def ok(cond, nome):
    if cond:
        print("  ok    " + nome)
    else:
        FALHAS.append(nome)
        print("  FALHA " + nome)


def foto(nome):
    with open(os.path.join(FOTOS, nome), "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


class Cli:
    def __init__(self, porta):
        self.porta = porta
        self.cookies = {}

    def req(self, metodo, caminho, corpo=None, cabs=None, origem=True, bruto=None, ctype="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=120)
        h = {"Host": f"127.0.0.1:{self.porta}"}
        if origem and metodo != "GET":
            h["Origin"] = f"http://127.0.0.1:{self.porta}"
        if metodo != "GET":
            h["Content-Type"] = ctype
        if self.cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if cabs:
            h.update(cabs)
        if bruto is not None:
            dados = bruto
        elif metodo != "GET":
            dados = json.dumps(corpo if corpo is not None else {}).encode("utf-8")
        else:
            dados = None
        if dados is not None:
            h["Content-Length"] = str(len(dados))
        conn.request(metodo, caminho, body=dados, headers=h)
        resp = conn.getresponse()
        for ck in resp.msg.get_all("Set-Cookie") or []:
            nome, valor = ck.split(";", 1)[0].split("=", 1)
            self.cookies[nome] = valor
        raw = resp.read()
        status = resp.status
        cabecalhos = resp
        conn.close()
        try:
            obj = json.loads(raw.decode("utf-8")) if raw and "json" in (cabecalhos.getheader("Content-Type") or "") else None
        except ValueError:
            obj = None
        CORPOS.append(raw.decode("utf-8", "replace"))
        return status, obj, cabecalhos

    def cod(self, metodo, caminho, corpo=None, cabs=None):
        s, o, _ = self.req(metodo, caminho, corpo, cabs)
        return s, ((o or {}).get("error") or {}).get("code"), o


def vazamento(obj, caminho=""):
    achados = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in PROIBIDAS:
                achados.append(caminho + "." + k)
            achados += vazamento(v, caminho + "." + k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            achados += vazamento(v, f"{caminho}[{i}]")
    return achados



def subir(extra, semeia=False):
    """Servidor próprio, com banco e mídia temporários e relógio fixo. Devolve (servidor, pasta temporária)."""
    tmp = tempfile.mkdtemp(prefix="br_t4b_")
    env = {"BR_EMBEDDER": "fake", "BR_NOW": "2026-12-21T12:00:00Z"}
    env.update(extra)
    cfg = C.carregar_config(env=env, host="127.0.0.1", porta=0,
                            db_path=os.path.join(tmp, "app.db"), media_dir=os.path.join(tmp, "media"))
    if semeia:
        semear.semear(cfg)
    srv = app.criar_servidor(cfg)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, tmp


def encerrar(srv, tmp):
    srv.shutdown()
    srv.server_close()
    srv.ctx.pool.shutdown(wait=False)
    srv.ctx.banco.fechar()
    shutil.rmtree(tmp, ignore_errors=True)


def avancar_srv(srv, horas=0, dias=0):
    srv.ctx.relogio.fixar(srv.ctx.agora() + timedelta(hours=horas, days=dias))


def testes_patrocinio_e_pagamentos():
    print("\nPatrocínio avulso (POST /api/sponsor), sem conta, e meus pagamentos")
    srv, tmp = subir({}, semeia=True)
    try:
        porta = srv.server_address[1]
        cli = Cli(porta)
        NOME = "Nome Secreto Teste"
        base = {"sponsor_name": NOME, "amount_sen": 8000, "simulate": "approved"}

        def com(**kw):
            d = dict(base); d.update(kw); return d

        s, c, _ = cli.cod("POST", "/api/sponsor", com(sponsor_name=""))
        ok(s == 422 and c == "INVALID", "patrocínio: nome vazio é INVALID")
        ok(cli.cod("POST", "/api/sponsor", com(sponsor_name="x" * 41))[0] == 422, "patrocínio: nome de 41 caracteres é 422")
        s, c, _ = cli.cod("POST", "/api/sponsor", com(sponsor_name="fone 1234567"))
        ok(s == 422 and c == "CONTACT_DETAILS", "patrocínio: nome com 7 dígitos é CONTACT_DETAILS")
        s, c, _ = cli.cod("POST", "/api/sponsor", com(sponsor_name="Ana\u0000"))
        ok(s == 422 and c == "INVALID", "patrocínio: caractere de controle é recusado")
        s, c, _ = cli.cod("POST", "/api/sponsor", com(amount_sen=1000))
        ok(s == 422 and c == "INVALID", "patrocínio: valor fora de 2000, 8000, 20000 é recusado")
        ok(cli.cod("POST", "/api/sponsor", com(amount_sen="8000"))[0] == 422, "patrocínio: valor como texto é 422")
        ok(cli.cod("POST", "/api/sponsor", com(amount_sen=True))[0] == 422, "patrocínio: valor booleano é 422")
        ok(cli.cod("POST", "/api/sponsor", com(simulate="approve"))[0] == 422,
           "patrocínio: simulate com o valor da assinatura (approve) é 422; o contrato usa approved")

        s, o, _ = cli.req("POST", "/api/sponsor", com())
        ok(s == 201 and set(o["payment"]) == {"amount_sen", "fee_sen", "sponsor_name", "simulated"},
           "patrocínio aprovado: 201 com exatamente amount, fee, nome e simulated")
        ok(o["payment"]["fee_sen"] == 0 and o["payment"]["simulated"] is True and o["payment"]["amount_sen"] == 8000,
           "patrocínio: sem taxa (regra do semeado) e marcado como simulado")
        ok(not cli.cookies and cli.req("GET", "/api/me")[0] == 401, "patrocínio não cria conta nem sessão")
        s, c, o = cli.cod("POST", "/api/sponsor", com(amount_sen=2000, simulate="declined"))
        ok(s == 402 and c == "PAYMENT_DECLINED" and o["error"]["detail"]["payment_id"].startswith("pay_"),
           "patrocínio recusado: 402 PAYMENT_DECLINED com payment_id, igual à assinatura")
        s, o, _ = cli.req("POST", "/api/sponsor", com(amount_sen=20000))
        ok(s == 201, "terceira tentativa do dia: aprovada")
        s, c, o = cli.cod("POST", "/api/sponsor", com(amount_sen=2000))
        ok(s == 429 and c == "RATE_LIMIT" and o["error"]["detail"]["action"] == "patrocinio"
           and 1 <= o["error"]["detail"]["retry_after_s"] <= 86400,
           "quarta tentativa no mesmo dia por IP: 429 RATE_LIMIT")
        ok(cli.cod("POST", "/api/sponsor", com(sponsor_name=""))[1] == "INVALID",
           "validação vem antes do limite (422, não 429)")

        s, o, _ = cli.req("GET", "/api/panel?month=2026-12")
        ok(s == 200 and o["gross_sen"] == 51000 and o["sponsor_sen"] == 36000 and o["fees_sen"] == 2025,
           "painel: patrocínio entra no bruto (15.000 de assinaturas + 36.000 de patrocínio) e não paga taxa")
        ok(o["to_shelters_sen"] == 46975 and sum(x["amount_sen"] for x in o["shelters"]) == 46975
           and o["operator_covers_sen"] == 0,
           "painel: repasse de 469,75 soma por abrigo; hospedagem sai do patrocínio")
        ok(NOME not in json.dumps(o, ensure_ascii=False), "painel: o nome digitado não aparece")

        avancar_srv(srv, dias=1)
        s, o, _ = cli.req("POST", "/api/sponsor", com(amount_sen=2000))
        ok(s == 201, "no dia seguinte o limite volta a valer, e a tentativa é aceita")
        xff_a = {"X-Forwarded-For": "10.0.0.1"}
        xff_b = {"X-Forwarded-For": "10.0.0.2"}
        ok(cli.req("POST", "/api/sponsor", com(), cabs=xff_a)[0] == 201, "sem BR_TRUST_PROXY: X-Forwarded-For ignorado (2ª)")
        ok(cli.req("POST", "/api/sponsor", com(), cabs=xff_b)[0] == 201, "sem BR_TRUST_PROXY: X-Forwarded-For ignorado (3ª)")
        ok(cli.cod("POST", "/api/sponsor", com(), {"X-Forwarded-For": "10.0.0.3"})[0] == 429,
           "sem BR_TRUST_PROXY: outro X-Forwarded-For não dá nova cota")
        avancar_srv(srv, dias=-1)

        # Meus pagamentos
        s, c, _ = Cli(porta).cod("GET", "/api/my-payments")
        ok(s == 401 and c == "UNAUTHORIZED", "meus pagamentos sem conta: 401")
        dono = Cli(porta)
        dono.req("POST", "/api/session", {})
        dono_id = dono.req("GET", "/api/me")[1]["owner_id"]
        s, o, _ = dono.req("GET", "/api/my-payments")
        ok(s == 200 and o["payments"] == [], "meus pagamentos: conta nova, lista vazia")
        ok(dono.cod("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "decline"})[0] == 402,
           "dono recusado uma vez")
        avancar_srv(srv, horas=1)
        s, o, _ = dono.req("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve"})
        ok(s == 201, "dono aprovado depois")
        s, o, _ = dono.req("GET", "/api/my-payments")
        pg = o["payments"]
        ok(s == 200 and len(pg) == 2 and pg[0]["status"] == "approved" and pg[1]["status"] == "declined",
           "meus pagamentos: mais recente primeiro (aprovado, depois recusado)")
        ok(set(pg[0]) == {"paid_at", "shelter_name", "amount_sen", "fee_sen", "net_sen", "status"},
           "meus pagamentos: só os campos do contrato")
        ok(pg[0]["amount_sen"] == 1000 and pg[0]["fee_sen"] == 135 and pg[0]["net_sen"] == 865
           and pg[0]["shelter_name"] == "Demo Shelter A", "meus pagamentos: aprovado com taxa e líquido 8,65")
        ok(pg[1]["net_sen"] == 0 and pg[1]["fee_sen"] == 0, "meus pagamentos: recusado tem líquido zero")
        ok(pg[0]["paid_at"] > pg[1]["paid_at"], "meus pagamentos: data em ordem decrescente")
        ok(vazamento(o) == [], "meus pagamentos: sem campos proibidos")
        outro = Cli(porta)
        outro.req("POST", "/api/session", {})
        ok(outro.req("GET", "/api/my-payments")[1]["payments"] == [],
           "meus pagamentos: outro dono não vê os pagamentos deste (nem o patrocínio avulso)")
        ok(srv.ctx.banco.um("SELECT COUNT(*) AS n FROM payment WHERE kind='sponsor'")["n"] >= 3,
           "patrocínio avulso existe no banco e não aparece em conta de dono")
        ins = srv.ctx.banco
        with ins.tx() as c2:
            for i in range(30):
                c2.execute("INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name,"
                           " amount_sen, fee_sen, status, month, created_at, seeded)"
                           " VALUES (?,1,'subscription',?,'demo_shelter_b',NULL,1000,135,'approved','2026-12',?,0)",
                           (f"pay_teste_{i:02d}", dono_id, f"2026-12-20T10:{i:02d}:00Z"))
        s, o, _ = dono.req("GET", "/api/my-payments")
        ok(s == 200 and len(o["payments"]) == 24, "meus pagamentos: no máximo 24 itens")
        ok(o["payments"][0]["status"] == "approved" and o["payments"][1]["status"] == "declined",
           "meus pagamentos: com 24 itens, os mais recentes continuam no topo")
    finally:
        encerrar(srv, tmp)


def testes_origem_publica_e_proxy():
    print("\nHospedagem: origem pública https, cookie Secure, IP atrás de proxy")
    srv, tmp = subir({"BR_PUBLIC_ORIGIN": "https://balik.example", "BR_TRUST_PROXY": "1"})
    try:
        porta = srv.server_address[1]
        cli = Cli(porta)
        s, o, h = cli.req("POST", "/api/session", {}, cabs={"Origin": "https://balik.example"})
        ok(s == 201, "origem pública https aceita na checagem de Origin")
        sc = h.getheader("Set-Cookie") or ""
        ok("Secure" in sc and "HttpOnly" in sc and "SameSite=Lax" in sc,
           "com origem https: cookie de sessão com Secure")
        ok(cli.req("POST", "/api/session", {}, cabs={"Origin": "http://balik.example"})[0] == 403,
           "origem http de domínio público: 403")
        ok(cli.req("POST", "/api/session", {}, cabs={"Origin": "https://evil.example"})[0] == 403,
           "origem de outro site: 403")
        ok(cli.req("POST", "/api/session", {})[0] == 201, "origem local (127.0.0.1) continua aceita")
        base = {"sponsor_name": "Nome Proxy", "amount_sen": 2000, "simulate": "approved"}
        for _ in range(3):
            ok(cli.req("POST", "/api/sponsor", base, cabs={"X-Forwarded-For": "198.51.100.1, 203.0.113.9"})[0] == 201,
               "proxy: três tentativas pelo último IP da lista")
        ok(cli.cod("POST", "/api/sponsor", base, {"X-Forwarded-For": "198.51.100.2, 203.0.113.9"})[0] == 429,
           "proxy: quarta tentativa do mesmo último IP é 429, mesmo com o primeiro IP trocado")
        ok(cli.req("POST", "/api/sponsor", base, cabs={"X-Forwarded-For": "203.0.113.9, 203.0.113.10"})[0] == 201,
           "proxy: o último IP (203.0.113.10) tem cota própria, o primeiro não conta")
    finally:
        encerrar(srv, tmp)


def testes_cookie_sem_https():
    print("\nCookie sem https")
    srv, tmp = subir({})
    try:
        cli = Cli(srv.server_address[1])
        s, o, h = cli.req("POST", "/api/session", {})
        sc = h.getheader("Set-Cookie") or ""
        ok(s == 201 and "Secure" not in sc and "HttpOnly" in sc, "origem http: cookie sem Secure")
    finally:
        encerrar(srv, tmp)


def testes_configuracao():
    print("\nConfiguração: porta, host, origem pública")
    ok(C.carregar_config(env={}).porta == 8787 and C.carregar_config(env={}).host == "127.0.0.1",
       "padrão: 127.0.0.1 e porta 8787")
    ok(C.carregar_config(env={"BR_HOST": "0.0.0.0", "PORT": "9001"}).host == "0.0.0.0"
       and C.carregar_config(env={"BR_HOST": "0.0.0.0", "PORT": "9001"}).porta == 9001,
       "0.0.0.0 só com BR_HOST explícito, porta por PORT")
    ok(C.carregar_config(env={"PORT": "9003", "BR_PORT": "9004"}).porta == 9003, "PORT tem precedência sobre BR_PORT")
    ok(C.carregar_config(env={"BR_PORT": "9002"}).porta == 9002, "BR_PORT ainda funciona sem PORT")
    ok(C.carregar_config(env={"PORT": "9005"}).host == "127.0.0.1", "PORT sozinho não abre a rede")
    cfg = C.carregar_config(env={"BR_PUBLIC_ORIGIN": "https://Balik.Example/", "BR_TRUST_PROXY": "1"})
    ok(cfg.origem_publica == "https://balik.example" and cfg.cookie_seguro and cfg.confiar_proxy,
       "origem pública normalizada, cookie seguro e proxy confiável")
    cfg2 = C.carregar_config(env={"BR_PUBLIC_ORIGIN": "http://ex.example:80"})
    ok(cfg2.origem_publica == "http://ex.example" and not cfg2.cookie_seguro, "origem http: sem cookie seguro")
    ok(C.carregar_config(env={"BR_TRUST_PROXY": "sim"}).confiar_proxy is False, "BR_TRUST_PROXY só vale com 1")
    for ruim in ("https://x.example/caminho", "ftp://x.example", "https://x.example?a=1", "https://", "x.example"):
        try:
            C.carregar_config(env={"BR_PUBLIC_ORIGIN": ruim})
            ok(False, f"origem inválida recusada: {ruim}")
        except ValueError:
            ok(True, f"origem inválida recusada: {ruim}")

def main():
    tmp = tempfile.mkdtemp(prefix="br_t4_")
    cfg = C.carregar_config(
        env={"BR_EMBEDDER": "fake", "BR_NOW": "2026-12-21T12:00:00Z"},
        host="127.0.0.1", porta=0,
        db_path=os.path.join(tmp, "app.db"), media_dir=os.path.join(tmp, "media"))
    srv = None
    try:
        print("Semeadura (cenário base)")
        resumo = semear.semear(cfg)
        ok(resumo.get("pets") == 36 and resumo.get("fotos_pet") == 72, "semeadura: 36 pets, 72 fotos de cadastro")
        srv = app.criar_servidor(cfg)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        porta = srv.server_address[1]
        ctx = srv.ctx

        def avancar(horas=0, dias=0):
            ctx.relogio.fixar(ctx.agora() + timedelta(hours=horas, days=dias))

        cli = Cli(porta)

        print("\nBásico e entrada")
        s, o, h = cli.req("GET", "/api/health")
        ok(s == 200 and o["ok"] and o["frozen_ok"] and o["model_id"] == C.MODEL_ID, "health: ok, hash congelado conferido")
        s, o, h = cli.req("GET", "/api/config")
        ok(s == 200 and len(o["shelters"]) == 3, "config: 3 abrigos de demonstração")
        s, o, h = cli.req("GET", "/css/base.css")
        ok(s == 200 and "default-src 'self'" in h.getheader("Content-Security-Policy", "")
           and h.getheader("X-Content-Type-Options") == "nosniff"
           and h.getheader("Referrer-Policy") == "no-referrer", "estáticos: CSP, nosniff e Referrer-Policy")
        s, code, _ = cli.cod("GET", "/api/nope")
        ok(s == 404 and code == "NOT_FOUND", "rota desconhecida: 404 JSON")
        s, o, _ = cli.req("GET", "/css/../../servidor/app.py")
        ok(s == 404, "travessia em estáticos: 404")
        s, o, _ = cli.req("GET", "/demo/samples/..%2F..%2Fapp.py")
        ok(s == 404, "travessia em amostras: 404")
        s, o, _ = cli.req("GET", "/demo/samples.json")
        ok(s == 200 and len(o["samples"]) == 36 and all("found" in x["file"] for x in o["samples"]),
           "amostras: 36 imagens só de achado")
        s, code, _ = cli.cod("POST", "/api/session", {})
        ok(s == 201, "sessão com Origin")
        s2, o2, _ = Cli(porta).req("POST", "/api/session", {}, origem=False)
        ok(s2 == 403 and o2["error"]["code"] == "FORBIDDEN_ORIGIN", "POST sem Origin: 403")
        s3, _, _ = cli.req("POST", "/api/session", {}, origem=True, bruto=b"{}", ctype="text/plain")
        ok(s3 == 415, "POST com texto simples: 415")
        s5, _, _ = cli.req("POST", "/api/session", origem=True, bruto=b"{nao json")
        ok(s5 == 400, "JSON inválido: 400")
        import http.client as hc
        conn = hc.HTTPConnection("127.0.0.1", porta, timeout=20)
        conn.putrequest("POST", "/api/photos")
        conn.putheader("Host", f"127.0.0.1:{porta}")
        conn.putheader("Origin", f"http://127.0.0.1:{porta}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(17 * 1024 * 1024))
        conn.endheaders()
        r413 = conn.getresponse()
        r413.read()
        conn.close()
        ok(r413.status == 413, "corpo de 17 MB: 413 antes de ler")
        s, code, _ = cli.cod("GET", "/api/session")
        ok(s == 405, "método errado em rota conhecida: 405")

        print("\nDono A: cadastro e limites")
        avancar(horas=2)
        s, o, h = cli.req("POST", "/api/session", {"area": None})
        ok(s == 201 and set(cli.cookies) == {"__session"}, "sessão anônima criada, com um único cookie: __session")
        set_cookie = h.getheader("Set-Cookie") or ""
        ok("HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie, "cookie HttpOnly e SameSite=Lax")
        dono_a = o["owner_id"]
        cookie_a = dict(cli.cookies)
        s, o, _ = cli.req("GET", "/api/me")
        ok(s == 200 and o["owner_id"] == dono_a and o["pets"] == [], "me: conta sem pets")
        s, c, _ = cli.cod("POST", "/api/photos", {"data_b64": "AAAA"})
        ok(s == 422 and c == "BAD_FILE", "arquivo que não é imagem: BAD_FILE")
        s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        ok(s == 201 and o["upload_id"].startswith("up_"), "foto de busca enviada: upload_id")
        up_teste = o["upload_id"]
        # A1: mesma foto do achado de dog_01. Com o embedder de teste, mesmos bytes dão o mesmo vetor.
        s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        up_a1 = o["upload_id"]
        s, o, _ = cli.req("POST", "/api/pets", {"name": "Nutmeg", "species": "dog", "main_color": 4,
                                                "area": "Demo District North", "secret_mark": SENHA_A1,
                                                "upload_ids": [up_a1]})
        ok(s == 201 and o["pet"]["status"] == "home" and o["pet"]["name"] == "Nutmeg", "cadastro: pet A1 criado")
        pet_a1 = o["pet"]["pet_id"]
        ok(vazamento(o) == [], "cadastro: resposta sem campos proibidos")
        s, c, _ = cli.cod("POST", "/api/pets", {"species": "dog", "main_color": 1, "area": "Demo 1",
                                                "secret_mark": "abcdef", "upload_ids": [up_teste]})
        ok(s == 422 and c == "INVALID", "área com dígito: INVALID")
        s, c, _ = cli.cod("POST", "/api/pets", {"species": "dog", "main_color": 1, "area": "Demo District North",
                                                "secret_mark": "abc", "upload_ids": [up_teste]})
        ok(s == 422 and c == "INVALID", "sinal com menos de 4 caracteres: INVALID")
        for i, nome in enumerate(["synthetic_cat_01_reg1.jpg", "synthetic_cat_02_reg1.jpg",
                                  "synthetic_cat_03_reg1.jpg", "synthetic_cat_04_reg1.jpg"]):
            s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto(nome)})
            s2, o2, _ = cli.req("POST", "/api/pets", {"species": "cat", "main_color": 7, "area": "Demo District East",
                                                      "secret_mark": f"sinal {i} gato", "upload_ids": [o["upload_id"]]})
            ok(s2 == 201, f"cadastro: pet A{i + 2} criado")
        s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_cat_05_reg1.jpg")})
        s, c, _ = cli.cod("POST", "/api/pets", {"species": "cat", "main_color": 7, "area": "Demo District East",
                                                "secret_mark": "sexto pet", "upload_ids": [o["upload_id"]]})
        ok(s == 409 and c == "PET_LIMIT", "sexto pet: PET_LIMIT")
        s, o, _ = cli.req("GET", "/api/pets")
        ok(s == 200 and len(o["pets"]) == 5, "lista de pets: 5 do dono")

        print("\nDono B: duplicada entre donos e mesma foto no mesmo dono")
        avancar(horas=1)
        cli_b = Cli(porta)
        cli_b.req("POST", "/api/session", {"area": None})
        dono_b = cli_b.req("GET", "/api/me")[1]["owner_id"]
        s, o, _ = cli_b.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        up_dup = o["upload_id"]
        s, c, _ = cli_b.cod("POST", "/api/pets", {"species": "dog", "main_color": 4, "area": "Demo District North",
                                                  "secret_mark": "sinal de b", "upload_ids": [up_dup]})
        ok(s == 409 and c == "DUPLICATE_PHOTO", "foto repetida de outro dono: DUPLICATE_PHOTO")
        s, o, _ = cli_b.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_02_found.jpg")})
        s, o, _ = cli_b.req("POST", "/api/pets", {"species": "dog", "main_color": 4, "area": "Demo District North",
                                                  "secret_mark": "sinal de b", "upload_ids": [o["upload_id"]]})
        ok(s == 201, "dono B cadastra pet com foto própria")
        pet_b = o["pet"]["pet_id"]
        # mesma foto no mesmo dono (A, pet A2): permitido
        s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        s, o, _ = cli.req("POST", f"/api/pets/{pet_a1}/photos", {"upload_ids": [o["upload_id"]]})
        ok(s == 200, "mesma foto no mesmo dono é aceita")
        ok(cli_b.cod("GET", "/api/threads")[0] == 200, "dono B lê as próprias conversas")

        print("\nBusca do achado, limite de buscas e papel de quem achou")
        avancar(horas=2)
        fin = Cli(porta)
        s, o, _ = fin.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        up_fin = o["upload_id"]
        s, o, _ = fin.req("POST", "/api/sightings", {"species": "dog", "main_color": None,
                                                     "area": "Demo District North", "upload_id": up_fin})
        ok(s == 201 and 1 <= len(o["candidates"]) <= 5, "busca: entre 1 e 5 cartões")
        ok(o["candidates"][0]["pet_id"] == pet_a1, "busca: pet A1 em primeiro (mesmos bytes)")
        ok(vazamento(o) == [], "busca: resposta sem nota, vetor ou caminho")
        sid = o["sighting_id"]
        token = o["finder_token"]
        achou_h = {"X-Finder-Token": token}
        ok(set(fin.cookies) == {"__session"} and fin.req("GET", f"/media/{sid}.jpg")[0] == 200,
           "busca: quem achou vê a própria foto pelo cookie do navegador")
        for _ in range(9):
            s, o, _ = fin.req("POST", f"/api/sightings/{sid}/search", {"main_color": None}, cabs=achou_h)
        ok(s == 200, "nove buscas de nova cor-livre dentro do limite")
        s, o, h = fin.req("POST", f"/api/sightings/{sid}/search", {"main_color": None}, cabs=achou_h)
        ok(s == 429 and o["error"]["code"] == "RATE_LIMIT" and o["error"]["detail"]["retry_after_s"] >= 1,
           "11a busca na mesma hora: 429 com retry_after_s")
        avancar(horas=1)
        s, c, _ = fin.cod("POST", f"/api/sightings/{sid}/search", {"main_color": None},
                          {"X-Finder-Token": "token-falso-123"})
        ok(s == 403, "cabeçalho de achado inválido: 403 (não cai para o papel de dono)")
        s, o, _ = cli.req("POST", f"/api/sightings/{sid}/search", {"main_color": None})
        ok(s == 403, "sem cabeçalho de achado, sem dono: recusado")

        print("\nConversa: sinal, mensagens e limites")
        avancar(horas=2)
        s, o, _ = fin.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_01_found.jpg")})
        up_fin2 = o["upload_id"]
        s, o, _ = fin.req("POST", "/api/sightings", {"species": "dog", "main_color": 4,
                                                     "area": "Demo District North", "upload_id": up_fin2})
        ok(s == 201, "busca de outro achado com cor 4")
        sid2 = o["sighting_id"]
        ok(all(c.get("main_color") == 4 for c in o["candidates"]), "filtro de cor: só cor 4")
        tok2 = o["finder_token"]
        h2 = {"X-Finder-Token": tok2}
        s, o, _ = fin.req("POST", f"/api/sightings/{sid2}/search", {"main_color": None}, cabs=h2)
        ok(s == 200, "nova busca de cor livre no mesmo achado")
        # abre conversa com A1 usando o achado 1 (A1 é candidato do achado 1)
        s, o, _ = fin.req("POST", "/api/threads", {"sighting_id": sid, "pet_id": pet_a1}, cabs=achou_h)
        ok(s == 201, "conversa aberta com A1: pending_owner")
        t1 = o["thread_id"]
        s, o, _ = fin.req("GET", f"/api/threads/{t1}", cabs=achou_h)
        ok(s == 200 and o["state"] == "pending_owner" and o["role"] == "finder" and o["pet_registered_at"] is None,
           "quem achou vê a conversa pendente sem data de cadastro")
        s, c, _ = fin.cod("POST", f"/api/threads/{t1}/messages", {"text": "oi"}, achou_h)
        ok(s == 409 and c == "NOT_CONFIRMED", "mensagem antes da confirmação: NOT_CONFIRMED")
        s, c, _ = cli_b.cod("GET", f"/api/threads/{t1}")
        ok(s == 403, "dono B não vê conversa de A1")
        s, c, _ = cli.cod("GET", f"/api/threads/{t1}", None, {"X-Finder-Token": "lixo"})
        ok(s == 403, "dono com cabeçalho de achado inválido: 403")
        s, o, _ = cli.req("GET", f"/api/threads/{t1}")
        ok(s == 200 and o["role"] == "owner" and o["mark"]["attempts_left"] == 5, "dono A vê a conversa e 5 tentativas")
        for i in range(4):
            s, c, o = cli.cod("POST", f"/api/threads/{t1}/confirm", {"secret_mark": f"errado {i}"})
            ok(s == 403 and c == "MARK_MISMATCH" and o["error"]["detail"]["attempts_left"] == 4 - i,
               f"sinal errado {i + 1}: MARK_MISMATCH, restam {4 - i}")
        s, c, o = cli.cod("POST", f"/api/threads/{t1}/confirm", {"secret_mark": "errado final"})
        ok(s == 423 and c == "MARK_LOCKED" and o["error"]["detail"]["until"], "5º erro: MARK_LOCKED com prazo")
        s, c, _ = cli.cod("POST", f"/api/threads/{t1}/confirm", {"secret_mark": SENHA_A1})
        ok(s == 423 and c == "MARK_LOCKED", "com bloqueio ativo, nem o sinal certo libera")
        avancar(horas=24)
        s, c, _ = cli.cod("POST", f"/api/threads/{t1}/confirm", {"secret_mark": "  OLD   tin "})
        ok(s == 200, "24 h depois, sinal certo (normalizado) libera")
        ok(cli.cod("POST", f"/api/threads/{t1}/confirm", {"secret_mark": SENHA_A1})[0] == 200,
           "confirmar de novo é aceito")
        s, c, _ = fin.cod("POST", f"/api/threads/{t1}/messages", {"text": "Tem a marca de tinta da coleira?"}, achou_h)
        ok(s == 201, "quem achou escreve depois da confirmação")
        s, c, _ = fin.cod("POST", f"/api/threads/{t1}/messages", {"text": "liga 12 34 56 78"}, achou_h)
        ok(s == 422 and c == "CONTACT_DETAILS", "mensagem com 8 dígitos: CONTACT_DETAILS")
        s, c, _ = cli.cod("POST", f"/api/threads/{t1}/messages", {"text": "Sim, a marca é de tinta"})
        ok(s == 201, "dono escreve na conversa")
        s, o, _ = cli.req("GET", f"/api/threads/{t1}")
        ok(s == 200 and o["state"] == "open" and len(o["messages"]) == 2 and o["pet_registered_at"],
           "conversa aberta, mensagens e data de cadastro depois da confirmação")
        ok(vazamento(o) == [], "conversa: sem campos proibidos")
        # limite de 3 conversas por achado: t1 + 2 abertas com outros candidatos
        ids_cand = []
        s, o, _ = fin.req("POST", f"/api/sightings/{sid}/search", {"main_color": None}, cabs=achou_h)
        ids_cand = [x["pet_id"] for x in o["candidates"]]
        for pid in [x for x in ids_cand if x != pet_a1][:2]:
            s, o, _ = fin.req("POST", "/api/threads", {"sighting_id": sid, "pet_id": pid}, cabs=achou_h)
            ok(s == 201, "conversa com outro candidato")
        restantes = [x for x in ids_cand if x != pet_a1][2:3]
        if restantes:
            s, c, _ = fin.cod("POST", "/api/threads", {"sighting_id": sid, "pet_id": restantes[0]}, achou_h)
            ok(s == 409 and c == "THREAD_LIMIT", "4ª conversa do mesmo achado: THREAD_LIMIT")
        ok(fin.cod("POST", f"/api/threads/{t1}/close", {}, achou_h)[0] == 200, "quem achou encerra a conversa")
        s, c, _ = fin.cod("POST", f"/api/threads/{t1}/messages", {"text": "ainda"}, achou_h)
        ok(s == 409 and c == "CLOSED", "conversa encerrada: CLOSED")

        print("\nAlerta, avisos, perdido e achado")
        s, o, _ = cli.req("POST", f"/api/pets/{pet_a1}/lost", {})
        ok(s == 200 and o["alert"]["recipients"] >= 3 and "possible_sightings" in o, "perdido: alerta com destinatários")
        ok(vazamento(o) == [], "alerta: sem nota")
        s, c, o = cli.cod("POST", f"/api/pets/{pet_a1}/lost", {})
        ok(s == 409 and c == "ALREADY_LOST", "perdido de novo: ALREADY_LOST")
        s, o, _ = cli_b.req("GET", "/api/notices")
        ok(s == 200 and any(n["pet"]["pet_id"] == pet_a1 for n in o["notices"]), "dono B recebe aviso do bairro")
        ok(cli_b.req("GET", "/api/me")[1]["notices_unread"] == 0, "aviso lido ao ser listado: sem pendência")
        s, o, _ = cli.req("GET", "/api/lost?area=Demo%20District%20North")
        ok(s == 200 and any(p["pet_id"] == pet_a1 for p in o["pets"]), "lista pública de perdidos do bairro")
        s, o, _ = cli.req("POST", f"/api/pets/{pet_a1}/found", {})
        ok(s == 200 and o["pet"]["status"] == "home", "achado: volta para home")
        n1 = ctx.banco.um("SELECT COUNT(*) AS n FROM notice")["n"]
        s, o, _ = cli.req("POST", f"/api/pets/{pet_a1}/lost", {})
        ok(s == 200 and o["alert"]["sent_at"] and ctx.banco.um("SELECT COUNT(*) AS n FROM notice")["n"] == n1,
           "perdido de novo em menos de 24 h: não reenvia avisos")
        cli.req("POST", f"/api/pets/{pet_a1}/found", {})
        conn = http.client.HTTPConnection("127.0.0.1", porta, timeout=20)
        csp = {}
        for cam in ("/api/health", "/widget.html"):
            conn.request("GET", cam); r = conn.getresponse(); r.read()
            csp[cam] = r.getheader("Content-Security-Policy")
            conn.close()
        ok("frame-ancestors 'self'" in csp["/api/health"] and "frame-ancestors *" in csp["/widget.html"],
           "só o widget pode ser incorporado por outros sites")

        print("\nDenúncia, pagamento simulado e painel")
        s, c, o = cli.cod("POST", "/api/reports", {"target_type": "pet", "target_id": pet_a1, "reason": "teste"})
        ok(s == 201, "denúncia registrada")
        print("\nMudanças simultâneas")
        falhas_con = []

        def _uma_conta(k):
            try:
                x = Cli(porta)
                x.req("POST", "/api/session", {})
                for v in range(2):
                    im = Image.new("RGB", (300, 300), (k * 20, v * 90, 128)); b = io.BytesIO(); im.save(b, "PNG")
                    s1, u, _ = x.req("POST", "/api/photos", {"data_b64": base64.b64encode(b.getvalue()).decode()})
                    if s1 != 201:
                        falhas_con.append((k, s1, u))
                        continue
                    s2, o2, _ = x.req("POST", "/api/pets", {"species": "cat", "main_color": 1, "area": "Demo",
                                                            "secret_mark": "left ear", "upload_ids": [u["upload_id"]]})
                    if s2 != 201:
                        falhas_con.append((k, s1, s2, o2))
            except Exception as ex:
                falhas_con.append((k, repr(ex)))
        avancar(dias=1)
        fios = [threading.Thread(target=_uma_conta, args=(k,)) for k in range(8)]
        [f.start() for f in fios]; [f.join() for f in fios]
        ok(not falhas_con, f"16 cadastros em 8 contas ao mesmo tempo {falhas_con[:1]}")
        ok(ctx.indice.snap.n == ctx.banco.um("SELECT COUNT(*) AS n FROM pet_photo")["n"],
           "índice de busca igual ao banco depois dos cadastros simultâneos")
        avancar(dias=-1)
        s, o, _ = cli.req("GET", "/api/panel?month=2026-12")
        ok(s == 200 and o["gross_sen"] == 23000 and o["fees_sen"] == 2025 and o["hosting_sen"] == 2000
           and o["operator_covers_sen"] == 0 and o["to_shelters_sen"] == 18975 and o["subscribers"] == 15
           and sum(x["amount_sen"] for x in o["shelters"]) == 18975, "painel semeado: 230,00 / 20,25 / 20,00 / 189,75")
        ok(all(x["amount_sen"] == 6325 for x in o["shelters"]), "painel: 63,25 por abrigo")
        ok(pagamentos.calcular_painel("2026-12", [{"kind": "subscription", "amount_sen": 1000, "fee_sen": 135,
                                                   "shelter_id": "demo_shelter_a", "wall_name": None,
                                                   "tribute": None}],
                                      [{"shelter_id": "demo_shelter_a", "name": "A", "is_demo": 1}],
                                      2000)["operator_covers_sen"] == 2000,
           "painel sem patrocínio: quem opera cobre 20,00")
        s, o, _ = cli.req("POST", "/api/subscription", {"shelter_id": "demo_rescuer_c", "simulate": "decline"})
        ok(s == 402 and o["error"]["code"] == "PAYMENT_DECLINED", "pagamento recusado: PAYMENT_DECLINED")
        s, o, _ = cli.req("GET", "/api/me")
        ok(o["subscription"] is None, "recusa não cria assinatura")
        pets_antes = cli.req("GET", "/api/pets")[1]
        s, o, _ = cli.req("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve",
                                                         "wall_name": "Ana", "tribute": "In honour of Nutmeg"})
        ok(s == 201 and o["subscription"]["status"] == "active" and o["payment"]["simulated"] is True,
           "assinatura aprovada (simulada)")
        s, c, _ = cli.cod("POST", "/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "approve"})
        ok(s == 409 and c == "ALREADY_ACTIVE", "segunda assinatura ativa: ALREADY_ACTIVE")
        busca_antes = fin.req("POST", f"/api/sightings/{sid}/search", {"main_color": None}, cabs=achou_h)[1]
        s, o, _ = cli.req("DELETE", "/api/subscription", {})
        ok(s == 200, "cancelar assinatura")
        ok(cli.req("GET", "/api/pets")[1] == pets_antes, "cancelar não muda /api/pets")
        busca_depois = fin.req("POST", f"/api/sightings/{sid}/search", {"main_color": None}, cabs=achou_h)[1]
        ok(busca_antes["candidates"] == busca_depois["candidates"], "cancelar não muda a ordem da busca")
        ok(cli.cod("DELETE", "/api/subscription", {})[0] == 404, "cancelar sem assinatura: 404")
        ok(cli.cod("POST", "/api/reports", {"target_type": "pet", "target_id": "nao_existe_xyz", "reason": "x"})[0]
           == 404, "denúncia de alvo inexistente: 404")
        cods = [cli.cod("POST", "/api/reports", {"target_type": "pet", "target_id": pet_a1, "reason": "x"})[1]
                for _ in range(10)]
        ok(cods[-1] == "RATE_LIMIT", "denúncias: limite por hora")

        print("\nDuplicata, apagar conta e limpeza por prazo")
        avancar(horas=2)
        cli_c = Cli(porta)
        cli_c.req("POST", "/api/session", {"area": "Demo District West"})
        s, o, _ = cli_c.req("POST", "/api/photos", {"data_b64": foto("synthetic_cat_06_reg1.jpg")})
        up_c = o["upload_id"]
        s, o, _ = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_cat_06_reg1.jpg")})
        s, o, _ = cli_c.req("POST", "/api/pets", {"species": "cat", "main_color": 1, "area": "Demo District West",
                                                  "secret_mark": "gato de c", "upload_ids": [up_c]})
        ok(s == 201, "dono C cadastra pet")
        pet_c = o["pet"]["pet_id"]
        media_c = o["pet"]["photos"][0]
        s, _, _ = cli_c.req("GET", media_c)
        ok(s == 200, "foto do pet de C acessível pelo cartão")
        s, o, _ = cli.req("GET", "/api/me")
        up_orfao = cli.req("POST", "/api/photos", {"data_b64": foto("synthetic_dog_03_reg1.jpg")})[1]["upload_id"]
        s, _, _ = cli_b.req("GET", f"/media/{up_orfao}.jpg")
        ok(s == 403, "upload de A não é acessível a B")
        s, _, _ = Cli(porta).req("GET", f"/media/{up_orfao}.jpg")
        ok(s == 403, "upload sem o cookie de visita não é acessível")
        s, _, _ = cli_c.req("DELETE", "/api/me", {})
        ok(s == 204, "apagar conta: 204")
        s, _, _ = cli_c.req("GET", media_c)
        ok(s == 404, "apagar conta: foto do pet deixa de ser servida")
        s, o, _ = cli_c.req("GET", "/api/me")
        ok(s == 401, "apagar conta: sessão encerrada")
        avancar(dias=100)
        resumo = manutencao.limpar(ctx.banco, ctx.midia, ctx.agora())
        ok(resumo["uploads"] >= 1, "limpeza: uploads não usados removidos")
        s, _, _ = cli.req("GET", f"/media/{up_orfao}.jpg")
        ok(s == 404, "limpeza: upload removido não é mais servido")
        ok(ctx.banco.um("SELECT file_path FROM sighting WHERE sighting_id=?", (sid,))["file_path"] is None,
           "limpeza: conversa parada há mais de 90 dias não segura a foto do achado")
        ok(ctx.banco.um("SELECT COUNT(*) AS n FROM thread WHERE state!='closed'")["n"] == 0,
           "limpeza: conversas paradas são encerradas")
        ok(resumo["fotos_achado"] >= 1, "limpeza: foto de achado sem conversa após 90 dias")
        s, o, _ = cli.req("GET", f"/api/threads/{t1}")
        ok(s == 403, "conversa encerrada há mais de 90 dias foi removida")
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
            srv.ctx.pool.shutdown(wait=False)
            srv.ctx.banco.fechar()
        shutil.rmtree(tmp, ignore_errors=True)

    testes_patrocinio_e_pagamentos()
    testes_origem_publica_e_proxy()
    testes_cookie_sem_https()
    testes_configuracao()

    print("\nVarredura de vazamento nas respostas")
    vaz = []
    for corpo in CORPOS:
        if '"score"' in corpo or '"finder_token_hash"' in corpo or "old tin" in corpo.lower():
            vaz.append(corpo[:80])
    ok(not vaz, "nenhuma resposta traz score, hash, nem o sinal em texto")

    print()
    if FALHAS:
        print("FALHAS: " + str(len(FALHAS)))
        for f in FALHAS:
            print(" - " + f)
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    main()
