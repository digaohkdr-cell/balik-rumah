"""Vetores da foto para o produto. Usa o processar.py congelado, sem copiar código.

- `P.versoes`, `P.dhash`, `P.prep` e `P.S` vêm de equipe/pipeline/processar.py (só leitura).
- Antes do recorte, aplica a rotação do EXIF (N10). Sem marca de rotação, é o mesmo cálculo do teste.
- Só calcula `orig` e `animal` (dois passos do DINOv2). `fundo` e `hist` não são usados pelo produto.
"""
import re
import hashlib
import io
import importlib.util
import os
import threading
from typing import NamedTuple

import numpy as np
from PIL import Image, ImageOps

MODEL_ID = "dinov2s-u2netp-v1"
PROCESSAR_SHA256 = "459a687c846fb60474f5f83dedeeae854993192e6bb756ddbf21942cd6e0a08f"  # CONGELAMENTO.md
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000        # JPEG, que o Pillow abre já reduzido
MAX_PIXELS_OUTROS = 20_000_000  # os outros formatos abrem inteiros na memória
MAX_VARREDURAS = 40             # um JPEG comum tem até uns 12; cada varredura extra custa poucos bytes e muita CPU
# Foto maior que isto é reduzida antes do recorte. O recorte congelado gasta dezenas de bytes por pixel, e o
# modelo só enxerga 320 e 224 pixels.
MAX_LADO = 2048
FORMATOS = ("JPEG", "PNG", "WEBP", "GIF", "BMP")
Image.init()   # carrega os formatos na partida, não na primeira foto

_AQUI = os.path.dirname(os.path.abspath(__file__))
_RAIZ = os.path.normpath(os.path.join(_AQUI, "..", ".."))
DEFAULT_MODELS_DIR = os.path.join(_RAIZ, "teste_modelo", "dados", "modelos")
DEFAULT_PIPELINE_DIR = os.path.join(_RAIZ, "equipe", "pipeline")

_lock = threading.Lock()  # uma inferência por vez
_estado = {}


_MARCA_JPEG = re.compile(rb"\xff[^\x00\x01\xd0-\xd8\xff]")


def _varreduras(d):
    """Varreduras da imagem principal. Para no fim dela: o vídeo que alguns celulares grudam depois não conta."""
    n, i = 0, 2
    while n <= MAX_VARREDURAS:
        m = _MARCA_JPEG.search(d, i)
        if m is None or m.group()[1] == 0xD9:
            break
        n += m.group()[1] == 0xDA
        i = m.end() + max(2, int.from_bytes(d[m.end():m.end() + 2], "big"))
    return n


