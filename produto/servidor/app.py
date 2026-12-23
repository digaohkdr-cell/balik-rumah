"""Servidor HTTP do Balik Rumah (PLANO_CONSTRUCAO.md, 2.5). Biblioteca padrão, numpy e Pillow.

Uso: python produto/servidor/app.py --port 8787   (escuta em 127.0.0.1 por padrão)

Regras de papel: quem age como achou manda X-Finder-Token. Com o cabeçalho presente, o pedido é
tratado como achou; cabeçalho presente e inválido dá 403 e nunca cai para o papel de dono.
"""
import argparse
import base64
import binascii
import concurrent.futures
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import numpy as np

SERVIDOR_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SERVIDOR_DIR)
import config as C  # noqa: E402
sys.path.insert(0, C.MODELO_DIR)
import embed  # noqa: E402
import rank  # noqa: E402
import armazem as A  # noqa: E402
import db as D  # noqa: E402
import manutencao  # noqa: E402
import pagamentos  # noqa: E402
import regras as R  # noqa: E402
from regras import ErroApi, invalido  # noqa: E402

LIM = C.LIMITES
# Um cookie só, porque o Firebase Hosting descarta qualquer outro nome. O valor é um código aleatório que
# identifica o navegador e não muda; o que ele abre (conta, envios, achados) fica no banco, com prazo próprio.
# Assim nenhuma resposta apaga o que outra gravou, nem com pedidos em paralelo.
COOKIE = "__session"
FORMATO_CHAVE = re.compile(r"[A-Za-z0-9_-]{43}")
CABECALHO_ACHADO = "X-Finder-Token"
PRIVADO = "private, no-store"
MUDAM = ("POST", "DELETE")
TIPOS = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
    ".txt": "text/plain; charset=utf-8", ".ico": "image/x-icon",
}


class Binario:
    def __init__(self, dados, tipo, cache=PRIVADO):
        self.dados, self.tipo, self.cache = dados, tipo, cache


class EmbedderOnnx:
    modo = "onnx"

    def __init__(self, cfg):
        info = embed.load(cfg.models_dir, cfg.pipeline_dir)
        self.frozen_ok = bool(info["frozen_ok"])

    def processar(self, dados):
        return embed.process(dados)


class EmbedderFake:
    modo = "fake"

    def __init__(self, cfg):
        self._f = embed.FakeEmbedder()
        with open(os.path.join(cfg.pipeline_dir, "processar.py"), "rb") as f:
            self.frozen_ok = hashlib.sha256(f.read()).hexdigest() == C.PROCESSAR_SHA256

    def processar(self, dados):
        return embed.clean_images(dados) + (self._f.embed_bytes(dados),)


class Snapshot:
    pass


class Indice:
    """Matriz de vetores 'animal' das fotos de pets, em memória. Trocada por inteiro a cada mutação."""

    def __init__(self):
        self._lock = threading.Lock()
        self.snap = None

    def reconstruir(self, banco):
        with self._lock:   # ler e trocar juntos: a leitura mais nova é sempre a última a valer
            self.snap = self._montar(banco)

    @staticmethod
    def _montar(banco):
        linhas = banco.ler(
            "SELECT pp.photo_id, pp.animal, pp.orig, pp.dh, pe.pet_id, pe.owner_id, pe.species, pe.main_color"
            " FROM pet_photo pp JOIN pet pe ON pe.pet_id = pp.pet_id"
            " ORDER BY pe.created_at, pe.pet_id, pp.created_at, pp.photo_id")
        ordem, pet_ids, pet_sp, pet_cor, pet_dono = {}, [], [], [], []
        fotos, pidx, anim, orig, dh = [], [], [], [], []
        for r in linhas:
            pid = r["pet_id"]
            if pid not in ordem:
                ordem[pid] = len(pet_ids)
                pet_ids.append(pid)
                pet_sp.append(r["species"])
                pet_cor.append(r["main_color"])
                pet_dono.append(r["owner_id"])
            pidx.append(ordem[pid])
            fotos.append(r["photo_id"])
            anim.append(np.frombuffer(r["animal"], dtype=np.float32))
            orig.append(np.frombuffer(r["orig"], dtype=np.float32))
            dh.append(np.frombuffer(r["dh"], dtype=np.uint8).astype(bool))
        s = Snapshot()
        s.n = len(fotos)
        if s.n:
            s.G = np.vstack(anim).astype(np.float32)
            s.ORIG = np.vstack(orig).astype(np.float32)
            s.DH = np.vstack(dh)
        else:
            s.G = np.zeros((0, 384), np.float32)
            s.ORIG = np.zeros((0, 384), np.float32)
            s.DH = np.zeros((0, 64), bool)
        s.PET = np.array(pidx, dtype=np.int64)
        s.FOTOS = fotos
        s.PET_IDS = pet_ids
        s.SP = np.array([pet_sp[k] for k in pidx], dtype="<U3")
        s.COR = np.array([pet_cor[k] for k in pidx], dtype=np.int64)
        s.DONO = [pet_dono[k] for k in pidx]
        return s


def _listar_amostras(pasta):
    out = {}
    if not os.path.isdir(pasta):
        return out
    for nome in sorted(os.listdir(pasta)):
        m = re.fullmatch(r"synthetic_(dog|cat)_(\d{2})_found\.jpg", nome)
        if m:
            out[nome] = (m.group(1), f"Synthetic {m.group(1)} drawing {m.group(2)}")
    return out


class Contexto:
    def __init__(self, cfg):
        self.cfg = cfg
        self.relogio = C.Relogio(cfg.agora_fixa)
        semente_db = os.path.join(cfg.semente_dir, "app.db") if cfg.semente_dir else None
        semente_midia = os.path.join(cfg.semente_dir, "media") if cfg.semente_dir else None
        self.armazem = self._temp = None
        if cfg.bucket:
            # Pasta própria e descartável: nunca escreve por cima de um BR_DB deste computador.
            self._temp = tempfile.mkdtemp(prefix="br_nuvem_")
            caminho_db = os.path.join(self._temp, "app.db")
            gcs = A.Gcs(cfg.bucket, cfg.gcs_endereco or A.ENDERECO_GCS)
            self.midia = A.MidiaBucket(gcs, semente_midia)
            self.armazem = A.Armazem(gcs, self.midia)
            self.armazem.restaurar(caminho_db, semente_db)
            con = sqlite3.connect(caminho_db)
            try:
                D.conferir(con)
            finally:
                con.close()
        else:
            caminho_db = cfg.db_path
            if semente_db and not os.path.exists(caminho_db):
                os.makedirs(os.path.dirname(os.path.abspath(caminho_db)), exist_ok=True)
                shutil.copyfile(semente_db, caminho_db)
            self.midia = A.MidiaLocal(cfg.media_dir, semente_midia)
        self.banco = D.Banco(caminho_db)
        self.vagas_foto = threading.BoundedSemaphore(C.VAGAS_FOTO)
        self.sal = os.urandom(16).hex()
        self.embedder = EmbedderOnnx(cfg) if cfg.embedder == "onnx" else EmbedderFake(cfg)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)   # uma foto por vez: memória previsível
        self.indice = Indice()
        self.amostras = _listar_amostras(cfg.amostras_dir)
        self.indice.reconstruir(self.banco)
        self.ritmo = Ritmo()
        self._lock_faxina = threading.Lock()
        self._ultima_faxina = time.monotonic()
        self._parar = threading.Event()
        self.banco.iniciar_pedido()
        manutencao.limpar(self.banco, self.midia, self.agora())
        if self.armazem:
            self.armazem.banco = self.banco
            self.armazem.ao_recarregar = lambda: self.indice.reconstruir(self.banco)
            self.armazem.apagar_orfas()
            try:
                self.guardar()
            except A.Conflito:
                pass    # outra máquina gravou agora há pouco; o banco dela já foi carregado
        else:
            threading.Thread(target=self._limpeza_periodica, daemon=True).start()

    def _limpeza_periodica(self):
        while not self._parar.wait(3600):
            try:
                manutencao.limpar(self.banco, self.midia, self.agora())
            except Exception:
                traceback.print_exc(file=sys.stderr)

    def faxina_no_pedido(self):
        """No Cloud Run a CPU para entre pedidos, então a limpeza de hora em hora pega carona em um pedido."""
        if not self.armazem or time.monotonic() - self._ultima_faxina < 3600:
            return
        if not self._lock_faxina.acquire(blocking=False):
            return
        try:
            self._ultima_faxina = time.monotonic()
            manutencao.limpar(self.banco, self.midia, self.agora())
            self.armazem.apagar_orfas()
        except Exception:
            traceback.print_exc(file=sys.stderr)
        finally:
            self._lock_faxina.release()

    def guardar(self):
        """Grava no bucket o que este pedido mudou, antes da resposta. Sem bucket, não faz nada."""
        if not self.armazem:
            return
        marca = self.banco.marca()
        if marca is None:
            if self.armazem.pendente or self.midia.fila:
                self.armazem.tentar_pendente()
            return
        self.armazem.garantir(marca)

    def fechar(self):
        self._parar.set()
        self.pool.shutdown(wait=False)
        self.banco.fechar()
        if self._temp:
            shutil.rmtree(self._temp, ignore_errors=True)

    def agora(self):
        return self.relogio.agora()

    def chave_ip(self, ip):
        dia = C.iso(self.agora())[:10]
        return hashlib.sha256(f"{self.sal}|{dia}|{ip}".encode("utf-8")).hexdigest()


