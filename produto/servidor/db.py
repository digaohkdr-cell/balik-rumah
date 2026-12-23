"""Acesso ao SQLite. Uma conexão compartilhada, protegida por um RLock; cada escrita roda em BEGIN IMMEDIATE.

Consultas sempre parametrizadas. Nenhum SQL recebe texto do cliente.
"""
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager

SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def conferir(con):
    """Levanta erro se não for um banco íntegro deste produto."""
    if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("cópia do banco corrompida")
    if con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('owner','pet','session')"
                   ).fetchone()[0] != 3:
        raise sqlite3.DatabaseError("a cópia não é um banco deste produto")


class Banco:
    def __init__(self, caminho: str):
        pasta = os.path.dirname(os.path.abspath(caminho))
        os.makedirs(pasta, exist_ok=True)
        self._lock = threading.RLock()
        self.con = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None, timeout=10)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute("PRAGMA busy_timeout=10000")
        self.con.execute("PRAGMA secure_delete=ON")   # o que foi apagado não fica legível no arquivo nem na cópia
        self._esquema()
        # Para a cópia no bucket (armazem.py): versao sobe a cada transação que mudou dados; epoca sobe quando o
        # banco inteiro é trocado pelo do bucket.
        self.versao = self.versao_salva = self.epoca = 0
        self._pedido = threading.local()

    def _esquema(self):
        with open(SCHEMA, encoding="utf-8") as f:
            self.con.executescript(f.read())

    @contextmanager
    def tx(self):
        """Transação exclusiva. Exceção faz ROLLBACK; saída normal faz COMMIT."""
        with self._lock:
            cur = self.con.cursor()
            antes = self.con.total_changes
            cur.execute("BEGIN IMMEDIATE")
            try:
                yield cur
            except BaseException:
                if self.con.in_transaction:     # sem isso, 'cannot rollback' trocaria a exceção original
                    cur.execute("ROLLBACK")
                raise
            else:
                try:
                    cur.execute("COMMIT")
                except BaseException:
                    if self.con.in_transaction:
                        cur.execute("ROLLBACK")
                    raise
                if self.con.total_changes != antes:
                    self.versao += 1
                    self._pedido.marca = (self.epoca, self.versao)
            finally:
                cur.close()

    def iniciar_pedido(self):
        self._pedido.marca = None

    def marca(self):
        """(epoca, versao) da última mudança feita por esta linha de execução neste pedido, ou None."""
        return getattr(self._pedido, "marca", None)

    def copia(self):
        """Cópia consistente do banco, pela API de backup do sqlite3 (o arquivo aberto está em WAL).
        Devolve (bytes, versao copiada)."""
        with tempfile.TemporaryDirectory(prefix="br_copia_") as pasta:
            caminho = os.path.join(pasta, "c.db")
            dest = sqlite3.connect(caminho, isolation_level=None)
            try:
                with self._lock:
                    self.con.backup(dest)
                    versao = self.versao
                dest.execute("PRAGMA journal_mode=DELETE")
            finally:
                dest.close()
            with open(caminho, "rb") as f:
                return f.read(), versao

    def substituir(self, dados: bytes):
        """Troca todo o conteúdo pelo de outra cópia. Quem mudou algo antes disso precisa refazer."""
        with tempfile.TemporaryDirectory(prefix="br_copia_") as pasta:
            caminho = os.path.join(pasta, "c.db")
            with open(caminho, "wb") as f:
                f.write(dados)
            orig = sqlite3.connect(caminho, isolation_level=None)
            try:
                conferir(orig)
                with self._lock:
                    orig.backup(self.con)
                    self._esquema()
                    self.versao_salva = self.versao
                    self.epoca += 1
            finally:
                orig.close()

    def fotos_citadas(self):
        out = set()
        for tabela in ("pet_photo", "upload", "sighting"):
            for linha in self.ler(f"SELECT file_path, thumb_path FROM {tabela}"):
                out.update(x for x in linha if x)
        return out

    def ler(self, sql: str, params=()):
        with self._lock:
            cur = self.con.execute(sql, params)
            try:
                return cur.fetchall()
            finally:
                cur.close()

    def um(self, sql: str, params=()):
        linhas = self.ler(sql, params)
        return linhas[0] if linhas else None

    def fechar(self):
        with self._lock:
            self.con.close()