class ImageRejected(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code  # "BAD_FILE" | "TOO_LARGE"


class Embedding(NamedTuple):
    animal: np.ndarray  # (384,) float32, norma 1
    orig: np.ndarray    # (384,) float32, norma 1
    dh: np.ndarray      # (64,) bool
    area: float         # fração 0..1


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def load(models_dir=None, pipeline_dir=None):
    """Carrega o processar.py congelado e as duas sessões ONNX. Chamar uma vez na partida."""
    models_dir = models_dir or os.environ.get("BR_MODELS_DIR") or DEFAULT_MODELS_DIR
    pipeline_dir = pipeline_dir or os.environ.get("BR_PIPELINE_DIR") or DEFAULT_PIPELINE_DIR
    caminho = os.path.join(pipeline_dir, "processar.py")
    sha = _sha256(caminho)
    spec = importlib.util.spec_from_file_location("processar_congelado", caminho)
    P = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(P)
    P.seg = P.S(os.path.join(models_dir, "u2netp.onnx"))
    P.dino = P.S(os.path.join(models_dir, "dinov2_small.onnx"))
    _estado.update(P=P, processar_sha256=sha, frozen_ok=(sha == PROCESSAR_SHA256))
    return {"model_id": MODEL_ID, "processar_sha256": sha, "frozen_ok": sha == PROCESSAR_SHA256}


def _abrir(data):
    if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
        raise ImageRejected("BAD_FILE", "arquivo vazio")
    if len(data) > MAX_BYTES:
        raise ImageRejected("TOO_LARGE", "arquivo acima de 10 MB")
    try:
        im = Image.open(io.BytesIO(data), formats=FORMATOS)
        w, h = im.size
    except Exception as ex:
        raise ImageRejected("BAD_FILE", f"não é imagem legível: {type(ex).__name__}") from None
    jpeg = im.format in ("JPEG", "MPO")
    if w * h > (MAX_PIXELS if jpeg else MAX_PIXELS_OUTROS):    # antes de decodificar: arquivo pequeno pode pedir gigabytes
        raise ImageRejected("TOO_LARGE", "pixels demais")
    if jpeg and _varreduras(bytes(data)) > MAX_VARREDURAS:
        raise ImageRejected("BAD_FILE", "varreduras demais")
    try:
        im.draft(None, (MAX_LADO, MAX_LADO))   # JPEG bem maior que MAX_LADO já é aberto reduzido
        im.load()  # decodifica; falha aqui vira BAD_FILE
    except Exception as ex:
        raise ImageRejected("BAD_FILE", f"não é imagem legível: {type(ex).__name__}") from None
    return im


def _preparar(data):
    """Foto em pé, em RGB, com lado máximo MAX_LADO."""
    im = ImageOps.exif_transpose(_abrir(data)).convert("RGB")
    if max(im.size) > MAX_LADO:
        im.thumbnail((MAX_LADO, MAX_LADO), Image.LANCZOS)
    im.info = {}      # comentários e outros textos do arquivo original não vão para a foto pública
    return im


def embed_bytes(data):
    """Foto em bytes -> Embedding. Levanta ImageRejected se não for imagem aceita."""
    if "P" not in _estado:
        raise RuntimeError("embed.load() não foi chamado")
    return _vetores(_preparar(data))


def _vetores(im):
    P = _estado["P"]
    with _lock:
        v0, v1, _v2, m, _a = P.versoes(im)
        orig = P.dino.run(None, {"pixel_values": P.prep(v0, 224)})[0][0, 0]
        animal = P.dino.run(None, {"pixel_values": P.prep(v1, 224)})[0][0, 0]
    orig = (orig / np.linalg.norm(orig)).astype(np.float32)
    animal = (animal / np.linalg.norm(animal)).astype(np.float32)
    dh = np.asarray(P.dhash(im), dtype=bool).reshape(64)
    return Embedding(animal=animal, orig=orig, dh=dh, area=float(m.mean()))


def clean_images(data):
    """(JPEG com lado máximo 1024, miniatura com lado máximo 512), sem EXIF nem XMP."""
    return _limpas(_preparar(data))


def process(data):
    """(JPEG grande, miniatura, Embedding), abrindo o arquivo uma vez só."""
    im = _preparar(data)
    return _limpas(im) + (_vetores(im),)


def _limpas(im):
    grande = im.copy()
    grande.thumbnail((1024, 1024), Image.LANCZOS)
    mini = im.copy()
    mini.thumbnail((512, 512), Image.LANCZOS)
    saida = []
    for x in (grande, mini):
        buf = io.BytesIO()
        x.save(buf, "JPEG", quality=88)  # sem exif=, sem xmp, sem icc
        saida.append(buf.getvalue())
    return saida[0], saida[1]


class FakeEmbedder:
    """Vetor determinístico a partir do SHA-256 dos bytes. Para testes e BR_EMBEDDER=fake."""

    model_id = MODEL_ID

    def embed_bytes(self, data):
        h = hashlib.sha256(bytes(data)).digest()
        rng = np.random.default_rng(int.from_bytes(h[:8], "big"))
        a = rng.standard_normal(384)
        o = rng.standard_normal(384)
        animal = (a / np.linalg.norm(a)).astype(np.float32)
        orig = (o / np.linalg.norm(o)).astype(np.float32)
        dh = np.unpackbits(np.frombuffer(h, dtype=np.uint8))[:64].astype(bool)
        return Embedding(animal=animal, orig=orig, dh=dh, area=0.5)