class Ritmo:
    """Mudanças por hora, por chave, só na memória. Janela fixa de uma hora: simples e de tamanho limitado."""

    def __init__(self):
        self._lock, self._hora, self._n = threading.Lock(), 0, {}

    def passou(self, limites):
        """limites: {chave: teto}. Conta uma mudança em cada chave e diz se alguma estourou."""
        hora = int(time.monotonic() // 3600)
        with self._lock:
            if hora != self._hora:
                self._hora, self._n = hora, {}
            for k in limites:
                self._n[k] = self._n.get(k, 0) + 1
            return any(self._n[k] > teto for k, teto in limites.items())


class Pedido:
    def __init__(self, metodo, caminho, query, ip, cookies, token_achado, corpo):
        self.metodo, self.caminho, self.query = metodo, caminho, query
        self.ip, self.cookies, self.token_achado, self.corpo = ip, cookies, token_achado, corpo
        self.novos_cookies = []
        self.seguro = False          # cookies com Secure: só quando BR_PUBLIC_ORIGIN é https
        self.cabecalhos = {}
        v = cookies.get(COOKIE)      # valor não confiável: fora do formato é como se não tivesse vindo
        self.chave = v if v and FORMATO_CHAVE.fullmatch(v) else None


def garantir_chave(p):
    """O código do navegador: o que veio no cookie ou um novo. Sempre reenviado, para renovar o prazo; o valor
    não muda, então duas respostas ao mesmo tempo não brigam."""
    if p.chave is None:
        p.chave = R.gerar_token(32)
    marca = "; Secure" if p.seguro else ""
    p.novos_cookies = [f"{COOKIE}={p.chave}; Path=/; Max-Age={LIM['sessao_dias'] * 86400}; HttpOnly;"
                       f" SameSite=Lax{marca}"]
    return p.chave


def _hash_chave(p, uso):
    """Um hash diferente para cada uso, para que o de um não sirva no lugar do outro."""
    return R.hash_token(uso + ":" + p.chave) if p.chave else None


def _ler_cookies(cabecalho):
    out = {}
    for parte in (cabecalho or "").split(";"):
        if "=" in parte:
            k, v = parte.strip().split("=", 1)
            out[k] = v
    return out


def _conjunto_id(valor, minimo, maximo):
    if (not isinstance(valor, list) or not (minimo <= len(valor) <= maximo)
            or not all(isinstance(x, str) and 6 <= len(x) <= 64 for x in valor)
            or len(set(valor)) != len(valor)):
        raise invalido("upload_ids")
    return valor


def _evento(c, tipo, agora, meta):
    c.execute("INSERT INTO event (event_id, type, at, meta_json) VALUES (?,?,?,?)",
              (R.novo_id("e"), tipo, C.iso(agora), json.dumps(meta)))


def _limitar(ctx, p, acao, limite):
    """Conta a ação por IP na última hora. Transação própria, para que a tentativa fique registrada."""
    chave = ctx.chave_ip(p.ip)
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        linhas = c.execute("SELECT at FROM rate_event WHERE key_hash=? AND action=? AND at>? ORDER BY at LIMIT ?",
                           (chave, acao, C.iso(agora - timedelta(hours=1)), limite)).fetchall()
        # LIMIT com ORDER BY at ascendente mantém as linhas mais antigas: linhas[0] e a contagem até o teto não mudam.
        if len(linhas) >= limite:
            antigo = C.parse_iso(linhas[0]["at"])
            espera = max(1, int((antigo + timedelta(hours=1) - agora).total_seconds()))
            raise ErroApi(429, "RATE_LIMIT", {"retry_after_s": espera, "action": acao})
        # Teto geral: conta só o que deu certo (_contar_no_teto); pedido vazio ou inválido não gasta a cota de todos.
        total = c.execute("SELECT COUNT(*) FROM rate_event WHERE action=? AND at>?",
                          ("ok_" + acao, C.iso(agora - timedelta(hours=1)))).fetchone()[0]
        if total >= C.TETOS_HORA[acao]:
            raise ErroApi(503, "DEMO_BUSY", {})
        c.execute("INSERT INTO rate_event (key_hash, action, at) VALUES (?,?,?)", (chave, acao, C.iso(agora)))


def _contar_no_teto(c, acao, agora):
    c.execute("INSERT INTO rate_event (key_hash, action, at) VALUES ('todos',?,?)", ("ok_" + acao, C.iso(agora)))


def _limitar_dia(ctx, p, acao, limite):
    """Conta a ação por IP no dia (UTC). A chave do IP já muda a cada dia (chave_ip). Conta toda tentativa que
    passa por esta checagem, inclusive as recusadas depois (pagar e recusar não dá mais tentativas); as
    bloqueadas aqui pelo limite não são gravadas."""
    chave = ctx.chave_ip(p.ip)
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        n = c.execute("SELECT COUNT(*) FROM rate_event WHERE key_hash=? AND action=?", (chave, acao)).fetchone()[0]
        if n >= limite:
            amanha = agora.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            espera = max(1, int((amanha - agora).total_seconds()))
            raise ErroApi(429, "RATE_LIMIT", {"retry_after_s": espera, "action": acao})
        total = c.execute("SELECT COUNT(*) FROM rate_event WHERE action=? AND at>=?",
                          (acao, C.iso(agora)[:10])).fetchone()[0]
        if total >= C.TETO_DIA_PATROCINIO:
            raise ErroApi(503, "DEMO_FULL", {})
        c.execute("INSERT INTO rate_event (key_hash, action, at) VALUES (?,?,?)", (chave, acao, C.iso(agora)))


def _teto_dia(c, tipo, teto, agora):
    n = c.execute("SELECT COUNT(*) FROM event WHERE type=? AND at LIKE ?",
                  (tipo, C.iso(agora)[:10] + "%")).fetchone()[0]
    if n >= teto:
        raise ErroApi(503, "DEMO_FULL", {})


def dono_atual(c, p, agora):
    h = _hash_chave(p, "session")
    if not h:
        return None
    r = c.execute("SELECT owner_id, token_hash, expires_at FROM session WHERE token_hash=?", (h,)).fetchone()
    if r is None or not R.iguais(r["token_hash"], h) or r["expires_at"] <= C.iso(agora):
        return None
    fim = agora + timedelta(days=LIM["sessao_dias"])
    if r["expires_at"] < C.iso(fim - timedelta(days=30)):     # em uso: renova, no máximo uma vez por mês
        c.execute("UPDATE session SET expires_at=? WHERE token_hash=?", (C.iso(fim), h))
        garantir_chave(p)
    return r["owner_id"]


def exigir_dono(c, p, agora):
    d = dono_atual(c, p, agora)
    if d is None:
        raise ErroApi(401, "UNAUTHORIZED", {})
    return d


def visita_hash(p):
    return _hash_chave(p, "visit")


def upload_acessivel(up, dono, vh):
    """Upload de um dono: só o dono. Upload anônimo: só o navegador que enviou (cookie de visita)."""
    if up["owner_id"] is not None:
        return dono is not None and R.iguais(up["owner_id"], dono)
    return vh is not None and R.iguais(up["key_hash"], vh)


def achado_do_cabecalho(c, p, agora):
    """None se o cabeçalho não veio. Presente e inválido: 403, sem cair para dono."""
    if p.token_achado is None:
        return None
    if not p.token_achado:
        raise ErroApi(403, "FORBIDDEN", {"reason": "finder_token"})
    h = R.hash_token(p.token_achado)
    r = c.execute("SELECT * FROM sighting WHERE finder_token_hash=?", (h,)).fetchone()
    if r is None or not R.iguais(r["finder_token_hash"], h) or r["finder_token_expires"] <= C.iso(agora):
        raise ErroApi(403, "FORBIDDEN", {"reason": "finder_token"})
    return r


def exigir_achado(c, p, agora, sighting_id):
    s = achado_do_cabecalho(c, p, agora)
    if s is None or s["sighting_id"] != sighting_id:
        raise ErroApi(403, "FORBIDDEN", {})
    return s


def _conversa(c, tid):
    return c.execute(
        "SELECT t.*, pe.owner_id AS pet_owner, pe.created_at AS pet_created, pe.mark_attempts AS m_att,"
        " pe.mark_locked_until AS m_until, pe.secret_salt AS s_salt, pe.secret_hash AS s_hash,"
        " pe.secret_iters AS s_iters FROM thread t JOIN pet pe ON pe.pet_id = t.pet_id WHERE t.thread_id=?",
        (tid,)).fetchone()


def papel_conversa(c, p, agora, t):
    ach = achado_do_cabecalho(c, p, agora)
    if ach is not None:
        if ach["sighting_id"] != t["sighting_id"]:
            raise ErroApi(403, "FORBIDDEN", {})
        return "finder"
    d = dono_atual(c, p, agora)
    if d is not None and R.iguais(t["pet_owner"], d):
        return "owner"
    raise ErroApi(403, "FORBIDDEN", {})


def _url_midia(id_):
    return f"/media/{id_}.jpg" if id_ else None


def _cartao_pet(c, pet, foto_id=None):
    if foto_id is None:
        f = c.execute("SELECT photo_id FROM pet_photo WHERE pet_id=? ORDER BY created_at, photo_id LIMIT 1",
                      (pet["pet_id"],)).fetchone()
        foto_id = f["photo_id"] if f else None
    return {"pet_id": pet["pet_id"], "thumb_url": _url_midia(foto_id),
            "species": pet["species"], "main_color": pet["main_color"], "area": pet["area"],
            "status": pet["status"], "is_demo": bool(pet["is_demo"])}


def _pet_dono(c, pet):
    pid = pet["pet_id"]
    fotos = c.execute("SELECT photo_id FROM pet_photo WHERE pet_id=? ORDER BY created_at, photo_id", (pid,)).fetchall()
    abertas = c.execute("SELECT COUNT(*) FROM thread WHERE pet_id=? AND state!='closed'", (pid,)).fetchone()[0]
    alerta = c.execute("SELECT sent_at FROM alert WHERE pet_id=? ORDER BY sent_at DESC LIMIT 1", (pid,)).fetchone()
    out = {"pet_id": pid, "name": pet["name"], "species": pet["species"], "main_color": pet["main_color"],
           "area": pet["area"], "status": pet["status"],
           "photos": [_url_midia(f['photo_id']) for f in fotos],
           "created_at": pet["created_at"], "open_threads": abertas}
    if alerta:
        out["alert"] = {"sent_at": alerta["sent_at"]}
    return out


def _cartao_achado(s):
    return {"sighting_id": s["sighting_id"], "thumb_url": _url_midia(s["sighting_id"]),
            "species": s["species"], "area": s["area"], "created_at": s["created_at"]}


def _buscar(snap, especie, cor, q):
    """Candidatos: nota = maior produto entre a foto de busca e as fotos do pet (rank.top_candidates)."""
    if snap is None or snap.n == 0:
        return []
    mask = snap.SP == especie
    if cor is not None:
        mask &= snap.COR == cor
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return []
    q32 = np.asarray(q, dtype=np.float32)
    top = rank.top_candidates(q32, snap.G[idx], snap.PET[idx], k=5)
    out = []
    for pidx, nota in top:
        linhas = idx[snap.PET[idx] == pidx]
        melhor = linhas[int(np.argmax(snap.G[linhas] @ q32))]
        out.append({"pet_id": snap.PET_IDS[pidx], "score": float(nota), "photo_id": snap.FOTOS[melhor]})
    return out


def _gravar_match(c, sid, cor, cands, agora_s):
    dados = json.dumps([{"pet_id": x["pet_id"], "score": round(x["score"], 6), "photo_id": x["photo_id"]}
                        for x in cands])
    c.execute('INSERT INTO "match" (match_id, sighting_id, filter_color, candidates_json, created_at)'
              " VALUES (?,?,?,?,?)", (R.novo_id("m"), sid, cor, dados, agora_s))


def _cartoes(c, cands):
    out = []
    for x in cands:
        pet = c.execute("SELECT * FROM pet WHERE pet_id=?", (x["pet_id"],)).fetchone()
        if pet is not None:
            out.append(_cartao_pet(c, pet, x["photo_id"]))
    return out


def _uploads_validos(c, ids, dono, vh):
    out = []
    for uid in ids:
        r = c.execute("SELECT * FROM upload WHERE upload_id=?", (uid,)).fetchone()
        if r is None or not upload_acessivel(r, dono, vh):
            raise invalido("upload_ids")
        out.append(r)
    return out


def _checar_duplicata(ctx, ups, dono):
    """Mesma foto de outro dono: rank.same_photo (dh até 3 e orig acima de 0,98). Devolve (índice, pet_id) ou None."""
    snap = ctx.indice.snap
    if snap is None or snap.n == 0:
        return None
    outros = np.array([d != dono for d in snap.DONO], dtype=bool)
    for i, up in enumerate(ups):
        dh_u = np.frombuffer(up["dh"], dtype=np.uint8).astype(bool)
        or_u = np.frombuffer(up["orig"], dtype=np.float32)
        diff = (snap.DH != dh_u).sum(axis=1)
        for k in np.flatnonzero((diff <= 3) & outros):
            if rank.same_photo(snap.DH[k], snap.ORIG[k], dh_u, or_u):
                return i, snap.PET_IDS[int(snap.PET[k])]
    return None


def _denunciar_repetida(c, pet_id, agora):
    """Uma denúncia aberta por pet basta, por mais que a mesma foto seja reenviada."""
    if c.execute("SELECT 1 FROM report WHERE target_id=? AND reason='duplicate_photo' AND state='open'",
                 (pet_id,)).fetchone() is None:
        _denunciar(c, "pet", pet_id, "duplicate_photo", agora)


def _denunciar(c, tipo, alvo, motivo, agora):
    rid = R.novo_id("r")
    c.execute("INSERT INTO report (report_id, target_type, target_id, reason, created_at, state)"
              " VALUES (?,?,?,?,?, 'open')", (rid, tipo, alvo, motivo, C.iso(agora)))
    _evento(c, "report_filed", agora, {"report_id": rid})
    return rid


def _vetor_do_cliente(obj):
    """Vetor do cliente só com BR_ACCEPT_CLIENT_VECTORS=1. Mesmo modelo, norma 0,99 a 1,01, dh de 64 bits."""
    from embed import Embedding
    if not isinstance(obj, dict) or obj.get("model_id") != C.MODEL_ID:
        raise invalido("embedding", "model")
    try:
        animal = np.asarray(obj["animal"], dtype=np.float64)
        orig = np.asarray(obj["orig"], dtype=np.float64)
        dh_txt = obj["dh"]
        area = float(obj["area"])
    except (KeyError, TypeError, ValueError):
        raise invalido("embedding")
    if animal.shape != (384,) or orig.shape != (384,):
        raise invalido("embedding")
    if not (np.isfinite(animal).all() and np.isfinite(orig).all()):
        raise invalido("embedding")
    na, no = np.linalg.norm(animal), np.linalg.norm(orig)
    if not (0.99 <= na <= 1.01 and 0.99 <= no <= 1.01):
        raise invalido("embedding")
    if not isinstance(dh_txt, str) or len(dh_txt) != 64 or set(dh_txt) - {"0", "1"} or not (0 <= area <= 1):
        raise invalido("embedding")
    return Embedding(animal=(animal / na).astype(np.float32),
                     orig=(orig / no).astype(np.float32),
                     dh=np.array([ch == "1" for ch in dh_txt], dtype=bool), area=area)


def _rodar_modelo(ctx, dados):
    fut = ctx.pool.submit(ctx.embedder.processar, dados)
    try:
        return fut.result(timeout=ctx.cfg.timeout_modelo_s)
    except concurrent.futures.TimeoutError:
        fut.cancel()
        raise ErroApi(504, "MODEL_TIMEOUT", {})


# ---------------------------------------------------------------- handlers

def h_saude(ctx, p, _):
    return 200, {"ok": True, "model_id": C.MODEL_ID, "frozen_ok": ctx.embedder.frozen_ok,
                 "embedder": ctx.embedder.modo}


def h_visita(ctx, p, _):
    """A página chama antes do primeiro envio: o navegador já sai daqui com o cookie, e dois envios em paralelo
    não recebem dois códigos diferentes."""
    garantir_chave(p)
    return 204, None


def h_diag_xff(ctx, p, _):
    """Para descobrir, no ar, em que posição do X-Forwarded-For está o visitante. Desligado sem BR_DIAG_KEY.
    Nunca devolve endereço: só diz se cada posição é o endereço que quem chama declarou como seu."""
    dada = p.cabecalhos.get("X-Diag-Key") or ""
    if not ctx.cfg.chave_diag or not R.iguais(dada, ctx.cfg.chave_diag):
        raise ErroApi(404, "NOT_FOUND", {})
    meus = {_ip_normal(x) for x in (p.cabecalhos.get("X-Diag-My-IP") or "").split(",") if x.strip()} - {"invalido"}
    lista = [x.strip() for x in (p.cabecalhos.get("X-Forwarded-For") or "").split(",") if x.strip()][-20:]
    out = [{"from_end": i, "is_you": _ip_normal(x) in meus, "is_forged_test": x == "203.0.113.77"}
           for i, x in enumerate(reversed(lista), start=1)]
    return 200, {"positions": out, "position_in_use": ctx.cfg.posicao_ip if ctx.cfg.confiar_proxy else None}


def h_config(ctx, p, _):
    return 200, {"colors": [{"code": c, "name": n} for c, n in C.CORES], "limits": LIM,
                 "shelters": C.ABRIGOS, "model_id": C.MODEL_ID, "embed_mode": "server", "demo": True}


def h_sessao(ctx, p, _):
    _limitar(ctx, p, "sessao", LIM["sessoes_hora_ip"])
    area_raw = p.corpo.get("area")
    area = R.validar_area(area_raw) if area_raw not in (None, "") else None
    agora = ctx.agora()
    oid = R.novo_id("u")
    garantir_chave(p)
    h = _hash_chave(p, "session")
    with ctx.banco.tx() as c:
        existente = dono_atual(c, p, agora)
        if existente is not None:     # dois pedidos seguidos ou em paralelo ficam na mesma conta
            c.execute("UPDATE owner SET area=? WHERE owner_id=? AND area IS NULL AND ? IS NOT NULL",
                      (area, existente, area))
            return 201, {"owner_id": existente}
        c.execute("DELETE FROM session WHERE token_hash=?", (h,))    # vencida
        _contar_no_teto(c, "sessao", agora)
        c.execute("INSERT INTO owner (owner_id, created_at, area, alerts_opt_in, is_demo) VALUES (?,?,?,1,0)",
                  (oid, C.iso(agora), area))
        c.execute("INSERT INTO session (token_hash, owner_id, created_at, expires_at) VALUES (?,?,?,?)",
                  (h, oid, C.iso(agora), C.iso(agora + timedelta(days=LIM["sessao_dias"]))))
    return 201, {"owner_id": oid}


def h_me(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        pets = [r["pet_id"] for r in c.execute(
            "SELECT pet_id FROM pet WHERE owner_id=? ORDER BY created_at, pet_id", (d,)).fetchall()]
        sub = c.execute("SELECT subscription_id, shelter_id, status, wall_name, tribute, started_at, cancelled_at"
                        " FROM subscription WHERE owner_id=?", (d,)).fetchone()
        nao_lidos = c.execute("SELECT COUNT(*) FROM notice WHERE owner_id=? AND read_at IS NULL", (d,)).fetchone()[0]
    return 200, {"owner_id": d, "pets": pets, "subscription": dict(sub) if sub else None,
                 "notices_unread": nao_lidos}


def h_apagar_conta(ctx, p, _):
    agora = ctx.agora()
    arquivos = []
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        for r in c.execute("SELECT ph.file_path, ph.thumb_path FROM pet_photo ph JOIN pet pe ON pe.pet_id = ph.pet_id"
                           " WHERE pe.owner_id=?", (d,)).fetchall():
            arquivos += [r["file_path"], r["thumb_path"]]
        for r in c.execute("SELECT file_path, thumb_path FROM upload WHERE owner_id=?", (d,)).fetchall():
            arquivos += [r["file_path"], r["thumb_path"]]
        c.execute("UPDATE payment SET owner_id=NULL WHERE owner_id=?", (d,))
        c.execute("DELETE FROM owner WHERE owner_id=?", (d,))
        _evento(c, "account_erased", agora, {})
    ctx.midia.apagar(arquivos, ctx.banco.marca())
    ctx.indice.reconstruir(ctx.banco)
    return 204, None


def h_fotos(ctx, p, _):
    _limitar(ctx, p, "envio", LIM["envios_hora_ip"])
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        _teto_dia(c, "photo_received", LIM["teto_envios_dia"], agora)
        dono = dono_atual(c, p, agora)
    garantir_chave(p)
    vh = visita_hash(p)
    b64 = p.corpo.get("data_b64")
    if not isinstance(b64, str) or not b64:
        raise ErroApi(422, "BAD_FILE", {})
    if len(b64) > LIM["foto_bytes"] * 4 // 3 + 16:
        raise ErroApi(413, "TOO_LARGE", {})
    try:
        dados = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ErroApi(422, "BAD_FILE", {})
    if len(dados) > LIM["foto_bytes"]:
        raise ErroApi(413, "TOO_LARGE", {})
    cliente = p.corpo.get("embedding")
    try:
        if ctx.cfg.aceitar_vetor_cliente and cliente is not None:
            e = _vetor_do_cliente(cliente)
            grande, miniatura = embed.clean_images(dados)
        else:
            grande, miniatura, e = _rodar_modelo(ctx, dados)
    except embed.ImageRejected as ex:
        raise ErroApi(413 if ex.code == "TOO_LARGE" else 422, ex.code, {})
    if e.area < LIM["recorte_min"]:
        raise ErroApi(422, "NO_ANIMAL", {})
    uid = R.novo_id("up")
    nome_g, nome_t = f"{uid}.jpg", f"{uid}_t.jpg"
    ctx.midia.gravar(nome_g, grande)
    ctx.midia.gravar(nome_t, miniatura)
    with ctx.banco.tx() as c:
        c.execute("INSERT INTO upload (upload_id, created_at, owner_id, key_hash, file_path, thumb_path, animal,"
                  " orig, dh, area_frac, model_id, used) VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
                  (uid, C.iso(agora), dono, vh, nome_g, nome_t, e.animal.astype(np.float32).tobytes(),
                   e.orig.astype(np.float32).tobytes(), np.asarray(e.dh, dtype=np.uint8).tobytes(),
                   float(e.area), C.MODEL_ID))
        _evento(c, "photo_received", agora, {})
        _contar_no_teto(c, "envio", agora)
    corpo = {"upload_id": uid, "thumb_url": f"/media/{uid}.jpg"}
    if e.area > LIM["recorte_close_up"]:
        corpo["warning"] = "CLOSE_UP"
    return 201, corpo


def _gravar_fotos(c, pid, ups, agora_s):
    for up in ups:
        c.execute("INSERT INTO pet_photo (photo_id, pet_id, file_path, thumb_path, animal, orig, dh, area_frac,"
                  " model_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (R.novo_id("ph"), pid, up["file_path"], up["thumb_path"], up["animal"], up["orig"], up["dh"],
                   up["area_frac"], C.MODEL_ID, agora_s))
        c.execute("DELETE FROM upload WHERE upload_id=?", (up["upload_id"],))


def _limites_cadastro(c, d, agora_s):
    if c.execute("SELECT COUNT(*) FROM pet WHERE owner_id=?", (d,)).fetchone()[0] >= LIM["pets_por_conta"]:
        raise ErroApi(409, "PET_LIMIT", {})
    hoje = c.execute("SELECT COUNT(*) FROM pet WHERE owner_id=? AND created_at LIKE ?",
                     (d, agora_s[:10] + "%")).fetchone()[0]
    if hoje >= LIM["cadastros_dia_conta"]:
        raise ErroApi(429, "RATE_LIMIT", {"retry_after_s": 3600, "action": "cadastro"})


def h_criar_pet(ctx, p, _):
    agora = ctx.agora()
    corpo = p.corpo
    nome = R.validar_nome(corpo.get("name"))
    especie = R.validar_especie(corpo.get("species"))
    cor = R.validar_cor(corpo.get("main_color"), nulo_ok=False)
    area = R.validar_area(corpo.get("area"))
    norm = R.validar_sinal(corpo.get("secret_mark"))
    ids = _conjunto_id(corpo.get("upload_ids"), 1, LIM["fotos_por_pet"])
    pid = R.novo_id("p")
    agora_s = C.iso(agora)
    dup = None
    with ctx.banco.tx() as c:
        _limites_cadastro(c, exigir_dono(c, p, agora), agora_s)   # recusa cedo, antes do cálculo lento
    salt = os.urandom(16)
    hash_marca = R.hash_sinal(norm, salt, LIM["pbkdf2_voltas"])   # lento: fora da transação, para não parar os outros
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        vh = visita_hash(p)
        _limites_cadastro(c, d, agora_s)   # de novo: dois pedidos podem ter passado juntos pela primeira
        _teto_dia(c, "pet_registered", LIM["teto_pets_dia"], agora)
        ups = _uploads_validos(c, ids, d, vh)
        dup = _checar_duplicata(ctx, ups, d)
        if dup is None:
            c.execute("INSERT INTO pet (pet_id, owner_id, name, species, main_color, area, status, secret_salt,"
                      " secret_hash, secret_iters, mark_attempts, mark_locked_until, created_at, is_demo)"
                      " VALUES (?,?,?,?,?,?,'home',?,?,?,0,NULL,?,0)",
                      (pid, d, nome, especie, cor, area, salt,
                       hash_marca, LIM["pbkdf2_voltas"], agora_s))
            _gravar_fotos(c, pid, ups, agora_s)
            c.execute("UPDATE owner SET area=? WHERE owner_id=? AND area IS NULL", (area, d))
            _evento(c, "pet_registered", agora, {"pet_id": pid, "photos": len(ups)})
        else:
            _denunciar_repetida(c, dup[1], agora)
    if dup is not None:
        raise ErroApi(409, "DUPLICATE_PHOTO", {"index": dup[0]})
    ctx.indice.reconstruir(ctx.banco)
    with ctx.banco.tx() as c:
        pet = c.execute("SELECT * FROM pet WHERE pet_id=?", (pid,)).fetchone()
        return 201, {"pet": _pet_dono(c, pet)}


def h_listar_pets(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        pets = c.execute("SELECT * FROM pet WHERE owner_id=? ORDER BY created_at, pet_id", (d,)).fetchall()
        return 200, {"pets": [_pet_dono(c, pt) for pt in pets]}


def h_fotos_pet(ctx, p, prm):
    agora = ctx.agora()
    ids = _conjunto_id(p.corpo.get("upload_ids"), 1, LIM["fotos_por_pet"])
    dup = None
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        pet = c.execute("SELECT * FROM pet WHERE pet_id=? AND owner_id=?", (prm[0], d)).fetchone()
        if pet is None:
            raise ErroApi(404, "NOT_FOUND", {})
        n = c.execute("SELECT COUNT(*) FROM pet_photo WHERE pet_id=?", (prm[0],)).fetchone()[0]
        if n + len(ids) > LIM["fotos_por_pet"]:
            raise ErroApi(409, "PHOTO_LIMIT", {})
        ups = _uploads_validos(c, ids, d, visita_hash(p))
        dup = _checar_duplicata(ctx, ups, d)
        if dup is None:
            _gravar_fotos(c, prm[0], ups, C.iso(agora))
        else:
            _denunciar_repetida(c, dup[1], agora)
    if dup is not None:
        raise ErroApi(409, "DUPLICATE_PHOTO", {"index": dup[0]})
    ctx.indice.reconstruir(ctx.banco)
    with ctx.banco.tx() as c:
        pet = c.execute("SELECT * FROM pet WHERE pet_id=?", (prm[0],)).fetchone()
        return 200, {"pet": _pet_dono(c, pet)}


def h_apagar_pet(ctx, p, prm):
    agora = ctx.agora()
    arquivos = []
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        if c.execute("SELECT 1 FROM pet WHERE pet_id=? AND owner_id=?", (prm[0], d)).fetchone() is None:
            raise ErroApi(404, "NOT_FOUND", {})
        for r in c.execute("SELECT file_path, thumb_path FROM pet_photo WHERE pet_id=?", (prm[0],)).fetchall():
            arquivos += [r["file_path"], r["thumb_path"]]
        c.execute("DELETE FROM pet WHERE pet_id=?", (prm[0],))
    ctx.midia.apagar(arquivos, ctx.banco.marca())
    ctx.indice.reconstruir(ctx.banco)
    return 204, None


def _possiveis_achados(c, pet):
    """Ordena os achados listados da mesma espécie pela semelhança com as fotos do pet (busca do dono para os
    achados). Esse sentido da busca não foi medido no notebook."""
    fotos = c.execute("SELECT animal FROM pet_photo WHERE pet_id=?", (pet["pet_id"],)).fetchall()
    if not fotos:
        return []
    Q = np.vstack([np.frombuffer(f["animal"], dtype=np.float32) for f in fotos])
    pont = []
    for a in c.execute("SELECT * FROM sighting WHERE listed=1 AND species=? AND photo_deleted_at IS NULL",
                       (pet["species"],)).fetchall():
        v = np.frombuffer(a["animal"], dtype=np.float32)
        pont.append((float((Q @ v).max()), a["sighting_id"], a))
    pont.sort(key=lambda x: (-x[0], x[1]))
    return [_cartao_achado(a) for _, _, a in pont[:5]]


def h_perdido(ctx, p, prm):
    agora = ctx.agora()
    agora_s = C.iso(agora)
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        pet = c.execute("SELECT * FROM pet WHERE pet_id=? AND owner_id=?", (prm[0], d)).fetchone()
        if pet is None:
            raise ErroApi(404, "NOT_FOUND", {})
        if pet["status"] == "lost":
            ult = c.execute("SELECT sent_at FROM alert WHERE pet_id=? ORDER BY sent_at DESC LIMIT 1",
                            (prm[0],)).fetchone()
            raise ErroApi(409, "ALREADY_LOST", {"sent_at": ult["sent_at"] if ult else None})
        c.execute("UPDATE pet SET status='lost' WHERE pet_id=?", (prm[0],))
        recente = c.execute("SELECT sent_at, recipients FROM alert WHERE pet_id=? AND sent_at>? ORDER BY sent_at DESC"
                            " LIMIT 1", (prm[0], C.iso(agora - timedelta(hours=LIM["alerta_intervalo_horas"])))).fetchone()
        if recente is not None:   # alternar perdido/encontrado não dispara avisos de novo
            return 200, {"alert": {"sent_at": recente["sent_at"], "recipients": recente["recipients"],
                                   "queued": False}, "possible_sightings": _possiveis_achados(c, pet)}
        aid = R.novo_id("a")
        destinatarios = c.execute(
            "SELECT owner_id FROM owner WHERE alerts_opt_in=1 AND LOWER(area)=LOWER(?) AND owner_id<>?",
            (pet["area"], d)).fetchall()
        c.execute("INSERT INTO alert (alert_id, pet_id, area, sent_at, recipients, queued) VALUES (?,?,?,?,?,0)",
                  (aid, prm[0], pet["area"], agora_s, len(destinatarios)))
        enfileirado = False
        c.execute("SAVEPOINT avisos")
        try:
            for r in destinatarios:
                c.execute("INSERT INTO notice (notice_id, owner_id, alert_id, created_at, read_at)"
                          " VALUES (?,?,?,?,NULL)", (R.novo_id("n"), r["owner_id"], aid, agora_s))
            c.execute("RELEASE avisos")
        except sqlite3.Error:
            c.execute("ROLLBACK TO avisos")
            c.execute("RELEASE avisos")
            c.execute("UPDATE alert SET queued=1 WHERE alert_id=?", (aid,))
            enfileirado = True
        _evento(c, "alert_sent", agora, {"alert_id": aid, "recipients": len(destinatarios)})
        possiveis = _possiveis_achados(c, pet)
        return 200, {"alert": {"sent_at": agora_s, "recipients": len(destinatarios), "queued": enfileirado},
                     "possible_sightings": possiveis}


def h_achado_pet(ctx, p, prm):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        c.execute("UPDATE pet SET status='home' WHERE pet_id=? AND owner_id=? AND status<>'home'", (prm[0], d))
        pet = c.execute("SELECT * FROM pet WHERE pet_id=? AND owner_id=?", (prm[0], d)).fetchone()
        if pet is None:
            raise ErroApi(404, "NOT_FOUND", {})
        return 200, {"pet": _pet_dono(c, pet)}


def h_lista_perdidos(ctx, p, _):
    area = p.query.get("area")
    area = R.validar_area(area) if area is not None and area.strip() != "" else None
    with ctx.banco.tx() as c:
        if area:
            pets = c.execute("SELECT * FROM pet WHERE status='lost' AND LOWER(area)=LOWER(?)"
                             " ORDER BY created_at DESC LIMIT ?", (area, LIM["lista_lost_max"])).fetchall()
        else:
            pets = c.execute("SELECT * FROM pet WHERE status='lost' ORDER BY created_at DESC LIMIT ?",
                             (LIM["lista_lost_max"],)).fetchall()
        return 200, {"pets": [_cartao_pet(c, pt) for pt in pets]}


def h_avisos(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        linhas = c.execute("SELECT n.notice_id, n.alert_id, a.area, a.sent_at, a.pet_id FROM notice n"
                           " JOIN alert a ON a.alert_id = n.alert_id WHERE n.owner_id=?"
                           " ORDER BY a.sent_at DESC LIMIT 50", (d,)).fetchall()
        out = []
        for l in linhas:
            pet = c.execute("SELECT * FROM pet WHERE pet_id=?", (l["pet_id"],)).fetchone()
            if pet is not None:
                out.append({"alert_id": l["alert_id"], "area": l["area"], "sent_at": l["sent_at"],
                            "pet": _cartao_pet(c, pet)})
        # Marca como lidos só os avisos devolvidos pela consulta (inclusive os de pet já apagado), não todos os do dono.
        ids = [l["notice_id"] for l in linhas]
        if ids:
            c.execute("UPDATE notice SET read_at=? WHERE read_at IS NULL AND notice_id IN (%s)" % ",".join("?" * len(ids)),
                      [C.iso(agora)] + ids)
        return 200, {"notices": out}


def h_criar_achado(ctx, p, _):
    corpo = p.corpo
    especie = R.validar_especie(corpo.get("species"))
    cor = R.validar_cor(corpo.get("main_color"), nulo_ok=True)
    area = R.validar_area(corpo.get("area"))
    uid = corpo.get("upload_id")
    if not isinstance(uid, str) or not (6 <= len(uid) <= 64):
        raise invalido("upload_id")
    _limitar(ctx, p, "busca", LIM["buscas_hora_ip"])
    agora = ctx.agora()
    token = R.gerar_token(32)
    sid = R.novo_id("s")
    with ctx.banco.tx() as c:
        dono = dono_atual(c, p, agora)
        up = c.execute("SELECT * FROM upload WHERE upload_id=?", (uid,)).fetchone()
        if up is None or not upload_acessivel(up, dono, visita_hash(p)):
            raise invalido("upload_id")
        c.execute("INSERT INTO sighting (sighting_id, finder_token_hash, finder_token_expires, species, main_color,"
                  " area, file_path, thumb_path, animal, area_frac, listed, created_at, photo_deleted_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,0,?,NULL)",
                  (sid, R.hash_token(token), C.iso(agora + timedelta(days=LIM["link_dias"])), especie, cor, area,
                   up["file_path"], up["thumb_path"], up["animal"], up["area_frac"], C.iso(agora)))
        c.execute("DELETE FROM upload WHERE upload_id=?", (uid,))
        _contar_no_teto(c, "busca", agora)
        cands = _buscar(ctx.indice.snap, especie, cor, np.frombuffer(up["animal"], dtype=np.float32))
        _gravar_match(c, sid, cor, cands, C.iso(agora))
        cartoes = _cartoes(c, cands)
        _evento(c, "search_done", agora, {"sighting_id": sid, "species": especie,
                                          "color_used": cor is not None, "n_candidates": len(cartoes)})
        garantir_chave(p)
        c.execute("INSERT INTO browser_sighting (key_hash, sighting_id, expires_at) VALUES (?,?,?)",
                  (_hash_chave(p, "finder"), sid, C.iso(agora + timedelta(days=LIM["link_dias"]))))
    return 201, {"sighting_id": sid, "finder_token": token, "candidates": cartoes,
                 "filter_used": {"species": especie, "main_color": cor}}


def h_buscar_de_novo(ctx, p, prm):
    cor = R.validar_cor(p.corpo.get("main_color"), nulo_ok=True)
    _limitar(ctx, p, "busca", LIM["buscas_hora_ip"])
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        s = exigir_achado(c, p, agora, prm[0])
        _contar_no_teto(c, "busca", agora)
        cands = _buscar(ctx.indice.snap, s["species"], cor, np.frombuffer(s["animal"], dtype=np.float32))
        _gravar_match(c, s["sighting_id"], cor, cands, C.iso(agora))
        return 200, {"candidates": _cartoes(c, cands), "filter_used": {"species": s["species"], "main_color": cor}}


def h_listar_achado(ctx, p, prm):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        s = exigir_achado(c, p, agora, prm[0])
        if not s["listed"]:
            c.execute("UPDATE sighting SET listed=1 WHERE sighting_id=?", (s["sighting_id"],))
            _evento(c, "sighting_listed", agora, {"sighting_id": s["sighting_id"]})
    return 200, {"listed": True}


def h_apagar_achado(ctx, p, prm):
    """Quem achou apaga o próprio envio: foto, buscas e conversas ligadas a ele."""
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        s = exigir_achado(c, p, agora, prm[0])
        c.execute("DELETE FROM sighting WHERE sighting_id=?", (s["sighting_id"],))
        _evento(c, "sighting_erased", agora, {})
    ctx.midia.apagar([s["file_path"], s["thumb_path"]], ctx.banco.marca())
    return 204, None


def h_abrir_conversa(ctx, p, _):
    agora = ctx.agora()
    sid = p.corpo.get("sighting_id")
    pid = p.corpo.get("pet_id")
    if not isinstance(sid, str) or not isinstance(pid, str):
        raise invalido("sighting_id")
    with ctx.banco.tx() as c:
        ach = achado_do_cabecalho(c, p, agora)
        if ach is None or ach["sighting_id"] != sid:
            raise ErroApi(403, "FORBIDDEN", {})
        if c.execute("SELECT 1 FROM pet WHERE pet_id=?", (pid,)).fetchone() is None:
            raise ErroApi(403, "FORBIDDEN", {})
        ofertados = set()
        for m in c.execute('SELECT candidates_json FROM "match" WHERE sighting_id=?', (sid,)).fetchall():
            ofertados.update(x["pet_id"] for x in json.loads(m["candidates_json"]))
        if pid not in ofertados:
            raise ErroApi(403, "FORBIDDEN", {})
        ex = c.execute("SELECT thread_id FROM thread WHERE sighting_id=? AND pet_id=?", (sid, pid)).fetchone()
        if ex is not None:
            return 201, {"thread_id": ex["thread_id"]}
        n = c.execute("SELECT COUNT(*) FROM thread WHERE sighting_id=? AND state<>'closed'", (sid,)).fetchone()[0]
        if n >= LIM["conversas_por_achado"]:
            raise ErroApi(409, "THREAD_LIMIT", {})
        tid = R.novo_id("t")
        c.execute("INSERT INTO thread (thread_id, sighting_id, pet_id, state, owner_confirmed_at, created_at,"
                  " closed_at) VALUES (?,?,?,'pending_owner',NULL,?,NULL)", (tid, sid, pid, C.iso(agora)))
        _evento(c, "thread_opened", agora, {"thread_id": tid})
        return 201, {"thread_id": tid}


def h_listar_conversas(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        linhas = c.execute("SELECT t.thread_id, t.pet_id, t.state, t.created_at FROM thread t"
                           " JOIN pet pe ON pe.pet_id = t.pet_id WHERE pe.owner_id=? ORDER BY t.created_at DESC",
                           (d,)).fetchall()
        return 200, {"threads": [dict(l) for l in linhas]}


def h_ver_conversa(ctx, p, prm):
    agora = ctx.agora()
    agora_s = C.iso(agora)
    with ctx.banco.tx() as c:
        t = _conversa(c, prm[0])
        if t is None:
            raise ErroApi(403, "FORBIDDEN", {})
        papel = papel_conversa(c, p, agora, t)
        s = c.execute("SELECT * FROM sighting WHERE sighting_id=?", (t["sighting_id"],)).fetchone()
        pet = c.execute("SELECT * FROM pet WHERE pet_id=?", (t["pet_id"],)).fetchone()
        msgs = c.execute("SELECT sender_role, text, sent_at FROM message WHERE thread_id=?"
                         " ORDER BY sent_at, rowid", (prm[0],)).fetchall()
        corpo = {
            "state": t["state"], "role": papel, "pet": _cartao_pet(c, pet),
            "sighting": {"thumb_url": f"/media/{s['sighting_id']}.jpg", "area": s["area"],
                         "created_at": s["created_at"]},
            "pet_registered_at": t["pet_created"] if (papel == "owner" or t["state"] != "pending_owner") else None,
            "owner_confirmed_at": t["owner_confirmed_at"],
            "messages": [dict(m) for m in msgs],
        }
        if papel == "owner":
            travado = t["m_until"] if (t["m_until"] and t["m_until"] > agora_s) else None
            tent = 0 if (t["m_until"] and travado is None) else (t["m_att"] or 0)
            corpo["mark"] = {"attempts_left": max(0, LIM["sinal_erros"] - tent), "locked_until": travado}
        return 200, corpo


def h_confirmar(ctx, p, prm):
    agora = ctx.agora()
    agora_s = C.iso(agora)
    ok = False
    resultado = None

    def conferir(c):
        t = _conversa(c, prm[0])
        if t is None or p.token_achado is not None:
            raise ErroApi(403, "FORBIDDEN", {})
        d = dono_atual(c, p, agora)
        if d is None or not R.iguais(t["pet_owner"], d):
            raise ErroApi(403, "FORBIDDEN", {})
        if t["state"] == "closed":
            raise ErroApi(409, "CLOSED", {})
        if t["state"] != "open" and t["m_until"] and t["m_until"] > agora_s:
            raise ErroApi(423, "MARK_LOCKED", {"until": t["m_until"]})
        return t

    with ctx.banco.tx() as c:
        t = conferir(c)
        norm = R.validar_sinal(p.corpo.get("secret_mark"))
    if t["state"] == "open":      # já confirmada: nada a conferir nem a gravar
        return 200, {"confirmed": True}
    calc = R.hash_sinal(norm, bytes(t["s_salt"]), t["s_iters"])   # lento: fora da transação
    with ctx.banco.tx() as c:
        # Relido: se outras tentativas travaram a marca enquanto esta calculava, nem a certa passa.
        t = conferir(c)
        tent = 0 if t["m_until"] else (t["m_att"] or 0)
        if hmac.compare_digest(calc, bytes(t["s_hash"])):
            c.execute("UPDATE pet SET mark_attempts=0, mark_locked_until=NULL WHERE pet_id=?", (t["pet_id"],))
            if t["state"] == "pending_owner":
                c.execute("UPDATE thread SET state='open', owner_confirmed_at=? WHERE thread_id=?", (agora_s, prm[0]))
            _evento(c, "owner_confirmed", agora, {"thread_id": prm[0]})
            ok = True
        else:
            tent += 1
            if tent >= LIM["sinal_erros"]:
                ate = C.iso(agora + timedelta(hours=LIM["sinal_bloqueio_horas"]))
                c.execute("UPDATE pet SET mark_attempts=0, mark_locked_until=? WHERE pet_id=?", (ate, t["pet_id"]))
                _evento(c, "mark_locked", agora, {"thread_id": prm[0]})
                resultado = ("locked", ate)
            else:
                c.execute("UPDATE pet SET mark_attempts=?, mark_locked_until=NULL WHERE pet_id=?",
                          (tent, t["pet_id"]))
                _evento(c, "mark_failed", agora, {"thread_id": prm[0]})
                resultado = ("mismatch", LIM["sinal_erros"] - tent)
    if ok:
        return 200, {"confirmed": True}
    if resultado[0] == "locked":
        raise ErroApi(423, "MARK_LOCKED", {"until": resultado[1]})
    raise ErroApi(403, "MARK_MISMATCH", {"attempts_left": resultado[1]})


def h_mensagem(ctx, p, prm):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        t = _conversa(c, prm[0])
        if t is None:
            raise ErroApi(403, "FORBIDDEN", {})
        papel = papel_conversa(c, p, agora, t)
        if t["state"] == "closed":
            raise ErroApi(409, "CLOSED", {})
        if t["state"] == "pending_owner":
            raise ErroApi(409, "NOT_CONFIRMED", {})
        texto = R.validar_mensagem(p.corpo.get("text"))
        hoje = c.execute("SELECT COUNT(*) FROM message WHERE thread_id=? AND sender_role=? AND sent_at LIKE ?",
                         (prm[0], papel, C.iso(agora)[:10] + "%")).fetchone()[0]
        if hoje >= LIM["mensagens_dia"]:
            # O contador é do dia UTC: esperar até a próxima meia-noite UTC.
            espera = max(1, 86400 - (agora.hour * 3600 + agora.minute * 60 + agora.second))
            raise ErroApi(429, "RATE_LIMIT", {"retry_after_s": espera, "action": "mensagem"})
        sent = C.iso(agora)
        c.execute("INSERT INTO message (message_id, thread_id, sender_role, text, sent_at) VALUES (?,?,?,?,?)",
                  (R.novo_id("m"), prm[0], papel, texto, sent))
        return 201, {"message": {"sender_role": papel, "text": texto, "sent_at": sent}}


def h_fechar(ctx, p, prm):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        t = _conversa(c, prm[0])
        if t is None:
            raise ErroApi(403, "FORBIDDEN", {})
        papel_conversa(c, p, agora, t)
        c.execute("UPDATE thread SET state='closed', closed_at=? WHERE thread_id=? AND state<>'closed'",
                  (C.iso(agora), prm[0]))
        return 200, {"state": "closed"}


def h_denuncia(ctx, p, _):
    tipo = p.corpo.get("target_type")
    alvo = p.corpo.get("target_id")
    if tipo not in ("pet", "sighting", "thread"):
        raise invalido("target_type")
    if not isinstance(alvo, str) or not (6 <= len(alvo) <= 64):
        raise invalido("target_id")
    motivo = R.validar_texto_curto(p.corpo.get("reason"), "reason", LIM["motivo_chars"])
    if not motivo:
        raise invalido("reason")
    consulta = {"pet": "SELECT 1 FROM pet WHERE pet_id=?",
                "sighting": "SELECT 1 FROM sighting WHERE sighting_id=?",
                "thread": "SELECT 1 FROM thread WHERE thread_id=?"}[tipo]
    _limitar(ctx, p, "denuncia", LIM["denuncias_hora_ip"])
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        if c.execute(consulta, (alvo,)).fetchone() is None:
            raise ErroApi(404, "NOT_FOUND", {})
        _contar_no_teto(c, "denuncia", agora)
        rid = _denunciar(c, tipo, alvo, motivo, agora)
    return 201, {"report_id": rid}


def h_assinar(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        res = pagamentos.assinar(c, ctx, d, p.corpo, agora)
        _evento(c, "payment_simulated", agora, {"status": res["status"]})
    if res["status"] == "declined":
        raise ErroApi(402, "PAYMENT_DECLINED", {"payment_id": res["payment"]["payment_id"]})
    return 201, {"subscription": res["subscription"], "payment": res["payment"]}


def h_cancelar(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        if not pagamentos.cancelar(c, d, agora):
            raise ErroApi(404, "NOT_FOUND", {})
        _evento(c, "subscription_cancelled", agora, {})
    return 200, {"status": "cancelled"}


def h_patrocinio(ctx, p, _):
    """Patrocínio avulso, simulado, sem conta. O nome digitado não aparece no painel nem no cartaz."""
    nome, valor, simular = pagamentos.validar_patrocinio(p.corpo)
    _limitar_dia(ctx, p, "patrocinio", LIM["patrocinio_dia_ip"])
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        res = pagamentos.registrar_patrocinio(c, nome, valor, simular, agora)
        _evento(c, "sponsor_simulated", agora, {"status": res["status"]})
    if res["status"] == "declined":
        raise ErroApi(402, "PAYMENT_DECLINED", {"payment_id": res["payment"]["payment_id"]})
    pg = res["payment"]
    return 201, {"payment": {"amount_sen": pg["amount_sen"], "fee_sen": pg["fee_sen"],
                             "sponsor_name": pg["sponsor_name"], "simulated": True}}


def h_meus_pagamentos(ctx, p, _):
    agora = ctx.agora()
    with ctx.banco.tx() as c:
        d = exigir_dono(c, p, agora)
        return 200, {"payments": pagamentos.meus_pagamentos(c, d, LIM["meus_pagamentos_max"])}


def h_painel(ctx, p, _):
    agora = ctx.agora()
    mes = p.query.get("month") or C.iso(agora)[:7]
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes):
        raise invalido("month")
    with ctx.banco.tx() as c:
        return 200, pagamentos.painel(c, mes, ctx.cfg.hospedagem_sen)


def h_midia(ctx, p, prm):
    agora = ctx.agora()
    ident = prm[0]
    prefixo = ident.split("_", 1)[0]
    with ctx.banco.tx() as c:
        if prefixo == "ph":
            r = c.execute("SELECT thumb_path FROM pet_photo WHERE photo_id=?", (ident,)).fetchone()
            if r is None:
                raise ErroApi(404, "NOT_FOUND", {})
            nome = r["thumb_path"]
        elif prefixo == "up":
            r = c.execute("SELECT * FROM upload WHERE upload_id=?", (ident,)).fetchone()
            if r is None:
                raise ErroApi(404, "NOT_FOUND", {})
            if not upload_acessivel(r, dono_atual(c, p, agora), visita_hash(p)):
                raise ErroApi(403, "FORBIDDEN", {})
            nome = r["thumb_path"]
        else:
            s = c.execute("SELECT * FROM sighting WHERE sighting_id=?", (ident,)).fetchone()
            if s is None:
                raise ErroApi(404, "NOT_FOUND", {})
            # Achado registrado: só quem tem conta de dono vê (é a lista de possíveis avistamentos).
            permitido = bool(s["listed"]) and dono_atual(c, p, agora) is not None
            if not permitido and p.chave:
                permitido = c.execute("SELECT 1 FROM browser_sighting WHERE key_hash=? AND sighting_id=?"
                                      " AND expires_at>?",
                                      (_hash_chave(p, "finder"), ident, C.iso(agora))).fetchone() is not None
            if not permitido:
                d = dono_atual(c, p, agora)
                if d is not None:
                    permitido = c.execute("SELECT 1 FROM thread t JOIN pet pe ON pe.pet_id = t.pet_id"
                                          " WHERE t.sighting_id=? AND pe.owner_id=? LIMIT 1",
                                          (ident, d)).fetchone() is not None
            if not permitido:
                raise ErroApi(403, "FORBIDDEN", {})
            nome = s["thumb_path"]
            if not nome:
                raise ErroApi(404, "NOT_FOUND", {})
    try:
        dados = ctx.midia.ler(nome)
    except OSError:
        raise ErroApi(404, "NOT_FOUND", {})
    return 200, Binario(dados, "image/jpeg")


def h_amostras(ctx, p, _):
    return 200, {"samples": [{"file": f, "species": sp, "label": lab} for f, (sp, lab) in ctx.amostras.items()]}


def h_amostra(ctx, p, prm):
    arq = prm[0]
    if arq not in ctx.amostras:
        raise ErroApi(404, "NOT_FOUND", {})
    try:
        with open(os.path.join(ctx.cfg.amostras_dir, arq), "rb") as f:
            dados = f.read()
    except OSError:
        raise ErroApi(404, "NOT_FOUND", {})
    return 200, Binario(dados, "image/jpeg", "public, max-age=3600")


ID = r"([A-Za-z0-9_-]{6,64})"
ROTAS = [
    ("GET", r"/api/health", h_saude),
    ("GET", r"/api/config", h_config),
    ("GET", r"/api/visit", h_visita),
    ("GET", r"/api/diag/xff", h_diag_xff),
    ("POST", r"/api/session", h_sessao),
    ("GET", r"/api/me", h_me),
    ("DELETE", r"/api/me", h_apagar_conta),
    ("POST", r"/api/photos", h_fotos),
    ("POST", r"/api/pets", h_criar_pet),
    ("GET", r"/api/pets", h_listar_pets),
    ("POST", rf"/api/pets/{ID}/photos", h_fotos_pet),
    ("DELETE", rf"/api/pets/{ID}", h_apagar_pet),
    ("POST", rf"/api/pets/{ID}/lost", h_perdido),
    ("POST", rf"/api/pets/{ID}/found", h_achado_pet),
    ("GET", r"/api/lost", h_lista_perdidos),
    ("GET", r"/api/notices", h_avisos),
    ("POST", r"/api/sightings", h_criar_achado),
    ("POST", rf"/api/sightings/{ID}/search", h_buscar_de_novo),
    ("POST", rf"/api/sightings/{ID}/list", h_listar_achado),
    ("DELETE", rf"/api/sightings/{ID}", h_apagar_achado),
    ("POST", r"/api/threads", h_abrir_conversa),
    ("GET", r"/api/threads", h_listar_conversas),
    ("GET", rf"/api/threads/{ID}", h_ver_conversa),
    ("POST", rf"/api/threads/{ID}/confirm", h_confirmar),
    ("POST", rf"/api/threads/{ID}/messages", h_mensagem),
    ("POST", rf"/api/threads/{ID}/close", h_fechar),
    ("POST", r"/api/reports", h_denuncia),
    ("POST", r"/api/subscription", h_assinar),
    ("DELETE", r"/api/subscription", h_cancelar),
    ("GET", r"/api/panel", h_painel),
    ("POST", r"/api/sponsor", h_patrocinio),
    ("GET", r"/api/my-payments", h_meus_pagamentos),
    ("GET", r"/media/((?:ph|up|s)_[A-Za-z0-9_-]{8,64})\.jpg", h_midia),
    ("GET", r"/demo/samples\.json", h_amostras),
    ("GET", r"/demo/samples/([^/]+)", h_amostra),
]
COMPILADAS = [(m, re.compile(rx), fn) for m, rx, fn in ROTAS]


def roteia(metodo, caminho):
    metodos = []
    for m, rx, fn in COMPILADAS:
        mm = rx.fullmatch(caminho)
        if mm:
            if m == metodo:
                return fn, mm.groups()
            metodos.append(m)
    if metodos:
        raise ErroApi(405, "METHOD_NOT_ALLOWED", {})
    raise ErroApi(404, "NOT_FOUND", {})


def _ip_normal(texto):
    """Endereço em forma única. IPv6 vira a rede /64, que costuma ser de um só cliente."""
    try:
        ip = ipaddress.ip_address(texto.strip().strip("[]"))
    except ValueError:
        return "invalido"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((int(ip), 64), strict=False))
    return str(ip)


def servir_estatico(caminho, publico=False):
    rel = caminho.lstrip("/") or "index.html"
    if rel.endswith("/"):
        rel += "index.html"
    partes = rel.split("/")
    if any(x in ("", ".", "..") or x.startswith(".") or "\\" in x or ":" in x for x in partes):
        raise ErroApi(404, "NOT_FOUND", {})
    tipo = TIPOS.get(os.path.splitext(rel)[1].lower())
    if tipo is None:
        raise ErroApi(404, "NOT_FOUND", {})
    base = os.path.realpath(C.WEB_DIR)
    alvo = os.path.realpath(os.path.join(base, *partes))
    if not alvo.startswith(base + os.sep) or not os.path.isfile(alvo):
        raise ErroApi(404, "NOT_FOUND", {})
    with open(alvo, "rb") as f:
        # Só arquivo de tela pode ficar na CDN, e por pouco tempo: um deploy do Cloud Run não limpa a CDN.
        return 200, Binario(f.read(), tipo, "public, max-age=60, s-maxage=300" if publico else "no-cache")


class Manipulador(BaseHTTPRequestHandler):
    server_version = "BalikRumah"
    sys_version = ""
    timeout = 20

    def log_message(self, fmt, *args):
        return  # sem registro de pedidos: não guardar caminhos nem IPs

    def do_GET(self):
        self._tratar("GET")

    def do_HEAD(self):
        self._tratar("GET")     # _enviar não manda o corpo

    def send_error(self, code, message=None, explain=None):
        """Erros da própria biblioteca (método estranho, pedido malformado), sem página padrão nem cache."""
        self.close_connection = True
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", PRIVADO)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

    def do_POST(self):
        self._tratar("POST")

    def do_DELETE(self):
        self._tratar("DELETE")

    def do_PUT(self):
        self._tratar("PUT")

    def do_PATCH(self):
        self._tratar("PATCH")

    def _ler_corpo(self, n):
        """Lê n bytes com prazo total: enviar um byte de cada vez não segura uma vaga para sempre."""
        fim = time.monotonic() + C.PRAZO_CORPO_S
        partes, resta = [], n
        while resta > 0:
            try:
                bloco = self.rfile.read1(min(1 << 20, resta))
            except TimeoutError:
                bloco = b""
            if not bloco or time.monotonic() > fim:
                self.close_connection = True
                raise ErroApi(408, "TOO_SLOW", {})
            partes.append(bloco)
            resta -= len(bloco)
        return b"".join(partes)

    def _corpo(self, ctx, foto):
        origem = (self.headers.get("Origin") or "").lower()
        host = (self.headers.get("Host") or "").lower()
        aceitas = {f"http://{host}"} if host else set()
        if ctx.cfg.origem_publica:
            aceitas.add(ctx.cfg.origem_publica)
        if not host or origem not in aceitas:
            raise ErroApi(403, "FORBIDDEN_ORIGIN", {})
        cl = self.headers.get("Content-Length")
        if cl is None or not (cl.isascii() and cl.isdigit()):
            raise ErroApi(411, "LENGTH_REQUIRED", {})
        n = int(cl)
        if n > (LIM["corpo_bytes"] if foto else C.CORPO_COMUM_BYTES):
            self.close_connection = True
            self._sobra = n
            raise ErroApi(413, "TOO_LARGE", {})
        ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ct != "application/json":
            raise ErroApi(415, "UNSUPPORTED_MEDIA_TYPE", {})
        bruto = self._ler_corpo(n)
        if foto:      # só depois de receber tudo: envio lento não segura vaga
            if not ctx.vagas_foto.acquire(timeout=C.ESPERA_VAGA_S):
                raise ErroApi(503, "DEMO_BUSY", {})
            self._vaga = True
        if not bruto:
            return {}
        try:
            obj = json.loads(bruto.decode("utf-8"))
            if not foto:
                json.dumps(obj, ensure_ascii=False).encode("utf-8")   # recusa \ud800 e parecidos, que não dá para guardar
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise ErroApi(400, "BAD_JSON", {})
        if not isinstance(obj, dict):
            raise ErroApi(400, "BAD_JSON", {})
        return obj

    def _executar(self, ctx, fn, grupos, p):
        """Roda o pedido e só volta depois que a mudança está guardada (também quando o pedido termina em erro,
        como uma tentativa errada da marca secreta). Se outra máquina gravou antes, refaz sobre os dados dela."""
        for _ in range(3):
            ctx.banco.iniciar_pedido()
            ctx.faxina_no_pedido()
            erro = resp = None
            try:
                resp = fn(ctx, p, grupos)
            except ErroApi as e:
                erro = e
            except A.ErroArmazem as e:
                print(f"ERRO: armazém: {e}", file=sys.stderr)
                raise ErroApi(503, "SAVE_FAILED", {})
            try:
                ctx.guardar()
            except A.Conflito:
                if p.metodo in MUDAM:
                    continue
            except A.ErroArmazem as e:
                print(f"ERRO: armazém: {e}", file=sys.stderr)
                if p.metodo in MUDAM:
                    raise ErroApi(503, "SAVE_FAILED", {})
            if erro is not None:
                raise erro
            return resp
        raise ErroApi(503, "SAVE_FAILED", {})

    def _tratar(self, metodo):
        ctx = self.server.ctx
        self._vaga = False
        try:
            partes = urlsplit(self.path)
            caminho = partes.path
            query = {k: v[0] for k, v in parse_qs(partes.query, keep_blank_values=True).items()}
            if caminho.startswith(("/api/", "/media/", "/demo/")):
                fn, grupos = roteia(metodo, caminho)
                corpo = self._corpo(ctx, caminho == "/api/photos") if metodo in MUDAM else {}
                p = Pedido(metodo, caminho, query, self._ip_cliente(ctx),
                           _ler_cookies(self.headers.get("Cookie")),
                           self.headers.get(CABECALHO_ACHADO), corpo)
                p.seguro = ctx.cfg.cookie_seguro
                p.cabecalhos = self.headers
                if metodo in MUDAM and ctx.cfg.confiar_proxy:
                    chaves = {ctx.chave_ip(p.ip): C.ESCRITAS_HORA}
                    if p.chave:
                        chaves[_hash_chave(p, "rate")] = C.ESCRITAS_HORA
                    if ctx.ritmo.passou(chaves):
                        raise ErroApi(429, "RATE_LIMIT", {"retry_after_s": 3600, "action": "geral"})
                    if ctx.ritmo.passou({"todos": C.ESCRITAS_HORA_TODOS}):
                        raise ErroApi(503, "DEMO_BUSY", {})
                status, resp = self._executar(ctx, fn, grupos, p)
                self._enviar(status, resp, p.novos_cookies, api=True)
            else:
                if metodo != "GET":
                    raise ErroApi(405, "METHOD_NOT_ALLOWED", {})
                status, resp = servir_estatico(caminho, ctx.cfg.cookie_seguro)
                self._enviar(status, resp, [], api=False)
        except ErroApi as e:
            self._enviar(e.status, {"error": {"code": e.code, "detail": e.detail}}, [], api=True)
            self._descartar_sobra()
        except Exception:
            traceback.print_exc(file=sys.stderr)  # registro interno; nada disso vai ao cliente
            self._enviar(500, {"error": {"code": "INTERNAL", "detail": {}}}, [], api=True)
        finally:
            if self._vaga:
                ctx.vagas_foto.release()

    def _ip_cliente(self, ctx):
        """Sem BR_TRUST_PROXY=1, o cabeçalho X-Forwarded-For é ignorado. Com ele, vale a posição configurada,
        contada do fim, porque o começo da lista pode ser inventado pelo cliente. Lista mais curta que a posição:
        vale o último endereço."""
        if ctx.cfg.confiar_proxy:
            lista = [x.strip() for x in (self.headers.get("X-Forwarded-For") or "").split(",") if x.strip()]
            if lista:
                pos = ctx.cfg.posicao_ip
                return _ip_normal(lista[-pos] if len(lista) >= pos else lista[-1])
        return self.client_address[0]

    def _descartar_sobra(self):
        """Depois de responder 413, lê e joga fora o que o cliente ainda manda; sem isso, no Windows, a conexão
        é abortada antes de ele ler a resposta. No máximo 2 segundos no total."""
        resta, self._sobra = getattr(self, "_sobra", 0), 0
        if not resta:
            return
        try:
            self.wfile.flush()
            self.connection.settimeout(1)
            fim = time.monotonic() + 2
            while resta > 0 and time.monotonic() < fim:
                bloco = self.rfile.read1(min(65536, resta))
                if not bloco:
                    break
                resta -= len(bloco)
        except OSError:
            pass

    def _enviar(self, status, resp, cookies, api):
        if status == 204 or resp is None:
            corpo, tipo, cache = b"", None, PRIVADO
        elif isinstance(resp, Binario):
            corpo, tipo, cache = resp.dados, resp.tipo, resp.cache
        else:
            corpo = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            tipo, cache = "application/json; charset=utf-8", PRIVADO
        self.send_response(status)
        if tipo:
            self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", PRIVADO if cookies else cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # Só o widget pode ser incorporado por outros sites; ele não mostra dados de conta.
        quadro = "*" if urlsplit(self.path).path == "/widget.html" else "'self'"
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; object-src 'none';"
                         f" base-uri 'none'; form-action 'self'; frame-ancestors {quadro}")
        for ck in cookies:
            self.send_header("Set-Cookie", ck)
        self.end_headers()
        if corpo and self.command != "HEAD":
            self.wfile.write(corpo)


class Servidor(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, cfg):
        self.ctx = Contexto(cfg)
        try:
            super().__init__((cfg.host, cfg.porta), Manipulador)
        except BaseException:
            self.ctx.fechar()
            raise


def criar_servidor(cfg):
    return Servidor(cfg)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Balik Rumah, servidor local (demonstração)")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    extra = {}
    if a.host:
        extra["host"] = a.host
    if a.port:
        extra["porta"] = a.port
    cfg = C.carregar_config(**extra)
    if cfg.host not in ("127.0.0.1", "localhost", "::1"):
        print("AVISO: escutando fora de 127.0.0.1: qualquer pessoa na rede alcança a demonstração.", file=sys.stderr)
    srv = criar_servidor(cfg)
    if not srv.ctx.embedder.frozen_ok:
        print("AVISO: processar.py difere do hash de CONGELAMENTO.md.", file=sys.stderr)
    print(f"Balik Rumah em http://{cfg.host}:{srv.server_address[1]} (embedder={cfg.embedder})", flush=True)

    def parar(*_):     # o Cloud Run avisa antes de desligar; tudo que foi respondido já está guardado
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, parar)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        srv.ctx.fechar()


if __name__ == "__main__":
    main()
