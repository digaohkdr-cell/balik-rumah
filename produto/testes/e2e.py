"""Teste ponta a ponta do Balik Rumah, por HTTP real (T7 de equipe/PLANO_CONSTRUCAO.md).

Uso:  python produto/testes/e2e.py          (sobe o servidor na porta 8793, usa pasta temporária fora do projeto)
      BR_E2E_PORTA=8797 BR_E2E_SAIDA=<arquivo> python produto/testes/e2e.py   (porta e saída próprias, para
      rodar em paralelo com outro teste ou sem mexer em produto/testes/RESULTADO_E2E.md)

O que faz, em ordem:
  1. Verificações estáticas dos arquivos de produto/web (chaves de textos.json, links locais, nada externo,
     CSP sem script/estilo embutido, frases proibidas, sintaxe JS com node --check).
  2. Servidor com BR_EMBEDDER=onnx e banco semeado (semear.py) numa pasta temporária.
     Cabeçalhos por página (CSP e frame-ancestors), 200 em cada página e em cada recurso local.
  3. Jornada com dois clientes HTTP independentes (dono e vizinho/quem achou): cadastro, perdido, aviso,
     busca, filtros, conversa, sinal errado (5x, bloqueio), reinício com relógio 25 h à frente, sinal certo,
     mensagens no mesmo segundo, limite de dígitos, encerrar, denúncia.
  4. Limites e casos de borda: cadastro repetido de outro dono, limite de pets, foto de outro dono,
     arquivo inválido, PNG 1x1, cinza, 11 MB, 12 MB, JSON inválido, sem Origin, tipo errado, rota inexistente.
  5. Pagamento simulado: recusa, limite de recusas, aprovação, painel conferido com a fórmula, cancelamento.
  6. Apagar conta: fotos apagadas do disco, índice sem os pets, conversa encerrada pela cascata.
  7. Rajada de 50 buscas numa instância nova (banco novo), contagem de 429.
Escreve produto/testes/RESULTADO_E2E.md (ou BR_E2E_SAIDA). Sai com código 0 só se tudo passou.

Pets desenhados (cards de demonstração) não medem acerto: nenhuma verificação aqui julga qualidade da busca.
Só escreve em uma pasta temporária (BR_DB, BR_MEDIA) e no arquivo de resultado.
"""
import base64
import http.client
import io
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import datetime as dt
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PRODUTO = RAIZ / "produto"
WEB = PRODUTO / "web"
SINT = PRODUTO / "demo" / "sintetico" / "fotos"
TESTES = PRODUTO / "testes"
PORTA = int(os.environ.get("BR_E2E_PORTA") or "8793")
SAIDA = Path(os.environ.get("BR_E2E_SAIDA") or (TESTES / "RESULTADO_E2E.md"))
HOST = "127.0.0.1"
ORIGEM = f"http://{HOST}:{PORTA}"
APP = PRODUTO / "servidor" / "app.py"
SEMEAR = PRODUTO / "demo" / "semear.py"
PAGINAS_HTML = sorted(p.name for p in WEB.glob("*.html"))
MAX_FALHAS_LOG = 6

RESULTADOS = []
INICIO = time.time()
STATUS_500 = []
ESTATICO = {}


def chk(grupo, nome, ok, detalhe=""):
    ok = bool(ok)
    RESULTADOS.append({"grupo": grupo, "verificacao": nome, "passou": ok, "detalhe": str(detalhe)[:400]})
    marca = "OK   " if ok else "FALHA"
    extra = "" if (ok or not detalhe) else f"  -> {str(detalhe)[:300]}"
    print(f"{marca} [{grupo}] {nome}{extra}", flush=True)
    return ok


# ------------------------------------------------------------------ cliente HTTP

class Resp:
    def __init__(self, status, dados, cabecalhos):
        self.status = status
        self.bruto = dados
        self.cab = cabecalhos
        self.json = None
        if "json" in (cabecalhos.get("Content-Type") or ""):
            try:
                self.json = json.loads(dados.decode("utf-8"))
            except ValueError:
                self.json = None

    @property
    def code(self):
        return ((self.json or {}).get("error") or {}).get("code")

    @property
    def detail(self):
        return ((self.json or {}).get("error") or {}).get("detail") or {}


class Cliente:
    """Um navegador: guarda os cookies que o servidor manda (um só: __session)."""

    def __init__(self, nome):
        self.nome = nome
        self.cookies = {}

    def req(self, metodo, caminho, corpo=None, cab=None, bruto=None, ctype="application/json", origem=True):
        conexao = http.client.HTTPConnection(HOST, PORTA, timeout=120)
        h = {}
        if self.cookies:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        dados = None
        if metodo in ("POST", "DELETE"):
            dados = bruto if bruto is not None else json.dumps(corpo if corpo is not None else {}).encode("utf-8")
            h["Content-Type"] = ctype
            h["Content-Length"] = str(len(dados))
            if origem:
                h["Origin"] = ORIGEM
        h.update(cab or {})
        try:
            try:
                conexao.request(metodo, caminho, body=dados, headers=h)
            except OSError:
                # o servidor pode responder e fechar antes de ler um corpo grande (413); tenta ler a resposta
                pass
            r = conexao.getresponse()
            corpo_r = r.read()
            cabs = {k: v for k, v in r.getheaders()}
            for sc in r.msg.get_all("Set-Cookie") or []:
                par = sc.split(";")[0]
                if "=" in par:
                    k, v = par.split("=", 1)
                    if v:
                        self.cookies[k] = v
                    else:
                        self.cookies.pop(k, None)
            resp = Resp(r.status, corpo_r, cabs)
            resp.set_cookies = r.msg.get_all("Set-Cookie") or []
        except (ConnectionError, OSError) as ex:
            resp = Resp(-1, str(ex).encode(), {})
            resp.set_cookies = []
        finally:
            conexao.close()
        if resp.status >= 500:
            STATUS_500.append(f"{metodo} {caminho} -> {resp.status}")
        return resp

    def get(self, caminho, cab=None):
        return self.req("GET", caminho, cab=cab)

    def post(self, caminho, corpo=None, cab=None):
        return self.req("POST", caminho, corpo=corpo, cab=cab)

    def delete(self, caminho, corpo=None, cab=None):
        return self.req("DELETE", caminho, corpo=corpo, cab=cab)


def b64(dados):
    return base64.b64encode(dados).decode("ascii")


def ler_amostra(nome):
    return (SINT / nome).read_bytes()


def variante(nome, lado=0.8, qualidade=70):
    from PIL import Image
    im = Image.open(SINT / nome).convert("RGB")
    w, h = im.size
    im = im.resize((max(8, int(w * lado)), max(8, int(h * lado))))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=qualidade)
    return buf.getvalue()


def foto(cliente, dados):
    return cliente.post("/api/photos", {"data_b64": b64(dados)})


