"""Configuração e limites do servidor (PLANO_CONSTRUCAO.md, 2.1 e 2.8).

Todo limite numérico abaixo é suposição, a calibrar, exceto quando dito o contrário.
Os caminhos são resolvidos a partir da pasta deste arquivo; nada vem do cliente.
"""
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlsplit

SERVIDOR_DIR = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.normpath(os.path.join(SERVIDOR_DIR, "..", ".."))
PRODUTO_DIR = os.path.join(RAIZ, "produto")
WEB_DIR = os.path.join(PRODUTO_DIR, "web")
MODELO_DIR = os.path.join(PRODUTO_DIR, "modelo")
DEMO_DIR = os.path.join(PRODUTO_DIR, "demo")
SINTETICO_DIR = os.path.join(DEMO_DIR, "sintetico")
DADOS_DIR = os.path.join(PRODUTO_DIR, "dados")
MODELS_PADRAO = os.path.join(RAIZ, "teste_modelo", "dados", "modelos")
PIPELINE_PADRAO = os.path.join(RAIZ, "equipe", "pipeline")

MODEL_ID = "dinov2s-u2netp-v1"
PROCESSAR_SHA256 = "459a687c846fb60474f5f83dedeeae854993192e6bb756ddbf21942cd6e0a08f"

# (código, nome). Nomes iguais aos de BR.ui.COLOURS.
CORES = [(1, "Black"), (2, "Brown"), (3, "Golden"), (4, "Yellow"), (5, "Cream"), (6, "Gray"), (7, "White")]
ESPECIES = ("dog", "cat")

ABRIGOS = [
    {"shelter_id": "demo_shelter_a", "name": "Demo Shelter A", "kind": "shelter", "is_demo": True},
    {"shelter_id": "demo_shelter_b", "name": "Demo Shelter B", "kind": "shelter", "is_demo": True},
    {"shelter_id": "demo_rescuer_c", "name": "Demo Rescuer C", "kind": "rescuer", "is_demo": True},
]
PATROCINADOR_DEMO = "Demo Sponsor"
# Patrocínio avulso (POST /api/sponsor): valores fixos em sen. Patrocínio não paga taxa (CUSTOS.md, parametros.json).
PATROCINIO_VALORES_SEN = (2000, 8000, 20000)

LIMITES = {
    "foto_bytes": 10 * 1024 * 1024,
    "corpo_bytes": 16 * 1024 * 1024,
    "foto_pixels": 40_000_000,
    "recorte_min": 0.03,
    "recorte_close_up": 0.90,
    "fotos_por_pet": 5,
    "pets_por_conta": 5,
    "buscas_hora_ip": 10,
    "envios_hora_ip": 30,
    "sessoes_hora_ip": 60,
    "cadastros_dia_conta": 5,
    "denuncias_hora_ip": 10,
    "alerta_intervalo_horas": 24,
    "conversas_por_achado": 3,          # conversas não encerradas por achado
    "mensagens_dia": 20,
    "mensagem_chars": 500,
    "digitos_bloqueio": 7,
    "sinal_erros": 5,
    "sinal_bloqueio_horas": 24,
    "pbkdf2_voltas": 200_000,
    "sinal_min": 4,
    "sinal_max": 100,
    "recusas_dia": 3,
    "link_dias": 30,
    "sessao_dias": 90,
    "retencao_foto_achado_dias": 90,
    "retencao_match_dias": 30,
    "retencao_rate_dias": 7,
    "retencao_upload_horas": 1,
    "retencao_mensagens_dias": 90,
    "retencao_evento_dias": 30,
    "teto_pets_dia": 2000,
    "teto_envios_dia": 500,
    "assinatura_sen": 1000,
    "taxa_sen": 135,
    "nome_chars": 40,
    "area_chars": 40,
    "mural_chars": 40,
    "dedicatoria_chars": 140,
    "motivo_chars": 500,
    "lista_lost_max": 50,
    "patrocinio_dia_ip": 3,
    "patrocinio_nome_chars": 40,
    "meus_pagamentos_max": 24,
}

# Tetos por hora somando todos os visitantes. Protegem o custo quando o limite por IP é driblado (o endereço
# run.app aceita X-Forwarded-For inventado). Suposição, a calibrar.
TETOS_HORA = {"sessao": 300, "envio": 150, "busca": 300, "denuncia": 60}
TETO_DIA_PATROCINIO = 300
# Mudanças (POST e DELETE) por hora, contadas na memória, só atrás de proxy: cada uma regrava o banco no bucket.
ESCRITAS_HORA = 200               # por IP e por navegador
ESCRITAS_HORA_TODOS = 3000
CORPO_COMUM_BYTES = 64 * 1024     # todo pedido que não é foto
PRAZO_CORPO_S = 30                # para receber o corpo inteiro de um pedido
VAGAS_FOTO = 3                    # fotos em andamento ao mesmo tempo; as outras esperam
ESPERA_VAGA_S = 20


