"""Cópia durável do banco e das fotos em um bucket (Cloud Storage), só com a biblioteca padrão.

Sem BR_BUCKET, nada daqui fala com a rede: as fotos ficam na pasta de mídia, como sempre.

Com BR_BUCKET:
- o disco da máquina é descartável. O banco é restaurado do bucket na partida e regravado ANTES de responder
  a cada pedido que mudou dados (Armazem.garantir);
- a gravação usa a precondição de geração do bucket. Se outra máquina gravou antes, a cópia dela vale: o banco
  local é recarregado e quem chamou recebe Conflito, para refazer o pedido sobre os dados novos;
- na partida, só "não existe" confirmado permite começar do banco inicial. Qualquer outro erro interrompe a
  partida, para nunca gravar um banco vazio por cima da cópia boa;
- fotos apagadas saem do bucket depois que o banco sem elas foi gravado. O que sobrar por falha é tentado de novo
  nos pedidos seguintes e, na faxina, tudo que o banco não cita é apagado.
"""
import base64
import collections
import concurrent.futures
import hashlib
import http.client
import json
import os
import random
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit

NOME_MIDIA = re.compile(r"[A-Za-z0-9_-]{8,64}(_t)?\.jpg")
OBJETO_BANCO = "estado/app.db"
PASTA_MIDIA = "media/"
ENDERECO_GCS = "https://storage.googleapis.com"
METADADOS = "metadata.google.internal"
ESPERAS = (0.2, 0.6, 1.5)          # entre as tentativas de uma mesma operação
INTERVALO_BANCO = 1.05             # o Cloud Storage aceita cerca de uma gravação por segundo no mesmo objeto
PAUSA_FALHA = 3.0                  # depois de uma falha, responder logo por este tempo em vez de enfileirar esperas
FOLGA_ORFA = timedelta(hours=1)    # foto sem dono no banco só é apagada depois disto (outra máquina pode estar gravando)


class ErroArmazem(Exception):
    """O bucket não respondeu como devia. A mensagem é só para o registro interno."""


class NaoExiste(ErroArmazem):
    pass


class Precondicao(ErroArmazem):
    """A geração do objeto não é a esperada: outra máquina gravou."""


class Conflito(Exception):
    """O banco local foi trocado pelo do bucket. O pedido precisa ser refeito."""


