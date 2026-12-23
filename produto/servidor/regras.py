"""Validação de entrada, normalização do sinal secreto e hashes (PLANO_CONSTRUCAO.md, 2.1; REGRAS.md).

Ninguém lê texto do cliente sem passar por estas funções. Tokens e sinal só são guardados como hash.
"""
import hashlib
import hmac
import re
import unicodedata

from config import CORES, ESPECIES, LIMITES

COR_CODIGOS = {c for c, _ in CORES}


class ErroApi(Exception):
    """Erro que vira resposta {"error": {"code", "detail"}}. A mensagem interna nunca vai ao cliente."""

    def __init__(self, status, code, detail=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.detail = detail or {}


def invalido(campo, motivo="invalid"):
    return ErroApi(422, "INVALID", {"field": campo, "reason": motivo})


_BIDI = frozenset(range(0x202A, 0x202F)) | frozenset(range(0x2066, 0x206A))


def tem_controle_ou_bidi(texto: str, quebra_ok: bool = False) -> bool:
    """Caractere de controle (categoria Cc; a quebra de linha passa se quebra_ok) ou de controle bidirecional."""
    for ch in texto:
        if ch == "\n" and quebra_ok:
            continue
        if unicodedata.category(ch) == "Cc" or ord(ch) in _BIDI:
            return True
    return False


def normalizar_sinal(texto) -> str:
    """NFKD, sem acentos, minúsculas, espaços repetidos reduzidos a um, sem espaço nas pontas."""
    if not isinstance(texto, str):
        return ""
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.lower().split())


def validar_sinal(texto) -> str:
    if not isinstance(texto, str) or len(texto) > LIMITES["sinal_max"]:
        raise invalido("secret_mark")
    n = normalizar_sinal(texto)
    if len(n) < LIMITES["sinal_min"]:
        raise invalido("secret_mark", "too_short")
    return n


def hash_sinal(normalizado: str, salt: bytes, voltas: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", normalizado.encode("utf-8"), salt, voltas)


def validar_area(valor) -> str:
    """Bairro ou cidade: 1 a 40 caracteres, sem dígitos (N12)."""
    if not isinstance(valor, str):
        raise invalido("area")
    a = " ".join(valor.split())
    if not (1 <= len(a) <= LIMITES["area_chars"]) or re.search(r"\d", a):
        raise invalido("area")
    if tem_controle_ou_bidi(a):
        raise invalido("area", "control")
    return a


def validar_nome(valor):
    if valor is None or valor == "":
        return None
    if not isinstance(valor, str):
        raise invalido("name")
    n = " ".join(valor.split())
    if len(n) > LIMITES["nome_chars"]:
        raise invalido("name")
    if tem_controle_ou_bidi(n):
        raise invalido("name", "control")
    return n or None


def validar_especie(valor) -> str:
    if valor not in ESPECIES:
        raise invalido("species")
    return valor


def validar_cor(valor, nulo_ok: bool):
    if valor is None and nulo_ok:
        return None
    if isinstance(valor, bool) or not isinstance(valor, int) or valor not in COR_CODIGOS:
        raise invalido("main_color")
    return valor


def conta_digitos(texto: str) -> int:
    return sum(1 for c in texto if unicodedata.category(c) == "Nd")


def validar_mensagem(valor) -> str:
    if not isinstance(valor, str):
        raise invalido("text")
    t = valor.strip()
    if not (1 <= len(t) <= LIMITES["mensagem_chars"]):
        raise invalido("text")
    if tem_controle_ou_bidi(t, quebra_ok=True):
        raise invalido("text", "control")
    if conta_digitos(t) >= LIMITES["digitos_bloqueio"]:
        raise ErroApi(422, "CONTACT_DETAILS", {})
    return t


def validar_nome_patrocinador(valor) -> str:
    """Nome digitado para o patrocínio avulso. Mesmas regras de texto do projeto: 1 a 40 caracteres,
    menos de 7 dígitos (senão CONTACT_DETAILS, como na mensagem) e nenhum caractere de controle,
    formato, surrogate, privado ou não atribuído (categoria Unicode que começa com C)."""
    if not isinstance(valor, str):
        raise invalido("sponsor_name")
    t = " ".join(valor.split())
    if not (1 <= len(t) <= LIMITES["patrocinio_nome_chars"]):
        raise invalido("sponsor_name")
    if any(unicodedata.category(ch).startswith("C") for ch in t):
        raise invalido("sponsor_name", "control")
    if conta_digitos(t) >= LIMITES["digitos_bloqueio"]:
        raise ErroApi(422, "CONTACT_DETAILS", {})
    return t


# 'https?:' e 'www.' sem diferenciar caixa. Domínio: depois do ponto, 2+ letras todas minúsculas ou todas
# maiúsculas e sem outra letra em seguida; assim 'Rex.Te amamos' passa e 'site.com', 'SITE.COM', 'wa.me/1' não.
_LINK = re.compile(r"(?i:https?:|www\.)|[\w-]\.(?:[a-z]{2,}|[A-Z]{2,})(?![^\W\d_])(?:/|\b)")


def validar_texto_publico(valor, campo, maximo):
    """Texto que aparece no painel público: sem telefone (7 dígitos ou mais), link ou caractere de controle."""
    t = validar_texto_curto(valor, campo, maximo)
    if t is None:
        return None
    if conta_digitos(t) >= LIMITES["digitos_bloqueio"] or _LINK.search(t):
        raise ErroApi(422, "CONTACT_DETAILS", {})
    if any(unicodedata.category(ch).startswith("C") for ch in t):
        raise invalido(campo, "control")
    return t


def validar_texto_curto(valor, campo, maximo):
    if valor is None or valor == "":
        return None
    if not isinstance(valor, str):
        raise invalido(campo)
    t = " ".join(valor.split())
    if len(t) > maximo:
        raise invalido(campo)
    return t or None


def gerar_token(n: int = 32) -> str:
    import secrets
    return secrets.token_urlsafe(n)


def novo_id(prefixo: str) -> str:
    import secrets
    return f"{prefixo}_{secrets.token_urlsafe(16)}"


def hash_token(valor: str) -> str:
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


def iguais(a: str, b: str) -> bool:
    """Comparação em tempo constante."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