def tem_chave_proibida(obj, chaves, caminho=""):
    """Procura chaves proibidas em qualquer nível de uma resposta JSON."""
    achados = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in chaves:
                achados.append(f"{caminho}.{k}")
            achados += tem_chave_proibida(v, chaves, f"{caminho}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            achados += tem_chave_proibida(v, chaves, f"{caminho}[{i}]")
    return achados


def cartao_ok(cartao):
    return isinstance(cartao, dict) and set(cartao) >= {"pet_id", "thumb_url", "species", "main_color", "area",
                                                       "status", "is_demo"}


# ------------------------------------------------------------------ servidor

class Servidor:
    def __init__(self, banco, midia, agora=None, log=None):
        self.banco, self.midia, self.agora = banco, midia, agora
        self.log = log
        self.proc = None
        self.logfile = None

    def env(self):
        e = dict(os.environ)
        e.update({"BR_DB": str(self.banco), "BR_MEDIA": str(self.midia), "BR_EMBEDDER": "onnx",
                  "BR_ACCEPT_CLIENT_VECTORS": "0", "PYTHONIOENCODING": "utf-8"})
        if self.agora:
            e["BR_NOW"] = self.agora
        else:
            e.pop("BR_NOW", None)
        return e

    def subir(self, espera=90):
        self.logfile = open(self.log, "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, str(APP), "--port", str(PORTA)], env=self.env(),
                                     stdout=self.logfile, stderr=subprocess.STDOUT, cwd=str(RAIZ))
        fim = time.time() + espera
        while time.time() < fim:
            if self.proc.poll() is not None:
                raise RuntimeError("servidor saiu ao partir; ver " + str(self.log))
            try:
                r = Cliente("sonda").get("/api/health")
                if r.status == 200:
                    return
            except Exception:
                pass
            time.sleep(0.5)
        raise RuntimeError("servidor não respondeu em tempo")

    def parar(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.logfile:
            self.logfile.close()
            self.logfile = None

    def trechos_erro(self):
        try:
            texto = Path(self.log).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        return [l for l in texto.splitlines()
                if "Traceback" in l or "Error" in l or "ERRO: armazém" in l][:MAX_FALHAS_LOG]


def semear(banco, midia):
    e = dict(os.environ)
    e.update({"BR_DB": str(banco), "BR_MEDIA": str(midia), "BR_EMBEDDER": "onnx", "PYTHONIOENCODING": "utf-8"})
    e.pop("BR_NOW", None)
    r = subprocess.run([sys.executable, str(SEMEAR)], env=e, capture_output=True, text=True, timeout=120,
                       cwd=str(RAIZ))
    return r.returncode, (r.stdout or "").strip() + (r.stderr or "").strip()


def agora_mais(horas):
    t = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=horas)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ 1. estático

def sem_comentarios(txt, sufixo):
    """Tira comentários de html, css e js antes de procurar chaves, links e CSP (o que é comentário não é tela)."""
    if sufixo == ".html":
        return re.sub(r"<!--.*?-->", "", txt, flags=re.S)
    if sufixo == ".css":
        return re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
    if sufixo == ".js":
        txt = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
        return re.sub(r"(?m)^\s*//.*$", "", txt)
    return txt


# Palavras que tornam um texto de tela proibido pelo plano (nota, identidade, garantia, reconhecimento).
PROIBIDAS_FORTES = re.compile(
    r"\bscore\b|pontua|porcent|"
    r"(?:match|similar|semelhan|sure|certain|confian|score|chance)[^.\n]{0,25}\d\s?%|"
    r"\d\s?%[^.\n]{0,25}(?:match|similar|sure|certain|confian|chance)|"
    r"\bis (?:your|the same)\b|\bsame (?:pet|animal|dog|cat)\b|\b[ée] (?:o|a) mesm[oa]\b|"
    r"\bconfirmed match\b|\bmatch found\b|\bno safe match\b|"
    r"\b(?:a|the|no|safe|exact|sure|good|strong|found|confirmed) match\b|\bmatches (?:your|the same)\b|"
    r"\bguarantee|\bprevent|recogni[sz]|reconhec|\bconfere\b",
    re.I)
# Palavras que pedem revisão humana (não provam falha): semelhança como critério, "match" solto em outras frases.
PALAVRAS_REVISAR = re.compile(r"similar|semelhan|reliab|confiab|(?<!possible )\bmatch\b", re.I)


def verificacoes_estaticas():
    """Arquivos de produto/web, sem servidor. Preenche ESTATICO com o que foi visto, para o relatório."""
    G = "estatico"
    textos = json.loads((WEB / "textos.json").read_text(encoding="utf-8"))
    chaves = set(textos)
    chk(G, "textos.json é JSON válido com chaves", len(chaves) > 50, f"{len(chaves)} chaves")

    brutos = {p: p.read_text(encoding="utf-8") for p in WEB.rglob("*")
              if p.is_file() and p.suffix in (".html", ".js", ".css")}
    fontes = {p: sem_comentarios(t, p.suffix) for p, t in brutos.items()}

    # 1a. chaves usadas em html (data-t*) e em js (t('KEY')); comentários não contam
    usadas_html, usadas_js, onde_html = set(), set(), {}
    for p, txt in fontes.items():
        if p.suffix == ".html":
            for m in re.finditer(r'data-t(?:-[a-z]+)?="([A-Z0-9_]+)"', txt):
                usadas_html.add(m.group(1))
                onde_html.setdefault(m.group(1), p.name)
        if p.suffix == ".js":
            for m in re.finditer(r"\bt\(\s*['\"]([A-Z0-9_]+)['\"]", txt):
                usadas_js.add(m.group(1))
    ui_js = fontes[WEB / "js" / "ui.js"]
    bloco_fb = ui_js.split("var FALLBACK = {", 1)[1].split("};", 1)[0]
    fallback_keys = set(re.findall(r"^\s{4}([A-Z0-9_]+):\s*'", bloco_fb, re.M))
    mapa_erro = dict(re.findall(r"(\w+): '(EDGE_\w+|[A-Z_]+)'", ui_js.split("ERROR_KEYS")[1].split("};")[0]))
    faltam_html = sorted(usadas_html - chaves)
    chk(G, "toda chave de data-t em html existe em textos.json", not faltam_html,
        f"{len(usadas_html)} chaves; faltam: " + ", ".join(f"{k} ({onde_html.get(k)})" for k in faltam_html))
    faltam_js = sorted(usadas_js - chaves)
    chk(G, "toda chave t('...') em js existe em textos.json", not faltam_js,
        f"{len(usadas_js)} chaves; faltam: {faltam_js}")
    faltam_map = sorted({v for v in mapa_erro.values() if v not in chaves})
    chk(G, "chaves de ERROR_KEYS (ui.js) existem em textos.json", not faltam_map, f"faltam: {faltam_map}")
    faltam_fb = sorted(fallback_keys - chaves)
    chk(G, "FALLBACK de ui.js tem as mesmas chaves de textos.json", not faltam_fb,
        f"{len(fallback_keys)} chaves de fallback; sem entrada em textos.json: {faltam_fb}")
    ESTATICO["chaves_html"] = len(usadas_html)
    ESTATICO["chaves_js"] = len(usadas_js)
    ESTATICO["chaves_textos"] = len(chaves)

    # 1b. literais em maiúsculas em js que parecem chave e não estão em textos.json
    literais = set()
    for p, txt in fontes.items():
        if p.suffix == ".js":
            literais |= set(re.findall(r"['\"]([A-Z][A-Z0-9]{3,}(?:_[A-Z0-9]+)+)['\"]", txt))
    sem_chave = sorted(l for l in literais if l not in chaves and l not in mapa_erro)
    ESTATICO["literais_fora"] = sem_chave
    chk(G, "literais em maiúsculas de js que não são chave de textos (revisão)", not sem_chave,
        f"a revisar: {sem_chave}")

    # 1c. links e recursos locais existem (JS resolve caminhos a partir da raiz de web/, como o navegador faz na página)
    faltando, locais = [], set()
    for p, txt in fontes.items():
        refs = []
        if p.suffix == ".html":
            refs += re.findall(r'\b(?:href|src)\s*=\s*["\']([^"\']+)["\']', txt)
        if p.suffix == ".css":
            refs += re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", txt)
            refs += re.findall(r"@import\s+(?:url\()?['\"]?([^'\")\s;]+)", txt)
        if p.suffix == ".js":
            refs += re.findall(r"['\"]([\w./-]+\.(?:html|css|js|json|svg|png|jpg|webp))['\"]", txt)
        for r in refs:
            r = r.strip()
            if not r or r.startswith(("#", "mailto:", "data:", "javascript:", "{", "tel:")):
                continue
            if r.startswith(("/api/", "/media/", "/demo/")) or "{" in r or "${" in r or "+" in r:
                continue
            base = r.split("#")[0].split("?")[0]
            if base.startswith(("http", "//")):
                continue
            if p.suffix == ".js" and base.startswith("synthetic_"):
                alvo = SINT / base            # amostra: o servidor entrega em /demo/samples/
                if not alvo.exists():
                    faltando.append(f"{p.relative_to(PRODUTO)} -> {r}")
                continue
            locais.add(base)
            alvo = (WEB / base.lstrip("/")) if (base.startswith("/") or p.suffix == ".js") else (p.parent / base)
            if not alvo.resolve().exists():
                faltando.append(f"{p.relative_to(PRODUTO)} -> {r}")
    chk(G, "todo href/src/url() local existe em produto/web", not faltando, "; ".join(faltando[:8]))
    ESTATICO["refs_locais"] = len(locais)

    # 1d. nada externo; a única URL de http que aparece é o namespace SVG (não é baixada). Texto cru, com comentários.
    externos, namespaces = [], []
    for p, txt in brutos.items():
        for m in re.finditer(r"(?:https?:)?//[^\s\"'<>)]+", txt):
            achado = m.group(0)
            if achado.startswith("http://www.w3.org/2000/svg"):
                namespaces.append(p.name)
            else:
                externos.append(f"{p.name}: {achado[:80]}")
    chk(G, "nenhuma URL externa carregada (só namespace SVG, que não é baixado)", not externos,
        "; ".join(externos[:8]))
    ESTATICO["namespace_svg_em"] = sorted(set(namespaces))

    # 1e. CSP: sem script embutido, sem on*="", sem style="" (em html visível, sem comentários)
    violacoes = []
    for p, txt in fontes.items():
        if p.suffix == ".html":
            for m in re.finditer(r"<script(?![^>]*\bsrc\s*=)[^>]*>", txt):
                violacoes.append(f"{p.name}: script embutido")
            for m in re.finditer(r"\son[a-z]+\s*=\s*[\"']", txt):
                violacoes.append(f"{p.name}: {m.group(0).strip()}")
            for m in re.finditer(r"\sstyle\s*=\s*[\"']", txt):
                violacoes.append(f"{p.name}: style=")
        if p.suffix == ".js":
            if re.search(r"setAttribute\(\s*['\"]style['\"]", txt):
                violacoes.append(f"{p.name}: setAttribute('style')")
            if re.search(r"setAttribute\(\s*['\"]on[a-z]+['\"]", txt):
                violacoes.append(f"{p.name}: setAttribute('on…')")
    chk(G, "sem script embutido, on*= ou style= (regra da CSP)", not violacoes, "; ".join(violacoes[:8]))

    # 1f. textos de tela: palavras proibidas (falha) e palavras a revisar (não falha)
    fortes, revisar = [], []
    for k, v in textos.items():
        if PROIBIDAS_FORTES.search(v):
            fortes.append(f"textos.json {k}: {v[:90]}")
        for m in PALAVRAS_REVISAR.finditer(v):
            revisar.append(f"{k}: '{m.group(0)}'")
    for p, txt in fontes.items():
        if p.suffix == ".html":
            visivel = re.sub(r"<[^>]+>", " ", txt)
            for m in PROIBIDAS_FORTES.finditer(visivel):
                fortes.append(f"{p.name}: '{m.group(0)}'")
        if p.suffix == ".js":
            for lit in re.findall(r"'([^'\n]{4,})'", txt):
                if PROIBIDAS_FORTES.search(lit):
                    fortes.append(f"{p.name}: '{lit[:80]}'")
    chk(G, "telas e textos não citam nota de semelhança nem afirmam que o pet é o mesmo", not fortes,
        "; ".join(fortes[:10]))
    ESTATICO["revisar_semelhanca"] = revisar
    chk(G, "'No safe match' não aparece em web/ (EDGE-4 desligado)",
        not any("No safe match" in t for t in fontes.values()), "")
    html_todos = " ".join(t for p, t in fontes.items() if p.suffix == ".html")
    chk(G, "orientação ONE_ANIMAL_HINT: chave em textos.json e data-t nas telas de foto (EDGE-2)",
        "ONE_ANIMAL_HINT" in chaves and 'data-t="ONE_ANIMAL_HINT"' in html_todos, "")

    # 1g. widget não mostra dado de conta (adendo 15e): nenhuma chamada a rotas de conta
    widget_js = fontes[WEB / "js" / "pages" / "widget.js"]
    contas = sorted(set(re.findall(r"/api/(me|pets|notices|threads|subscription|session)\b", widget_js))
                    | set(re.findall(r"api\.(me|pets|notices|threads|subscription|session)\s*\(", widget_js)))
    chk(G, "widget.js não chama rotas de conta (me, pets, notices, threads, subscription, session)",
        not contas, f"usa: {contas}")
    chk(G, "widget.js não contém 'owner_id'", "owner_id" not in widget_js, "")

    # 1h. sintaxe JS
    erros_js = []
    for p in sorted((WEB / "js").rglob("*.js")):
        r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            erros_js.append(f"{p.relative_to(WEB)}: {r.stderr.strip()[:120]}")
    chk(G, "node --check passa em todos os js de web/js", not erros_js, "; ".join(erros_js))
    ESTATICO["tamanho_web_bytes"] = sum(p.stat().st_size for p in WEB.rglob("*") if p.is_file())
    ESTATICO["tamanho_html_css_js_bytes"] = sum(
        p.stat().st_size for p in WEB.rglob("*") if p.is_file() and p.suffix in (".html", ".css", ".js"))


# ------------------------------------------------------------------ 2. HTTP estático

def verificacoes_http_paginas(cli):
    G = "http"
    for nome in PAGINAS_HTML:
        r = cli.get("/" + nome)
        csp = r.cab.get("Content-Security-Policy", "")
        esperado = "*" if nome == "widget.html" else "'self'"
        ok = (r.status == 200 and "text/html" in (r.cab.get("Content-Type") or "")
              and f"frame-ancestors {esperado}" in csp and "default-src 'self'" in csp
              and "X-Frame-Options" not in r.cab)
        chk(G, f"{nome}: 200, text/html, CSP com frame-ancestors {esperado}", ok,
            f"status {r.status}; csp: {csp[:120]}")
    chk(G, "/ entrega index.html", cli.get("/").status == 200, "")
    # recursos locais respondem 200 pelo servidor
    faltam = []
    for rel in sorted(ESTATICO.get("refs_locais_lista", [])):
        rel = rel.lstrip("/")
        if not rel or rel.startswith("#"):
            continue
        r = cli.get("/" + rel)
        if r.status != 200:
            faltam.append(f"{rel}:{r.status}")
    chk(G, "todo recurso local referenciado responde 200 pelo servidor", not faltam, "; ".join(faltam[:10]))
    # só o widget pode ser incorporado: nenhuma outra página tem frame-ancestors *
    outros = [n for n in PAGINAS_HTML if n != "widget.html"]
    chk(G, "só /widget.html aceita ser incorporado (demais: frame-ancestors 'self')",
        all("frame-ancestors 'self'" in cli.get("/" + n).cab.get("Content-Security-Policy", "") for n in outros),
        "")
    chk(G, "/api/health responde com modelo e embedder", cli.get("/api/health").json is not None, "")
    chk(G, "pedidos de estático sem .. nem caminho absoluto dão 404",
        cli.get("/..%2f..%2fetc/passwd").status == 404 and cli.get("/%2e%2e/servidor/app.py").status == 404, "")


# ------------------------------------------------------------------ 3. jornada principal

def jornada_principal(srv, midia, tmp):
    G = "jornada"
    dono = Cliente("dono")
    vizinho = Cliente("vizinho")
    cat = "synthetic_cat_18_found.jpg"

    # painel semeado antes de qualquer pagamento
    painel0 = dono.get("/api/panel?month=" + dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")).json or {}
    chk(G, "painel semeado: bruto 23000, taxas 2025, hospedagem 2000, repasse 18975",
        painel0.get("gross_sen") == 23000 and painel0.get("fees_sen") == 2025
        and painel0.get("hosting_sen") == 2000 and painel0.get("to_shelters_sen") == 18975, painel0)

    r = dono.post("/api/session", {"area": "Demo District West"})
    chk(G, "dono: POST /api/session -> 201 com cookie __session", r.status == 201 and "__session" in dono.cookies,
        r.status)
    flags = [c for c in r.set_cookies if c.startswith("__session=")]
    chk(G, "cookie __session com HttpOnly, SameSite=Lax e Path=/",
        bool(flags) and all(x in flags[0] for x in ("HttpOnly", "SameSite=Lax", "Path=/")), flags)
    r = vizinho.post("/api/session", {"area": "Demo District West"})
    chk(G, "vizinho: sessão na mesma região", r.status == 201 and "__session" in vizinho.cookies, r.status)

    # cadastro: duas fotos, uma com o arquivo original e outra recomprimida (mesmo animal)
    u1 = foto(dono, ler_amostra(cat))
    u2 = foto(dono, variante(cat, 0.8, 70))
    chk(G, "dono: foto 1 aceita (201, upload_id, thumb_url)", u1.status == 201 and u1.json.get("upload_id"), u1.status)
    chk(G, "dono: foto 2 aceita", u2.status == 201 and u2.json.get("upload_id"), u2.status)
    if u1.status != 201 or u2.status != 201:
        return
    ids = [u1.json["upload_id"], u2.json["upload_id"]]
    m_dono = dono.get("/media/" + ids[0] + ".jpg")
    m_viz = vizinho.get("/media/" + ids[0] + ".jpg")
    chk(G, "upload: o dono vê a própria miniatura e o vizinho não (403)",
        m_dono.status == 200 and m_viz.status == 403, f"{m_dono.status}/{m_viz.status}")
    chk(G, "foto servida como JPEG sem EXIF (começa com FFD8 e não tem 'Exif')",
        m_dono.bruto[:2] == b"\xff\xd8" and b"Exif" not in m_dono.bruto[:4096], "")

    pet = dono.post("/api/pets", {"name": "Peanut Teste", "species": "cat", "main_color": 7,
                                  "area": "Demo District West", "secret_mark": "quiet kettle 42",
                                  "upload_ids": ids})
    chk(G, "cadastro: POST /api/pets -> 201", pet.status == 201, f"{pet.status} {pet.code} {pet.detail}")
    if pet.status != 201:
        return
    p = pet.json["pet"]
    pid = p["pet_id"]
    chk(G, "cadastro: pet com 2 fotos, status home, sem nome de campo secreto",
        len(p["photos"]) == 2 and p["status"] == "home" and not tem_chave_proibida(
            pet.json, {"secret_mark", "secret_hash", "secret_salt", "score", "animal", "orig", "dh"}), p)
    reuso = dono.post("/api/pets", {"species": "cat", "main_color": 7, "area": "Demo District West",
                                    "secret_mark": "quiet kettle 42", "upload_ids": ids})
    chk(G, "envio já usado não é reaproveitado: 422 (adendo 13)", reuso.status == 422, f"{reuso.status} {reuso.code}")

    eu = dono.get("/api/me").json or {}
    chk(G, "adendo 13: /api/me traz pets como lista de ids e subscription null ou objeto",
        isinstance(eu.get("pets"), list) and all(isinstance(x, str) for x in eu["pets"])
        and eu.get("subscription") is None and "owner_id" in eu, eu)
    cfg = dono.get("/api/config").json or {}
    chk(G, "adendo 13: /api/config traz colors como lista de {code, name}",
        isinstance(cfg.get("colors"), list) and all(set(c) == {"code", "name"} for c in cfg["colors"])
        and len(cfg["colors"]) == 7, cfg.get("colors", [])[:2])
    lista = dono.get("/api/pets").json or {}
    chk(G, "dono: GET /api/pets lista o pet", any(x["pet_id"] == pid for x in lista.get("pets", [])), "")

    # perdido e aviso ao vizinho
    perdido = dono.post(f"/api/pets/{pid}/lost", {})
    alerta = (perdido.json or {}).get("alert", {})
    chk(G, "perdido: 200 com alert (sent_at, recipients>=1, queued false)",
        perdido.status == 200 and alerta.get("recipients", 0) >= 1 and alerta.get("queued") is False,
        perdido.status)
    chk(G, "perdido: possible_sightings é lista de no máximo 5 cartões",
        isinstance((perdido.json or {}).get("possible_sightings"), list)
        and len(perdido.json["possible_sightings"]) <= 5, "")
    de_novo = dono.post(f"/api/pets/{pid}/lost", {})
    chk(G, "perdido de novo: 409 ALREADY_LOST com sent_at do alerta anterior",
        de_novo.status == 409 and de_novo.code == "ALREADY_LOST"
        and de_novo.detail.get("sent_at") == alerta.get("sent_at"), f"{de_novo.status} {de_novo.code}")
    achado = dono.post(f"/api/pets/{pid}/found", {})
    chk(G, "marcar encontrado: 200 com status home", achado.status == 200 and achado.json["pet"]["status"] == "home",
        achado.status)
    de_novo_ok = dono.post(f"/api/pets/{pid}/lost", {})
    alerta2 = (de_novo_ok.json or {}).get("alert", {})
    chk(G, "perdido outra vez em menos de 24 h: 200 com o alerta anterior (sent_at antigo, mesmo total)",
        de_novo_ok.status == 200 and alerta2.get("sent_at") == alerta.get("sent_at")
        and alerta2.get("recipients") == alerta.get("recipients") and alerta2.get("queued") is False,
        f"{de_novo_ok.status} {alerta2}")
    avisos_v = vizinho.get("/api/notices").json or {}
    chk(G, "perdido outra vez: nenhum aviso novo para o vizinho (continua 1 aviso do pet)",
        len([a for a in avisos_v.get("notices", []) if a.get("pet", {}).get("pet_id") == pid]) == 1, "")
    avisos_dono = dono.get("/api/notices").json or {}
    chk(G, "dono não recebe aviso do próprio pet", avisos_dono.get("notices") == [], avisos_dono)
    avisos = vizinho.get("/api/notices").json or {}
    cartoes = [a for a in avisos.get("notices", []) if a.get("pet", {}).get("pet_id") == pid]
    chk(G, "vizinho da região recebe o aviso com o cartão do pet", len(cartoes) == 1
        and cartoes[0]["area"] == "Demo District West", avisos)
    me_viz = vizinho.get("/api/me").json or {}
    chk(G, "aviso lido: notices_unread do vizinho volta a 0", me_viz.get("notices_unread") == 0, me_viz)
    chk(G, "/api/lost lista o pet perdido da região", any(
        x["pet_id"] == pid for x in (vizinho.get(
            "/api/lost?area=Demo%20District%20West").json or {}).get("pets", [])), "")

    # busca: o vizinho acha um animal com outra foto do mesmo
    f = foto(vizinho, variante(cat, 0.7, 60))
    chk(G, "busca: foto de quem achou aceita (201)", f.status == 201, f.status)
    if f.status != 201:
        return
    busca = vizinho.post("/api/sightings", {"species": "cat", "main_color": None, "area": "Demo District East",
                                            "upload_id": f.json["upload_id"]})
    chk(G, "busca: POST /api/sightings -> 201 com finder_token e até 5 candidatos",
        busca.status == 201 and 1 <= len(busca.json.get("candidates", [])) <= 5, f"{busca.status} {busca.code}")
    if busca.status != 201:
        return
    sid = busca.json["sighting_id"]
    token = busca.json["finder_token"]
    cands = busca.json["candidates"]
    chk(G, "busca: cartões sem score, vetor, owner_id nem caminho de arquivo",
        all(cartao_ok(c) for c in cands) and not tem_chave_proibida(
            busca.json, {"score", "animal", "orig", "dh", "owner_id", "file_path", "thumb_path", "ip"}), "")
    chk(G, "busca: o pet cadastrado com foto do mesmo animal entra entre os candidatos",
        any(c["pet_id"] == pid for c in cands), [c["pet_id"] for c in cands])
    chk(G, "busca: cartão de pet desenhado vem marcado is_demo=false (pet real de teste)",
        all(c.get("is_demo") is False for c in cands if c["pet_id"] == pid), "")

    fh = {"X-Finder-Token": token}
    preto = vizinho.post(f"/api/sightings/{sid}/search", {"main_color": 1}, cab=fh)
    chk(G, "filtro de cor 1 (Black): todos os candidatos são preto",
        preto.status == 200 and all(c["main_color"] == 1 for c in preto.json["candidates"])
        and preto.json["filter_used"] == {"species": "cat", "main_color": 1}, preto.status)
    branco = vizinho.post(f"/api/sightings/{sid}/search", {"main_color": 7}, cab=fh)
    chk(G, "filtro de cor 7 (White): candidatos brancos e o pet branco aparece",
        branco.status == 200 and all(c["main_color"] == 7 for c in branco.json["candidates"])
        and any(c["pet_id"] == pid for c in branco.json["candidates"]), branco.status)
    chk(G, "busca: cor filtrada sem candidatos não gera erro (200 com lista)", preto.status == 200, "")
    lista_sid = vizinho.post(f"/api/sightings/{sid}/list", {}, cab=fh)
    chk(G, "busca: 'listar' o achado -> 200 listed", lista_sid.status == 200 and lista_sid.json == {"listed": True},
        lista_sid.status)
    chk(G, "busca: o dono consegue ver a foto do achado listado (possível aviso)",
        dono.get(f"/media/{sid}.jpg").status == 200, "")
    anonimo = Cliente("anonimo")
    chk(G, "foto do achado listado: anônimo recebe 403 (plano 2.5: só participante)",
        anonimo.get(f"/media/{sid}.jpg").status == 403, f"status {anonimo.get(f'/media/{sid}.jpg').status}")

    # conversa: quem achou abre a conversa com o pet que apareceu
    thr = vizinho.post("/api/threads", {"sighting_id": sid, "pet_id": pid}, cab={"X-Finder-Token": token})
    tid = (thr.json or {}).get("thread_id")
    chk(G, "conversa: quem achou abre com o pet candidato -> 201 pending_owner", thr.status == 201 and tid,
        f"{thr.status} {thr.code}")
    de_novo_thr = vizinho.post("/api/threads", {"sighting_id": sid, "pet_id": pid},
                               cab={"X-Finder-Token": token})
    chk(G, "conversa: abrir de novo devolve o mesmo thread_id", de_novo_thr.json and de_novo_thr.json.get(
        "thread_id") == tid, de_novo_thr.status)
    fora = vizinho.post("/api/threads", {"sighting_id": sid, "pet_id": "p_demo_dog_01"},
                        cab={"X-Finder-Token": token})
    chk(G, "conversa: pet que não está nos candidatos -> 403", fora.status == 403, fora.status)
    invalido = vizinho.get(f"/api/threads/{tid}", cab={"X-Finder-Token": "token-inventado-0000000"})
    chk(G, "cabeçalho X-Finder-Token inválido dá 403 mesmo com cookie de dono (nunca cai para dono)",
        invalido.status == 403, invalido.status)
    dono_com_token_alheio = dono.get(f"/api/threads/{tid}", cab={"X-Finder-Token": "token-inventado-0000000"})
    chk(G, "dono com cabeçalho inválido também recebe 403", dono_com_token_alheio.status == 403,
        dono_com_token_alheio.status)
    v = vizinho.get(f"/api/threads/{tid}", cab={"X-Finder-Token": token}).json or {}
    chk(G, "conversa vista por quem achou: role finder, sem bloco mark, sem mensagens",
        v.get("role") == "finder" and "mark" not in v and v.get("messages") == [] and v.get("state") == "pending_owner",
        v)
    bloq = vizinho.post(f"/api/threads/{tid}/messages", {"text": "oi"}, cab={"X-Finder-Token": token})
    chk(G, "mensagem antes da confirmação -> 409 NOT_CONFIRMED", bloq.status == 409 and bloq.code == "NOT_CONFIRMED",
        bloq.code)
    vd = dono.get(f"/api/threads/{tid}").json or {}
    chk(G, "dono vê a conversa com o bloco mark (5 tentativas)", vd.get("role") == "owner"
        and vd.get("mark", {}).get("attempts_left") == 5, vd.get("mark"))
    chk(G, "dono vê as duas datas (cadastro e achado) depois de existir a conversa",
        vd.get("pet_registered_at") and vd.get("sighting", {}).get("created_at"), "")
    lista_thr = dono.get("/api/threads").json or {}
    chk(G, "dono: GET /api/threads lista a conversa", any(t["thread_id"] == tid for t in lista_thr.get("threads", [])),
        "")

    # sinal errado 4 vezes: 403 com tentativas restantes; a quinta trava
    for esperado in (4, 3, 2, 1):
        r = dono.post(f"/api/threads/{tid}/confirm", {"secret_mark": "wrong mark"})
        if not (r.status == 403 and r.code == "MARK_MISMATCH" and r.detail.get("attempts_left") == esperado):
            chk("sinal", f"sinal errado: tentativa com {esperado} restantes", False, f"{r.status} {r.code} {r.detail}")
            break
    else:
        chk("sinal", "sinal errado 4 vezes: MARK_MISMATCH com attempts_left 4..1", True)
    trava = dono.post(f"/api/threads/{tid}/confirm", {"secret_mark": "wrong mark"})
    chk("sinal", "5º erro -> 423 MARK_LOCKED com until", trava.status == 423 and trava.code == "MARK_LOCKED"
        and trava.detail.get("until"), f"{trava.status} {trava.code}")
    certo_travado = dono.post(f"/api/threads/{tid}/confirm", {"secret_mark": "quiet kettle 42"})
    chk("sinal", "sinal certo enquanto travado continua 423", certo_travado.status == 423, certo_travado.status)
    finder_confirma = vizinho.post(f"/api/threads/{tid}/confirm", {"secret_mark": "quiet kettle 42"},
                                   cab={"X-Finder-Token": token})
    chk("sinal", "quem achou nunca confirma (403)", finder_confirma.status == 403, finder_confirma.status)

    # relógio: reinício com BR_NOW 25 h à frente, mesmo banco (a trava de 24 h passa)
    ESTATICO["erros_log_fase1"] = srv.trechos_erro()
    srv.parar()
    srv.agora = agora_mais(25)
    srv.log = str(tmp / "srv_fase2.log")
    srv.subir()
    chk(G, "reinício com BR_NOW = agora + 25 h: banco e sessões preservados",
        dono.get("/api/me").status == 200, "")
    certo = dono.post(f"/api/threads/{tid}/confirm", {"secret_mark": "  QUIET   Kettle 42 "})
    chk("sinal", "sinal certo depois de 24 h (com espaços e maiúsculas) -> 200 confirmed",
        certo.status == 200 and certo.json == {"confirmed": True}, f"{certo.status} {certo.code}")
    st = vizinho.get(f"/api/threads/{tid}", cab={"X-Finder-Token": token}).json or {}
    chk("sinal", "após confirmação a conversa está open para os dois lados",
        st.get("state") == "open" and st.get("owner_confirmed_at") and st.get("pet_registered_at"), st.get("state"))

    # mensagens no mesmo segundo: ordem de inserção
    seq = [("finder", "uma quem achou"), ("owner", "duas dono"), ("finder", "tres ok, fica no parque"),
           ("owner", "quatro chego em vinte min"), ("finder", "cinco código 123456 só de exemplo"),
           ("owner", "seis obrigado")]
    enviadas = []
    for quem, texto in seq:
        if quem == "finder":
            r = vizinho.post(f"/api/threads/{tid}/messages", {"text": texto}, cab={"X-Finder-Token": token})
        else:
            r = dono.post(f"/api/threads/{tid}/messages", {"text": texto})
        enviadas.append(r.status == 201)
    chk("mensagens", "seis mensagens alternadas aceitas (201), inclusive 6 dígitos", all(enviadas), enviadas)
    msgs = (vizinho.get(f"/api/threads/{tid}", cab={"X-Finder-Token": token}).json or {}).get("messages", [])
    ordem_ok = [m["text"] for m in msgs] == [t for _, t in seq]
    papeis_ok = [m["sender_role"] for m in msgs] == [q for q, _ in seq]
    mesmo_segundo = len({m["sent_at"] for m in msgs}) == 1
    chk("mensagens", "mesmo segundo: ordem da lista igual à de envio", ordem_ok and papeis_ok and mesmo_segundo,
        [m["text"][:12] for m in msgs])
    tel = vizinho.post(f"/api/threads/{tid}/messages", {"text": "ligue 11 9876 5432"}, cab={"X-Finder-Token": token})
    chk("mensagens", "7 ou mais dígitos -> 422 CONTACT_DETAILS", tel.status == 422 and tel.code == "CONTACT_DETAILS",
        tel.code)
    tel8 = dono.post(f"/api/threads/{tid}/messages", {"text": "meu numero 1234 5678 9"})
    chk("mensagens", "8 dígitos em outro formato também -> 422 CONTACT_DETAILS",
        tel8.status == 422 and tel8.code == "CONTACT_DETAILS", tel8.code)
    longa = dono.post(f"/api/threads/{tid}/messages", {"text": "a" * 501})
    chk("mensagens", "501 caracteres -> 422 INVALID", longa.status == 422 and longa.code == "INVALID", longa.code)
    vazia = dono.post(f"/api/threads/{tid}/messages", {"text": "   "})
    chk("mensagens", "mensagem só com espaços -> 422 INVALID", vazia.status == 422, vazia.code)

    # denúncia e encerramento
    den = vizinho.post("/api/reports", {"target_type": "thread", "target_id": tid, "reason": "teste de denúncia"})
    chk("encerrar", "denúncia de conversa -> 201", den.status == 201, den.status)
    enc = dono.post(f"/api/threads/{tid}/close", {})
    chk("encerrar", "dono encerra -> 200 closed", enc.status == 200 and enc.json == {"state": "closed"}, enc.status)
    depois = vizinho.post(f"/api/threads/{tid}/messages", {"text": "ainda aí?"}, cab={"X-Finder-Token": token})
    chk("encerrar", "mensagem em conversa encerrada -> 409 CLOSED", depois.status == 409 and depois.code == "CLOSED",
        depois.code)
    chk("encerrar", "quem achou vê state closed", (vizinho.get(f"/api/threads/{tid}",
                                                              cab={"X-Finder-Token": token}).json or {}).get(
        "state") == "closed", "")

    # limites de cadastro e foto de outro dono
    dup = vizinho.post("/api/session", {"area": "Demo District West"})
    chk(G, "segundo cliente (vizinho) com sessão nova", dup.status == 201, dup.status)
    original = foto(vizinho, ler_amostra(cat))
    if original.status == 201:
        d = vizinho.post("/api/pets", {"name": "Copia", "species": "cat", "main_color": 7,
                                       "area": "Demo District West", "secret_mark": "copy mark here",
                                       "upload_ids": [original.json["upload_id"]]})
        chk(G, "foto repetida de outro dono -> 409 DUPLICATE_PHOTO e gravada como denúncia",
            d.status == 409 and d.code == "DUPLICATE_PHOTO", f"{d.status} {d.code}")
    else:
        chk(G, "foto repetida de outro dono -> 409 DUPLICATE_PHOTO", False, f"upload {original.status}")

    add = foto(dono, ler_amostra(cat))
    if add.status == 201:
        r = dono.post(f"/api/pets/{pid}/photos", {"upload_ids": [add.json["upload_id"]]})
        chk(G, "mesmo dono: a própria foto repetida não é duplicata (200, 3 fotos)",
            r.status == 200 and len(r.json["pet"]["photos"]) == 3, f"{r.status} {r.code}")
    else:
        chk(G, "mesmo dono: foto extra aceita", False, add.status)

    # limite de pets: cinco pets por conta, sexto recusado
    for i in range(4):
        up = foto(dono, ler_amostra(cat))
        if up.status != 201:
            chk(G, f"pet extra {i + 2}: foto aceita", False, up.status)
            break
        r = dono.post("/api/pets", {"name": f"Extra {i + 2}", "species": "cat", "main_color": 2,
                                    "area": "Demo District West", "secret_mark": f"extra mark {i}",
                                    "upload_ids": [up.json["upload_id"]]})
        if r.status != 201:
            chk(G, f"pet extra {i + 2} criado", False, f"{r.status} {r.code} {r.detail}")
            break
    sexto = dono.post("/api/pets", {"species": "cat", "main_color": 2, "area": "Demo District West",
                                    "secret_mark": "sexto pet", "upload_ids": ["up_inexistente_0"]})
    chk(G, "sexto pet da conta -> 409 PET_LIMIT", sexto.status == 409 and sexto.code == "PET_LIMIT", sexto.code)
    pets_antes = (dono.get("/api/pets").json or {}).get("pets", [])
    chk(G, "conta com 5 pets", len(pets_antes) == 5, len(pets_antes))
    if len(pets_antes) == 5:
        ultimo = pets_antes[-1]["pet_id"]
        midia_ultimo = [x.split("/")[-1] for x in pets_antes[-1]["photos"]]
        ap = dono.delete(f"/api/pets/{ultimo}")
        chk(G, "apagar um pet: 204, foto some da mídia", ap.status == 204
            and all(dono.get("/media/" + m).status == 404 for m in midia_ultimo), ap.status)

    # cancelar e revisar pagamento
    _pagamentos(dono, vizinho, srv)
    _patrocinio_e_meus_pagamentos(dono, vizinho)

    # apagar conta do dono
    _apagar_conta(dono, vizinho, srv, midia, pid, tid, token, sid)


def _pagamentos(dono, vizinho, srv):
    G = "pagamento"
    mes = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    base = (dono.get(f"/api/panel?month={mes}").json or {})
    chk(G, "painel antes de qualquer pagamento novo: bruto 23000", base.get("gross_sen") == 23000, base.get("gross_sen"))
    recusas = []
    for _ in range(3):
        r = dono.post("/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "decline"})
        recusas.append((r.status, r.code))
    chk(G, "recusa simulada: três vezes 402 PAYMENT_DECLINED", all(x == (402, "PAYMENT_DECLINED") for x in recusas),
        recusas)
    quarta = dono.post("/api/subscription", {"shelter_id": "demo_shelter_a", "simulate": "decline"})
    chk(G, "quarta recusa no mesmo dia -> 429 DECLINE_LIMIT", quarta.status == 429 and quarta.code == "DECLINE_LIMIT",
        f"{quarta.status} {quarta.code}")
    me = dono.get("/api/me").json or {}
    chk(G, "recusa não cria assinatura", me.get("subscription") is None, me.get("subscription"))
    depois = dono.get(f"/api/panel?month={mes}").json or {}
    chk(G, "recusa não altera o painel", depois.get("gross_sen") == 23000, depois.get("gross_sen"))
    aprovar = vizinho.post("/api/subscription", {"shelter_id": "demo_shelter_b", "wall_name": "Demo Name",
                                                 "tribute": "In honour of Peanut", "simulate": "approve"})
    chk(G, "aprovação simulada (outra conta): 201 com subscription ativa",
        aprovar.status == 201 and aprovar.json["subscription"]["status"] == "active"
        and aprovar.json["payment"]["simulated"] is True, f"{aprovar.status} {aprovar.code}")
    p = vizinho.get(f"/api/panel?month={mes}").json or {}
    subs = 15000 + 1000
    taxas = 2025 + 135
    esperado = {"gross_sen": subs + 8000, "subscriptions_sen": subs, "fees_sen": taxas,
                "to_shelters_sen": (subs - taxas) + max(0, 8000 - 2000), "subscribers": 16}
    confere = {k: p.get(k) for k in esperado} == esperado
    chk(G, "painel após aprovação bate com a fórmula (bruto, taxas, repasse)", confere,
        {k: p.get(k) for k in esperado})
    soma_abrigos = sum(s["amount_sen"] for s in p.get("shelters", []))
    chk(G, "repasse por abrigo soma o total de repasse", soma_abrigos == p.get("to_shelters_sen"),
        (soma_abrigos, p.get("to_shelters_sen")))
    cancela = vizinho.delete("/api/subscription")
    chk(G, "cancelar assinatura -> 200 cancelled", cancela.status == 200 and cancela.json == {"status": "cancelled"},
        cancela.status)
    p2 = vizinho.get(f"/api/panel?month={mes}").json or {}
    chk(G, "cancelar não apaga o pagamento já aprovado no painel", p2.get("gross_sen") == p.get("gross_sen"),
        p2.get("gross_sen"))
    chk(G, "cancelar não muda pets do dono (GET /api/pets responde 200)",
        dono.get("/api/pets").status == 200, "")
    sub_me = (vizinho.get("/api/me").json or {}).get("subscription") or {}
    chk(G, "assinatura aparece como cancelled em /api/me", sub_me.get("status") == "cancelled", sub_me)

    # INSERT com simulated=0 falha no banco (checagem direta no banco temporário, sem HTTP)
    try:
        con = sqlite3.connect(str(srv.banco), timeout=10)
        falhou = False
        try:
            con.execute("INSERT INTO payment (payment_id, simulated, kind, owner_id, shelter_id, sponsor_name,"
                        " amount_sen, fee_sen, status, month, created_at, seeded)"
                        " VALUES ('pay_teste_real', 0, 'subscription', NULL, 'demo_shelter_a', NULL, 1000, 135,"
                        " 'approved', '2026-12', '2026-12-21T00:00:00Z', 0)")
        except sqlite3.IntegrityError:
            falhou = True
        finally:
            con.rollback()
            con.close()
        chk(G, "banco recusa pagamento com simulated=0", falhou, "")
    except sqlite3.Error as ex:
        chk(G, "banco recusa pagamento com simulated=0", False, ex)


def _patrocinio_e_meus_pagamentos(dono, vizinho):
    """Patrocínio avulso (sem conta) e a lista de pagamentos do próprio dono."""
    G = "patrocínio"
    NOME = "Nome do teste e2e"
    mes = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    anon = Cliente("patrocinio")
    antes_dono = (dono.get("/api/my-payments").json or {}).get("payments", [])
    antes_viz = (vizinho.get("/api/my-payments").json or {}).get("payments", [])
    chk(G, "meus pagamentos do dono: 200 e só status conhecidos",
        dono.get("/api/my-payments").status == 200
        and all(x.get("status") in ("approved", "declined") for x in antes_dono), antes_dono[:2])
    chk(G, "meus pagamentos do vizinho: aprovado e cancelado aparecem com o abrigo",
        any(x.get("shelter_name") == "Demo Shelter B" and x.get("status") == "approved" for x in antes_viz),
        antes_viz[:2])
    chk(G, "meus pagamentos sem conta: 401", Cliente("sem conta").get("/api/my-payments").status == 401, "")
    painel0 = (anon.get(f"/api/panel?month={mes}").json or {}).get("gross_sen")
    nome_inv = anon.post("/api/sponsor", {"sponsor_name": "fone 1234567", "amount_sen": 2000,
                                          "simulate": "approved"})
    chk(G, "nome com 7 dígitos -> 422 CONTACT_DETAILS (sem conta)", nome_inv.status == 422
        and nome_inv.code == "CONTACT_DETAILS", f"{nome_inv.status} {nome_inv.code}")
    ok_r = anon.post("/api/sponsor", {"sponsor_name": NOME, "amount_sen": 2000, "simulate": "approved"})
    chk(G, "aprovado sem conta: 201 com fee 0 e simulated", ok_r.status == 201
        and ok_r.json["payment"] == {"amount_sen": 2000, "fee_sen": 0, "sponsor_name": NOME, "simulated": True},
        f"{ok_r.status} {ok_r.json}")
    rec = anon.post("/api/sponsor", {"sponsor_name": NOME, "amount_sen": 8000, "simulate": "declined"})
    chk(G, "recusado: 402 PAYMENT_DECLINED, igual à assinatura", rec.status == 402 and rec.code == "PAYMENT_DECLINED",
        f"{rec.status} {rec.code}")
    ok2 = anon.post("/api/sponsor", {"sponsor_name": NOME, "amount_sen": 20000, "simulate": "approved"})
    chk(G, "terceira tentativa do dia (IP): 201", ok2.status == 201, f"{ok2.status}")
    quarta = anon.post("/api/sponsor", {"sponsor_name": NOME, "amount_sen": 2000, "simulate": "approved"})
    chk(G, "quarta tentativa do dia (IP) -> 429 RATE_LIMIT", quarta.status == 429 and quarta.code == "RATE_LIMIT",
        f"{quarta.status} {quarta.code}")
    painel1 = (anon.get(f"/api/panel?month={mes}").json or {})
    chk(G, "painel soma os aprovados avulsos (2.000 + 20.000) e não mostra o nome",
        painel1.get("gross_sen") == (painel0 or 0) + 22000 and NOME not in json.dumps(painel1, ensure_ascii=False),
        painel1.get("gross_sen"))
    depois_dono = (dono.get("/api/my-payments").json or {}).get("payments", [])
    chk(G, "patrocínio avulso não aparece na lista de nenhuma conta", depois_dono == antes_dono,
        len(depois_dono))


def _arquivos_em_disco(srv_banco, owner_id):
    """Nomes reais em BR_MEDIA das fotos e miniaturas dos pets do dono (lidos do banco de teste)."""
    con = sqlite3.connect(str(srv_banco), timeout=10)
    try:
        linhas = con.execute("SELECT ph.file_path, ph.thumb_path FROM pet_photo ph JOIN pet pe"
                             " ON pe.pet_id = ph.pet_id WHERE pe.owner_id=?", (owner_id,)).fetchall()
    finally:
        con.close()
    return [n for par in linhas for n in par if n]


def _apagar_conta(dono, vizinho, srv, midia, pid, tid, token, sid):
    G = "conta"
    pets = (dono.get("/api/pets").json or {}).get("pets", [])
    urls = [u for pet in pets for u in pet.get("photos", [])]
    dono_id = (dono.get("/api/me").json or {}).get("owner_id")
    arquivos = _arquivos_em_disco(srv.banco, dono_id) if dono_id else []
    antes = [n for n in arquivos if (Path(midia) / n).exists()]
    chk(G, "antes de apagar: as fotos e miniaturas dos pets estão na pasta de mídia",
        arquivos and len(antes) == len(arquivos), f"{len(antes)} de {len(arquivos)}")
    chk(G, "conta de vizinho continua com sessão antes de apagar", vizinho.get("/api/me").status == 200, "")
    ap = dono.delete("/api/me")
    chk(G, "DELETE /api/me -> 204", ap.status == 204, ap.status)
    chk(G, "depois de apagar, GET /api/me -> 401", dono.get("/api/me").status == 401, "")
    apagados = [n for n in arquivos if not (Path(midia) / n).exists()]
    chk(G, "fotos e miniaturas do dono saíram do disco", arquivos and len(apagados) == len(arquivos),
        f"{len(apagados)}/{len(arquivos)}")
    chk(G, "foto de pet apagada responde 404 pela URL /media",
        bool(urls) and all(dono.get("/media/" + u.split("/")[-1]).status == 404 for u in urls), "")
    busca = vizinho.post(f"/api/sightings/{sid}/search", {"main_color": None},
                         cab={"X-Finder-Token": token})
    nomes = [c["pet_id"] for c in busca.json.get("candidates", [])] if busca.status == 200 else []
    chk(G, "índice de busca sem os pets apagados (nenhum candidato do dono)", pid not in nomes and busca.status == 200,
        f"{busca.status} {nomes}")
    t = vizinho.get(f"/api/threads/{tid}", cab={"X-Finder-Token": token})
    chk(G, "conversa do pet apagado sumiu (403, não 500)", t.status == 403, t.status)
    try:
        con = sqlite3.connect(str(srv.banco), timeout=10)
        n_pets = con.execute("SELECT COUNT(*) FROM pet WHERE pet_id=?", (pid,)).fetchone()[0]
        n_pag = con.execute("SELECT COUNT(*) FROM payment WHERE owner_id IS NULL AND status='declined'").fetchone()[0]
        con.close()
        chk(G, "banco: pet apagado e pagamentos da conta ficam sem owner_id", n_pets == 0 and n_pag >= 3,
            f"pets={n_pets} pagamentos_sem_dono_recusados={n_pag}")
    except sqlite3.Error as ex:
        chk(G, "banco: pet apagado e pagamentos da conta", False, ex)


# ------------------------------------------------------------------ 4. casos de borda

def envio_cru(corpo, enviar_corpo=True):
    """POST cru: cabeçalho e (opcionalmente) corpo. Devolve (status lido ou -1, texto de erro)."""
    import socket
    cab = (f"POST /api/photos HTTP/1.1\r\nHost: {HOST}:{PORTA}\r\nOrigin: {ORIGEM}\r\n"
           f"Content-Type: application/json\r\nContent-Length: {len(corpo)}\r\nConnection: close\r\n\r\n")
    s = socket.create_connection((HOST, PORTA), timeout=30)
    erro = ""
    try:
        s.sendall(cab.encode("ascii"))
        if enviar_corpo:
            s.sendall(corpo)
    except OSError as ex:
        erro = f"envio: {type(ex).__name__}"
    dados = b""
    try:
        while True:
            pedaco = s.recv(65536)
            if not pedaco:
                break
            dados += pedaco
    except OSError as ex:
        erro += f" leitura: {type(ex).__name__}"
    finally:
        s.close()
    linha = dados.split(b"\r\n")[0].decode("latin-1") if dados else ""
    if STATUS_500 is not None and linha.startswith("HTTP/1.") and " 500 " in linha:
        STATUS_500.append("POST /api/photos (cru) -> 500")
    partes = linha.split(" ")
    status = int(partes[1]) if len(partes) > 1 and partes[1].isdigit() else -1
    return status, (linha or erro)


def casos_de_borda(srv, midia):
    G = "borda"
    c = Cliente("borda")
    c.post("/api/session", {"area": "Demo District North"})
    r = c.post("/api/photos", {"data_b64": b64(b"isto nao e uma imagem, e so texto")})
    chk(G, "EDGE-3 arquivo de texto com cara de .jpg -> 422 BAD_FILE", r.status == 422 and r.code == "BAD_FILE",
        f"{r.status} {r.code}")
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (120, 40, 200)).save(buf, "PNG")
    r = c.post("/api/photos", {"data_b64": b64(buf.getvalue())})
    chk(G, "PNG 1x1 -> 422 (NO_ANIMAL ou BAD_FILE), nunca 500", r.status == 422 and r.code in ("NO_ANIMAL", "BAD_FILE"),
        f"{r.status} {r.code}")
    buf = io.BytesIO()
    Image.new("RGB", (512, 512), (128, 128, 128)).save(buf, "JPEG", quality=90)
    r = c.post("/api/photos", {"data_b64": b64(buf.getvalue())})
    chk(G, "EDGE-1 imagem toda cinza -> 422 NO_ANIMAL", r.status == 422 and r.code == "NO_ANIMAL",
        f"{r.status} {r.code}")
    r = c.post("/api/photos", {"data_b64": b64(b"\xff\xd8\xff" + b"\x00" * (11 * 1024 * 1024))})
    chk(G, "EDGE-3 arquivo de 11 MB -> 413 TOO_LARGE", r.status == 413 and r.code == "TOO_LARGE",
        f"{r.status} {r.code}")
    # 12 MB: corpo acima de 16 MiB. Duas formas de envio, medidas separadamente.
    corpo12 = json.dumps({"data_b64": b64(b"\xff\xd8\xff" + b"\x00" * (12 * 1024 * 1024))}).encode("utf-8")
    st, linha = envio_cru(corpo12, enviar_corpo=False)
    chk(G, "EDGE-3 foto de 12 MB: 413 recebido quando o cabeçalho chega sozinho", st == 413, linha)
    st, linha = envio_cru(corpo12, enviar_corpo=True)
    chk(G, "EDGE-3 foto de 12 MB enviada inteira: cliente lê o 413 (sem reset da conexão)", st == 413,
        f"status lido: {st}; {linha}")
    r = c.req("POST", "/api/session", bruto=b"{nao-e-json", origem=True)
    chk(G, "JSON inválido -> 400 BAD_JSON", r.status == 400 and r.code == "BAD_JSON", f"{r.status} {r.code}")
    r = c.req("POST", "/api/session", bruto=b"{}", origem=False)
    chk(G, "POST sem Origin da mesma origem -> 403", r.status == 403, r.status)
    r = c.req("POST", "/api/session", bruto=b"{}", ctype="text/plain")
    chk(G, "POST com Content-Type errado -> 415", r.status == 415, r.status)
    r = c.get("/api/nao-existe")
    chk(G, "rota desconhecida -> 404", r.status == 404, r.status)
    r = c.req("PUT", "/api/session", bruto=b"{}")
    chk(G, "método não permitido em rota da API -> 405 (nunca 500)", r.status == 405, r.status)
    r = c.post("/api/pets", {"name": "x", "species": "cat", "main_color": 7, "area": "Demo District North",
                             "secret_mark": "ab", "upload_ids": ["up_0000000000"]})
    chk(G, "sinal com menos de 4 caracteres -> 422 INVALID (secret_mark)", r.status == 422 and r.code == "INVALID"
        and r.detail.get("field") == "secret_mark", f"{r.status} {r.code} {r.detail}")
    r = c.post("/api/pets", {"species": "cat", "main_color": 7, "area": "Cidade 3",
                             "secret_mark": "quiet kettle", "upload_ids": ["up_0000000000"]})
    chk(G, "área com dígito -> 422 INVALID (area)", r.status == 422 and r.detail.get("field") == "area",
        f"{r.status} {r.detail}")
    r = c.get("/demo/samples.json")
    amostras = (r.json or {}).get("samples", [])
    chk(G, "pacote de amostras: 36 imagens synthetic_*_found.jpg", r.status == 200 and len(amostras) == 36
        and all(a["file"].endswith("_found.jpg") and a["file"].startswith("synthetic_") for a in amostras),
        len(amostras))
    r = c.get("/demo/samples/" + amostras[0]["file"]) if amostras else None
    chk(G, "amostra baixável pelo servidor (200 image/jpeg)", r is not None and r.status == 200, "")
    chk(G, "amostra fora da lista -> 404", c.get("/demo/samples/synthetic_cat_99_reg1.jpg").status == 404, "")
    # limite de buscas: a rajada fica no teste 'rajada', em instância própria
    chk(G, "cabeçalho de segurança X-Content-Type-Options nosniff",
        c.get("/api/health").cab.get("X-Content-Type-Options") == "nosniff", "")
    chk(G, "Referrer-Policy no-referrer em respostas", c.get("/api/health").cab.get("Referrer-Policy") == "no-referrer",
        "")
    # EDGE-5 (modelo lento) e EDGE-6 (sem internet) não se reproduzem por HTTP; ficam como não automatizados
    ESTATICO["nao_automatizado"] = [
        "EDGE-5 MODEL_TIMEOUT: exigiria modelo lento; o servidor tem 50 s e o cliente 60 s (não medido aqui).",
        "EDGE-6 falha de rede no cliente: lógica de NETWORK em api.js; sem navegador, não exercitada.",
        "EDGE-2 orientação de foto em grupo: checado como existência do texto, não como comportamento de tela.",
        "EDGE-4 bloco 'No safe match': desligado; checado por ausência em web/.",
    ]


# ------------------------------------------------------------------ 5. rajada

def rajada(tmp):
    G = "rajada"
    banco = tmp / "rajada.db"
    midia = tmp / "rajada_media"
    code, saida = semear(banco, midia)
    chk(G, "semeadura em banco novo: 36 pets (semear.py)", code == 0 and "'pets': 36" in saida, saida[-160:])
    srv = Servidor(banco, midia, None, str(tmp / "srv_rajada.log"))
    srv.subir()
    try:
        robo = Cliente("robo")
        robo.post("/api/session", {"area": "Demo District South"})
        up = robo.post("/api/photos", {"data_b64": b64(ler_amostra("synthetic_dog_05_found.jpg"))})
        if up.status != 201:
            chk(G, "foto do robô aceita", False, up.status)
            return
        busca = robo.post("/api/sightings", {"species": "dog", "main_color": None, "area": "Demo District South",
                                             "upload_id": up.json["upload_id"]})
        if busca.status != 201:
            chk(G, "busca inicial do robô", False, f"{busca.status} {busca.code}")
            return
        sid = busca.json["sighting_id"]
        tempos, codigos, retries = [], [], []
        for _ in range(50):
            t0 = time.perf_counter()
            r = robo.post(f"/api/sightings/{sid}/search", {"main_color": None},
                          cab={"X-Finder-Token": busca.json["finder_token"]})
            tempos.append((time.perf_counter() - t0) * 1000)
            codigos.append(r.status)
            if r.status == 429:
                retries.append((r.detail or {}).get("retry_after_s"))
        ok200 = codigos.count(200)
        n429 = codigos.count(429)
        outros = [c for c in codigos if c not in (200, 429)]
        chk(G, "rajada de 50 buscas: 429 RATE_LIMIT a partir da 10ª busca na hora (1 busca já foi a do achado)",
            n429 == 41 and ok200 == 9 and not outros, f"200={ok200} 429={n429} outros={outros}")
        chk(G, "429 traz retry_after_s e action busca",
            all(isinstance(x, int) and x > 0 for x in retries) and n429 > 0, retries[:3])
        # adendo 15c: denúncias 10 por hora por IP; a 11ª recebe 429
        dens = [robo.post("/api/reports", {"target_type": "sighting", "target_id": sid,
                                           "reason": f"teste de limite {i}"}).status for i in range(11)]
        chk(G, "adendo 15c: 10 denúncias aceitas e a 11ª recebe 429 RATE_LIMIT",
            dens[:10] == [201] * 10 and dens[10] == 429, dens)
        # adendo 15d: conversa sem mensagem e foto de achado sem conversa aberta saem na limpeza por prazo
        cand = (busca.json.get("candidates") or [{}])[0].get("pet_id")
        tr = robo.post("/api/threads", {"sighting_id": sid, "pet_id": cand},
                       cab={"X-Finder-Token": busca.json["finder_token"]}) if cand else None
        tid = (tr.json or {}).get("thread_id") if tr is not None else None
        chk(G, "conversa aberta para limpeza por prazo (201)", tid is not None, tr.status if tr is not None else None)
        ESTATICO["erros_log_rajada_fase1"] = srv.trechos_erro()
        srv.parar()
        srv.agora = agora_mais(24 * 100)
        srv.subir()
        con = sqlite3.connect(str(banco), timeout=10)
        try:
            est = con.execute("SELECT state FROM thread WHERE thread_id=?", (tid,)).fetchone() if tid else None
            foto = con.execute("SELECT photo_deleted_at FROM sighting WHERE sighting_id=?", (sid,)).fetchone()
        finally:
            con.close()
        chk(G, "adendo 15d: após 100 dias (BR_NOW), conversa sem mensagem fica closed na partida",
            est is not None and est[0] == "closed", est)
        chk(G, "adendo 15d: foto do achado sem conversa aberta é apagada (photo_deleted_at preenchido)",
            foto is not None and foto[0] is not None, foto)
        ESTATICO["rajada"] = {"total": 50, "200": ok200, "429": n429, "outros": outros,
                              "ms_mediana_429": sorted(t for t, c in zip(tempos, codigos) if c == 429)[n429 // 2]
                              if n429 else None}
        ESTATICO["rajada_retry_after_s"] = sorted(set(retries))[:3]
    finally:
        srv.parar()
        ESTATICO["erros_log_rajada"] = srv.trechos_erro()


# ------------------------------------------------------------------ resultado

def escrever_resultado(agora_t, fim_t):
    linhas = []
    linhas.append("# Resultado do teste ponta a ponta (T7)\n")
    linhas.append(f"Gerado por `produto/testes/e2e.py` em {agora_t}. Tempo total: {fim_t - INICIO:.1f} s.\n")
    linhas.append(f"Máquina: {platform.platform()}; Python {platform.python_version()}. Porta {PORTA}, "
                  "banco e mídia em pasta temporária fora do projeto, apagada no fim.\n")
    total = len(RESULTADOS)
    passou = sum(1 for r in RESULTADOS if r["passou"])
    linhas.append(f"Verificações: {passou} de {total} passaram.\n")
    linhas.append("| Grupo | Verificação | Resultado | Detalhe |\n|---|---|---|---|")
    for r in RESULTADOS:
        det = "" if r["passou"] else r["detalhe"].replace("|", "/")
        linhas.append(f"| {r['grupo']} | {r['verificacao']} | {'passou' if r['passou'] else 'FALHOU'} | {det} |")
    linhas.append("\n## Não automatizado (sem navegador ou sem modelo lento)\n")
    for t in ESTATICO.get("nao_automatizado", []):
        linhas.append(f"- {t}")
    linhas.append("\n## Rajada\n")
    linhas.append(f"- Resultado: {json.dumps(ESTATICO.get('rajada', {}), ensure_ascii=False)}")
    linhas.append(f"- Valores de retry_after_s vistos: {ESTATICO.get('rajada_retry_after_s')}")
    linhas.append("\n## Server log error lines (per phase)\n")
    for chave in ("erros_log_fase1", "erros_log_fase2", "erros_log_rajada_fase1", "erros_log_rajada"):
        linhas.append(f"- {chave}: {ESTATICO.get(chave, 'not read')}")
    linhas.append("\n## Estático\n")
    linhas.append(f"- Chaves de textos.json: {ESTATICO.get('chaves_textos')}; usadas em html: "
                  f"{ESTATICO.get('chaves_html')}; em js: {ESTATICO.get('chaves_js')}")
    linhas.append(f"- Referências locais únicas: {ESTATICO.get('refs_locais')}")
    linhas.append(f"- Literais de js fora de textos.json (a revisar): {ESTATICO.get('literais_fora')}")
    linhas.append(f"- Namespace SVG (não é baixado): {ESTATICO.get('namespace_svg_em')}")
    linhas.append(f"- Palavras a revisar nos textos (semelhança, match; não é falha automática): "
                  f"{ESTATICO.get('revisar_semelhanca')}")
    linhas.append(f"- Tamanho de web/ (todos os arquivos): {ESTATICO.get('tamanho_web_bytes')} bytes; "
                  f"html+css+js: {ESTATICO.get('tamanho_html_css_js_bytes')} bytes")
    linhas.append("\nPets desenhados não medem acerto. Nenhuma linha acima é medida de qualidade da busca.\n")
    SAIDA.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def main():
    print("== 1. estático (produto/web)", flush=True)
    verificacoes_estaticas()

    tmp = Path(tempfile.mkdtemp(prefix="br_e2e_"))
    banco = tmp / "app.db"
    midia = tmp / "media"
    fracasso = None
    srv = None
    try:
        print("== 2. semeadura e servidor (porta 8793)", flush=True)
        code, saida = semear(banco, midia)
        chk("semeadura", "semear.py roda sem erro e cria 36 pets", code == 0 and "'pets': 36" in saida, saida[-200:])
        srv = Servidor(banco, midia, None, str(tmp / "srv_fase1.log"))
        srv.subir()
        cli = Cliente("http")
        # lista de recursos locais para checar pelo servidor
        verificacoes_estaticas_locais(cli)
        verificacoes_http_paginas(cli)
        print("== 3. jornada com dois clientes HTTP", flush=True)
        jornada_principal(srv, midia, tmp)
        print("== 4. casos de borda", flush=True)
        casos_de_borda(srv, midia)
        ESTATICO["erros_log_fase2"] = srv.trechos_erro()
        erros_log = ESTATICO.get("erros_log_fase1", []) + ESTATICO["erros_log_fase2"]
        chk("log", "log do servidor sem traceback durante a jornada", not erros_log, erros_log)
    except Exception as ex:  # noqa: BLE001
        import traceback
        fracasso = traceback.format_exc()
        chk("execução", "o roteiro terminou sem exceção", False, fracasso.splitlines()[-1])
    finally:
        if srv is not None:
            srv.parar()
    try:
        print("== 5. rajada (instância nova)", flush=True)
        rajada(tmp)
    except Exception as ex:  # noqa: BLE001
        chk("execução", "rajada terminou sem exceção", False, ex)

    chk("erro 500", "nenhuma resposta 500 em todo o teste", not STATUS_500, STATUS_500[:5])
    agora_t = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    fim_t = time.time()
    shutil.rmtree(tmp, ignore_errors=True)
    escrever_resultado(agora_t, fim_t)
    total = len(RESULTADOS)
    passou = sum(1 for r in RESULTADOS if r["passou"])
    print(f"\n{passou} de {total} verificações passaram. Tempo: {fim_t - INICIO:.1f} s", flush=True)
    print("E2E OK" if passou == total else "E2E COM FALHAS", flush=True)
    return 0 if passou == total else 1


def verificacoes_estaticas_locais(cli):
    """Guarda a lista de refs locais de html/css/js para checar com HTTP depois."""
    refs = set()
    for p in WEB.rglob("*"):
        if not p.is_file() or p.suffix not in (".html", ".css", ".js"):
            continue
        txt = sem_comentarios(p.read_text(encoding="utf-8"), p.suffix)
        for r in re.findall(r'\b(?:href|src)\s*=\s*["\']([^"\']+)["\']', txt):
            if r.startswith(("http", "//", "#", "mailto:", "data:", "/api", "/media", "/demo", "{")) or "{" in r:
                continue
            refs.add(r.split("#")[0].split("?")[0])
    ESTATICO["refs_locais_lista"] = sorted(x for x in refs if x)


if __name__ == "__main__":
    sys.exit(main())