class Gcs:
    """Cliente mínimo da API JSON do Cloud Storage. Uma conexão por vez em uso, com reaproveitamento."""

    def __init__(self, bucket, endereco=ENDERECO_GCS, prazo=15):
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]", bucket):
            raise ValueError("BR_BUCKET inválido: só o nome do bucket, sem gs://")
        p = urlsplit(endereco)
        self._simulado = p.hostname in ("127.0.0.1", "localhost")
        if p.scheme != "https" and not self._simulado:
            raise ValueError("BR_GCS_ENDPOINT precisa ser https (http só em 127.0.0.1, para teste)")
        self._tls, self._host, self._porta = p.scheme == "https", p.hostname, p.port
        self._b = quote(bucket, safe="")
        self._prazo = prazo
        self._livres = collections.deque()
        self._token, self._token_ate = None, 0.0
        self._lock_token = threading.Lock()

    def _credencial(self, renovar=False):
        if self._simulado:
            return "simulado"
        with self._lock_token:
            if renovar or self._token is None or time.monotonic() > self._token_ate:
                con = http.client.HTTPConnection(METADADOS, timeout=5)
                try:
                    con.request("GET", "/computeMetadata/v1/instance/service-accounts/default/token",
                                headers={"Metadata-Flavor": "Google"})
                    r = con.getresponse()
                    dados = r.read()
                    if r.status != 200:
                        raise ErroArmazem(f"servidor de metadados respondeu {r.status}")
                    obj = json.loads(dados)
                finally:
                    con.close()
                self._token = obj["access_token"]
                self._token_ate = time.monotonic() + max(0, int(obj.get("expires_in", 0)) - 300)
            return self._token

    def _uma_vez(self, metodo, caminho, corpo, tipo, renovar):
        cab = {"Authorization": "Bearer " + self._credencial(renovar), "Content-Length": str(len(corpo or b""))}
        if tipo:
            cab["Content-Type"] = tipo
        try:
            con = self._livres.pop()
        except IndexError:
            classe = http.client.HTTPSConnection if self._tls else http.client.HTTPConnection
            con = classe(self._host, self._porta, timeout=self._prazo)
        try:
            con.request(metodo, caminho, body=corpo, headers=cab)
            r = con.getresponse()
            dados = r.read()
        except BaseException:
            con.close()
            raise
        if r.will_close or len(self._livres) >= 16:
            con.close()
        else:
            self._livres.append(con)
        return r.status, r.headers, dados

    def _pedir(self, metodo, caminho, corpo=None, tipo=None):
        """Tenta de novo em falha de rede, 408, 429 e 5xx. Os outros códigos voltam para quem chamou decidir."""
        ultimo, renovar = "", False
        for espera in ESPERAS + (None,):
            try:
                status, cab, dados = self._uma_vez(metodo, caminho, corpo, tipo, renovar)
                renovar = False
                if status == 401:
                    ultimo, renovar = "401", True
                elif status in (408, 429) or status >= 500:
                    ultimo = str(status)
                else:
                    return status, cab, dados
            except (OSError, http.client.HTTPException, ValueError, KeyError, ErroArmazem) as ex:
                ultimo = type(ex).__name__ + ": " + str(ex)
            if espera is not None:
                time.sleep(espera * (0.8 + 0.4 * random.random()))
        raise ErroArmazem(f"{metodo} falhou depois de {len(ESPERAS) + 1} tentativas ({ultimo})")

    def _obj(self, nome):
        return f"/storage/v1/b/{self._b}/o/{quote(nome, safe='')}"

    def ler(self, nome):
        status, cab, dados = self._pedir("GET", self._obj(nome) + "?alt=media")
        if status == 404:
            raise NaoExiste(nome)
        if status != 200:
            raise ErroArmazem(f"leitura respondeu {status}")
        esperado = cab.get("Content-Length")
        if esperado is not None and int(esperado) != len(dados):
            raise ErroArmazem("leitura incompleta")
        ger = cab.get("x-goog-generation")
        if not ger or not ger.isdigit():
            raise ErroArmazem("leitura sem geração")
        return dados, int(ger)

    def metadados(self, nome):
        status, _, dados = self._pedir("GET", self._obj(nome))
        if status == 404:
            raise NaoExiste(nome)
        if status != 200:
            raise ErroArmazem(f"metadados responderam {status}")
        return json.loads(dados)

    def gravar(self, nome, dados, tipo, geracao=None):
        """geracao: None grava sempre; 0 só se não existir; n só se a geração atual for n."""
        caminho = f"/upload/storage/v1/b/{self._b}/o?uploadType=media&name={quote(nome, safe='')}"
        if geracao is not None:
            caminho += f"&ifGenerationMatch={int(geracao)}"
        status, _, resp = self._pedir("POST", caminho, dados, tipo)
        if status == 412:
            # Uma tentativa anterior pode ter gravado e perdido a resposta: se o que está lá é nosso, valeu.
            try:
                m = self.metadados(nome)
            except NaoExiste:
                raise Precondicao(nome) from None
            if m.get("md5Hash") == base64.b64encode(hashlib.md5(dados).digest()).decode("ascii"):
                return int(m["generation"])
            raise Precondicao(nome)
        if status != 200:
            raise ErroArmazem(f"gravação respondeu {status}")
        return int(json.loads(resp)["generation"])

    def apagar(self, nome):
        status, _, _ = self._pedir("DELETE", self._obj(nome))
        if status not in (200, 204, 404):
            raise ErroArmazem(f"exclusão respondeu {status}")

    def listar(self, prefixo, maximo=None):
        """Lista de (nome, criado em ISO). Só devolve se todas as páginas responderem 200."""
        out, pagina = [], ""
        while True:
            q = f"/storage/v1/b/{self._b}/o?prefix={quote(prefixo, safe='')}&fields=items(name,timeCreated),nextPageToken"
            if maximo:
                q += f"&maxResults={maximo}"
            if pagina:
                q += "&pageToken=" + quote(pagina, safe="")
            status, _, dados = self._pedir("GET", q)
            if status != 200:
                raise ErroArmazem(f"listagem respondeu {status}")
            obj = json.loads(dados)
            out += [(i["name"], i["timeCreated"]) for i in obj.get("items", [])]
            pagina = obj.get("nextPageToken")
            if not pagina or maximo:
                return out


# ---------------------------------------------------------------- fotos

def _arquivo_em(pasta, nome):
    """Caminho dentro da pasta, ou FileNotFoundError. O nome vem do banco e mesmo assim é conferido."""
    if not pasta or not nome or not NOME_MIDIA.fullmatch(nome):
        raise FileNotFoundError(nome)
    base = os.path.realpath(pasta)
    caminho = os.path.realpath(os.path.join(base, nome))
    if not caminho.startswith(base + os.sep):
        raise FileNotFoundError(nome)
    return caminho