@dataclass
class Config:
    host: str
    porta: int
    db_path: str
    media_dir: str
    models_dir: str
    pipeline_dir: str
    embedder: str                    # "onnx" ou "fake"
    aceitar_vetor_cliente: bool
    hospedagem_sen: int
    agora_fixa: Optional[str]
    timeout_modelo_s: float
    amostras_dir: str
    origem_publica: str = ""         # BR_PUBLIC_ORIGIN normalizada, ex.: https://exemplo.org; vazia se não houver
    confiar_proxy: bool = False      # BR_TRUST_PROXY=1: IP do cliente vem do X-Forwarded-For
    posicao_ip: int = 1              # BR_XFF_POSITION: posição contada do fim da lista (1 = último endereço)
    chave_diag: str = ""             # BR_DIAG_KEY: liga /api/diag/xff, só para medir a posição certa
    bucket: str = ""                 # BR_BUCKET: cópia durável do banco e das fotos; vazio = só neste computador
    gcs_endereco: str = ""           # BR_GCS_ENDPOINT: só para teste, com o bucket simulado
    semente_dir: str = ""            # BR_SEED_DIR: pasta com o banco e as fotos de demonstração (app.db e media/)

    @property
    def cookie_seguro(self) -> bool:
        return self.origem_publica.startswith("https://")


def origem_publica_valida(valor: str) -> str:
    """Só a origem (esquema e endereço), sem caminho, consulta ou usuário. Vazia quando não há valor."""
    v = (valor or "").strip()
    if not v:
        return ""
    p = urlsplit(v)
    if (p.scheme not in ("http", "https") or not p.netloc or p.path not in ("", "/") or p.query
            or p.fragment or p.username or p.password):
        raise ValueError("BR_PUBLIC_ORIGIN deve ser só a origem, por exemplo https://exemplo.org")
    netloc = p.netloc.lower()
    if (p.scheme == "https" and netloc.endswith(":443")) or (p.scheme == "http" and netloc.endswith(":80")):
        netloc = netloc.rsplit(":", 1)[0]
    return f"{p.scheme}://{netloc}"


def carregar_config(env=None, **sobrescrever) -> Config:
    e = os.environ if env is None else env
    cfg = Config(
        host=e.get("BR_HOST", "").strip() or "127.0.0.1",          # 0.0.0.0 só por esta variável explícita
        porta=int(e.get("PORT") or e.get("BR_PORT") or "8787"),
        db_path=e.get("BR_DB", os.path.join(DADOS_DIR, "app.db")),
        media_dir=e.get("BR_MEDIA", os.path.join(DADOS_DIR, "media")),
        models_dir=e.get("BR_MODELS_DIR", MODELS_PADRAO),
        pipeline_dir=e.get("BR_PIPELINE_DIR", PIPELINE_PADRAO),
        embedder=e.get("BR_EMBEDDER", "onnx"),
        aceitar_vetor_cliente=e.get("BR_ACCEPT_CLIENT_VECTORS", "0") == "1",
        hospedagem_sen=int(e.get("BR_HOSTING_SEN") or "2000"),
        agora_fixa=e.get("BR_NOW") or None,
        timeout_modelo_s=50.0,
        amostras_dir=os.path.join(SINTETICO_DIR, "fotos"),
        origem_publica=origem_publica_valida(e.get("BR_PUBLIC_ORIGIN", "")),
        confiar_proxy=e.get("BR_TRUST_PROXY", "0") == "1",
        posicao_ip=int(e.get("BR_XFF_POSITION") or "1"),
        chave_diag=e.get("BR_DIAG_KEY", ""),
        bucket=e.get("BR_BUCKET", "").strip(),
        gcs_endereco=e.get("BR_GCS_ENDPOINT", ""),
        semente_dir=e.get("BR_SEED_DIR", ""),
    )
    for k, v in sobrescrever.items():
        if not hasattr(cfg, k):
            raise KeyError(k)
        setattr(cfg, k, v)
    if cfg.embedder not in ("onnx", "fake"):
        raise ValueError("BR_EMBEDDER deve ser onnx ou fake")
    if not 1 <= cfg.posicao_ip <= 10:
        raise ValueError("BR_XFF_POSITION deve ir de 1 a 10")
    if cfg.chave_diag and len(cfg.chave_diag) < 24:
        raise ValueError("BR_DIAG_KEY precisa de 24 caracteres ou mais")
    return cfg


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class Relogio:
    """Relógio do servidor. Com BR_NOW (ou fixar()), o tempo fica parado: testes controlam prazos."""

    def __init__(self, fixa: Optional[str] = None):
        self._fixa = parse_iso(fixa) if fixa else None

    def agora(self) -> datetime:
        return self._fixa or datetime.now(timezone.utc)

    def fixar(self, dt: datetime) -> None:
        self._fixa = dt
