"""Bucket simulado, em 127.0.0.1, com o pedaço da API JSON do Cloud Storage que armazem.py usa.

Só para teste. Guarda tudo em memória e permite provocar falhas:
  falhas:  lista de (metodo, trecho do caminho, resposta) usada uma vez cada; resposta é um código HTTP,
           "derruba" (fecha a conexão sem fazer nada) ou "perde" (faz a operação e fecha sem responder)
  atraso:  segundos de espera em cada pedido, para imitar a rede
"""
import base64
import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

BUCKET = "balde-teste"


class BucketFalso(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Pedidos)
        self.objetos = {}      # nome -> (bytes, geração, criado em)
        self.falhas, self.atraso, self.pedidos = [], 0.0, []
        self.trava, self._ger = threading.Lock(), 1000
        self.endereco = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def por(self, nome, dados, criado=None):
        with self.trava:
            self._ger += 1
            self.objetos[nome] = (dados, self._ger, criado or datetime.now(timezone.utc))
            return self._ger

    def nomes(self, prefixo=""):
        with self.trava:
            return sorted(n for n in self.objetos if n.startswith(prefixo))

    def handle_error(self, *_):
        pass


class _Pedidos(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *_):
        pass

    def _falha(self, metodo):
        with self.server.trava:
            for i, (m, trecho, resp) in enumerate(self.server.falhas):
                if m == metodo and trecho in unquote(self.path):
                    return self.server.falhas.pop(i)[2]
        return None

    def _responder(self, status, corpo=b"", cab=None):
        if self._perde:
            self.close_connection = True
            return
        self.send_response(status)
        for k, v in (cab or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _json(self, status, obj):
        self._responder(status, json.dumps(obj).encode(), {"Content-Type": "application/json"})

    @staticmethod
    def _meta(nome, obj):
        return {"name": nome, "generation": str(obj[1]), "timeCreated": obj[2].isoformat().replace("+00:00", "Z"),
                "md5Hash": base64.b64encode(hashlib.md5(obj[0]).digest()).decode()}

    def _tratar(self, metodo):
        s = self.server
        corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        time.sleep(s.atraso)
        self._perde = False
        falha = self._falha(metodo)
        s.pedidos.append((metodo, unquote(urlsplit(self.path).path)))
        if falha == "derruba":
            self.close_connection = True
            return
        if falha == "perde":
            self._perde = True
        elif falha is not None:
            return self._json(falha, {"error": {"code": falha}})
        if self.headers.get("Authorization") != "Bearer simulado":
            return self._json(401, {})
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if f"/b/{BUCKET}/o" not in u.path:
            return self._json(404, {"error": {"code": 404, "message": "The specified bucket does not exist."}})
        if metodo == "POST":
            nome = q["name"]
            with s.trava:
                atual = s.objetos.get(nome)
                esperada = q.get("ifGenerationMatch")
                if esperada is not None and int(esperada) != (atual[1] if atual else 0):
                    return self._json(412, {})
            s.por(nome, corpo)
            return self._json(200, self._meta(nome, s.objetos[nome]))
        nome = unquote(u.path.split("/o/", 1)[1]) if "/o/" in u.path else None
        if nome is None:
            with s.trava:
                itens = [self._meta(n, o) for n, o in sorted(s.objetos.items()) if n.startswith(q.get("prefix", ""))]
            ini = int(q.get("pageToken") or 0)
            tam = int(q.get("maxResults") or 50)      # página curta de propósito, para testar a continuação
            resp = {"items": itens[ini:ini + tam]}
            if ini + tam < len(itens):
                resp["nextPageToken"] = str(ini + tam)
            return self._json(200, resp)
        with s.trava:
            obj = s.objetos.get(nome)
            if obj and metodo == "DELETE":
                del s.objetos[nome]
        if obj is None:
            return self._json(404, {})
        if metodo == "DELETE":
            return self._responder(204)
        if q.get("alt") == "media":
            return self._responder(200, obj[0], {"x-goog-generation": str(obj[1])})
        return self._json(200, self._meta(nome, obj))

    def do_GET(self):
        self._tratar("GET")

    def do_POST(self):
        self._tratar("POST")

    def do_DELETE(self):
        self._tratar("DELETE")