class MidiaLocal:
    """Fotos em uma pasta. semente: pasta só de leitura com as fotos de demonstração (opcional)."""

    def __init__(self, pasta, semente=None):
        self.pasta, self.semente = pasta, semente
        os.makedirs(pasta, exist_ok=True)

    def gravar(self, nome, dados):
        with open(_arquivo_em(self.pasta, nome), "wb") as f:
            f.write(dados)

    def ler(self, nome):
        for pasta in (self.pasta, self.semente):
            try:
                with open(_arquivo_em(pasta, nome), "rb") as f:
                    return f.read()
            except FileNotFoundError:
                continue
        raise FileNotFoundError(nome)

    def apagar(self, nomes, marca=None):
        for nome in nomes:
            try:
                os.remove(_arquivo_em(self.pasta, nome))
            except FileNotFoundError:
                pass


class MidiaBucket:
    """Fotos no bucket, com uma memória pequena das últimas lidas. Nada vai para o disco da máquina, que no
    Cloud Run é memória. Apagar só entra na fila; quem esvazia é Armazem, depois de gravar o banco."""

    MEMORIA = 24 * 1024 * 1024

    def __init__(self, gcs, semente=None):
        self.gcs, self.semente = gcs, semente
        self._lock = threading.Lock()
        self._cache, self._bytes = collections.OrderedDict(), 0
        self.fila = []      # (marca do banco, nome)

    def _lembrar(self, nome, dados):
        with self._lock:
            self._bytes += len(dados) - len(self._cache.pop(nome, b""))
            self._cache[nome] = dados
            while self._bytes > self.MEMORIA:
                self._bytes -= len(self._cache.popitem(last=False)[1])

    def _esquecer(self, nome):
        with self._lock:
            self._bytes -= len(self._cache.pop(nome, b""))

    def gravar(self, nome, dados):
        if not NOME_MIDIA.fullmatch(nome):
            raise ErroArmazem("nome de foto inválido")
        self.gcs.gravar(PASTA_MIDIA + nome, dados, "image/jpeg")
        self._lembrar(nome, dados)

    def ler(self, nome):
        if not nome or not NOME_MIDIA.fullmatch(nome):
            raise FileNotFoundError(nome)
        try:
            with open(_arquivo_em(self.semente, nome), "rb") as f:
                return f.read()
        except FileNotFoundError:
            pass
        with self._lock:
            if nome in self._cache:
                self._cache.move_to_end(nome)
                return self._cache[nome]
        try:
            dados, _ = self.gcs.ler(PASTA_MIDIA + nome)
        except NaoExiste:
            raise FileNotFoundError(nome) from None
        self._lembrar(nome, dados)
        return dados

    def apagar(self, nomes, marca=None):
        for nome in nomes:
            if nome and NOME_MIDIA.fullmatch(nome):
                self._esquecer(nome)
                with self._lock:
                    self.fila.append((marca, nome))


# ---------------------------------------------------------------- banco

class Armazem:
    """Mantém a cópia do banco no bucket igual ao que já foi respondido aos clientes."""

    def __init__(self, gcs, midia):
        self.gcs, self.midia = gcs, midia
        self.banco = None
        self.ao_recarregar = lambda: None
        self.geracao = None
        self.pendente = False              # uma gravação falhou; tentar de novo no próximo pedido
        self._envio = threading.Lock()
        self._gravou_em = self._falhou_em = float("-inf")
        self.tempos = collections.deque(maxlen=2000)   # segundos por gravação, para medir

    def restaurar(self, destino, banco_inicial):
        """Escreve o banco em destino. Só começa do banco inicial se o bucket respondeu que não há nada nosso lá."""
        try:
            dados, self.geracao = self.gcs.ler(OBJETO_BANCO)
        except NaoExiste:
            # 404 também pode ser bucket errado; a listagem precisa responder 200 e vazia.
            if self.gcs.listar("estado/", 1) or self.gcs.listar(PASTA_MIDIA, 1):
                raise ErroArmazem("há arquivos no bucket, mas não o banco: conferir antes de subir") from None
            if not banco_inicial or not os.path.isfile(banco_inicial):
                raise ErroArmazem("bucket vazio e sem banco inicial (BR_SEED_DIR)") from None
            with open(banco_inicial, "rb") as f:
                dados = f.read()
            self.geracao = self.gcs.gravar(OBJETO_BANCO, dados, "application/octet-stream", 0)
        with open(destino, "wb") as f:
            f.write(dados)

    def _recarregar(self):
        dados, ger = self.gcs.ler(OBJETO_BANCO)
        self.banco.substituir(dados)
        self.geracao = ger
        self.pendente = False
        self.ao_recarregar()

    def garantir(self, marca):
        """Volta só quando as mudanças até a marca estão no bucket. Conflito: refazer o pedido.
        ErroArmazem: não deu para confirmar a gravação."""
        epoca, versao = marca
        with self._envio:     # um envio por vez; quem esperou costuma já encontrar sua mudança gravada
            if self.banco.epoca != epoca:
                raise Conflito()
            if self.banco.versao_salva < versao:
                if self.pendente and time.monotonic() - self._falhou_em < PAUSA_FALHA:
                    raise ErroArmazem("o bucket falhou há pouco")
                falta = self._gravou_em + INTERVALO_BANCO - time.monotonic()
                if falta > 0:
                    time.sleep(falta)      # quem chega enquanto isso entra na mesma gravação
                t0 = time.perf_counter()
                self._gravou_em = time.monotonic()
                dados, copiada = self.banco.copia()
                try:
                    self.geracao = self.gcs.gravar(OBJETO_BANCO, dados, "application/octet-stream", self.geracao)
                except Precondicao:
                    self.pendente = True
                    try:
                        self._recarregar()
                    except ErroArmazem:
                        self._falhou_em = time.monotonic()
                        raise
                    raise Conflito() from None
                except ErroArmazem:
                    self.pendente, self._falhou_em = True, time.monotonic()
                    raise
                self.banco.versao_salva = copiada
                self.pendente = False
                self.tempos.append(time.perf_counter() - t0)
        self._esvaziar_fila()

    def tentar_pendente(self):
        """Para pedidos que só leem: resolve o que ficou para trás, sem fazer ninguém esperar na fila."""
        if self._envio.locked() or (self.pendente and time.monotonic() - self._falhou_em < PAUSA_FALHA):
            return
        self.garantir((self.banco.epoca, self.banco.versao if self.pendente else self.banco.versao_salva))

    def _esvaziar_fila(self):
        """Apaga do bucket as fotos cuja saída do banco já está gravada. Falha volta para a fila."""
        with self.midia._lock:
            agora_fila, resto = [], []
            for item in self.midia.fila:
                marca = item[0]
                if marca is not None and marca[0] != self.banco.epoca:
                    continue       # a mudança foi descartada na recarga; o pedido refeito põe a foto de novo na fila
                (agora_fila if marca is None or marca[1] <= self.banco.versao_salva else resto).append(item)
            self.midia.fila = resto
        if not agora_fila:
            return

        def um(item):
            try:
                self.gcs.apagar(PASTA_MIDIA + item[1])
                self.midia._esquecer(item[1])
            except ErroArmazem as ex:
                print(f"AVISO: foto ainda no bucket, nova tentativa depois ({ex})", file=sys.stderr)
                with self.midia._lock:
                    self.midia.fila.append(item)
        if len(agora_fila) == 1:
            return um(agora_fila[0])
        with concurrent.futures.ThreadPoolExecutor(min(8, len(agora_fila))) as ex:
            list(ex.map(um, agora_fila))

    def apagar_orfas(self):
        """Apaga fotos do bucket que o banco não cita (sobras de uma queda no meio de um pedido)."""
        if int(self.gcs.metadados(OBJETO_BANCO)["generation"]) != self.geracao:
            return 0      # outra máquina gravou: este banco está atrasado e não sabe quais fotos valem
        if self.pendente or self.banco.versao_salva != self.banco.versao:
            return 0      # há mudança no banco em memória ainda não gravada no bucket: não apagar nada agora
        limite = datetime.now(timezone.utc) - FOLGA_ORFA
        achadas = self.gcs.listar(PASTA_MIDIA)
        citadas = self.banco.fotos_citadas()     # lido depois da lista: foto nova no banco nunca parece sobra
        n = 0
        for nome, criado in achadas:
            quando = datetime.fromisoformat(criado.replace("Z", "+00:00"))
            if nome[len(PASTA_MIDIA):] not in citadas and quando < limite:
                try:
                    self.gcs.apagar(nome)
                except ErroArmazem as ex:
                    print(f"AVISO: foto órfã ainda no bucket, nova tentativa depois ({ex})", file=sys.stderr)
                    continue
                n += 1
        return n
