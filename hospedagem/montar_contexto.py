"""Cria a pasta exata que vai para o Cloud Run: hospedagem/contexto.

Uso: python hospedagem/montar_contexto.py [--destino PASTA]

Copia só o que está na lista abaixo, confere a impressão digital dos modelos e do pipeline congelado e confere
que nada além da lista ficou na pasta. O .dockerignore e o .gcloudignore repetem a mesma lista.
"""
import argparse
import hashlib
import shutil
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
MODELOS = RAIZ / "teste_modelo" / "dados" / "modelos"
SHA = {
    "modelos/dinov2_small.onnx": "83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea",
    "modelos/u2netp.onnx": "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8",
    "equipe/pipeline/processar.py": "459a687c846fb60474f5f83dedeeae854993192e6bb756ddbf21942cd6e0a08f",
}
SERVIDOR = ("app", "armazem", "config", "db", "manutencao", "pagamentos", "regras")


def lista():
    """{caminho no contexto: arquivo de origem}"""
    out = {n: AQUI / n for n in ("Dockerfile", "requirements.txt", ".dockerignore", ".gcloudignore")}
    for n in ("dinov2_small.onnx", "u2netp.onnx"):
        out["modelos/" + n] = MODELOS / n
    do_projeto = ["equipe/pipeline/processar.py", "produto/servidor/schema.sql", "produto/modelo/embed.py",
                  "produto/modelo/rank.py", "produto/demo/semear.py", "produto/demo/sintetico/PETS.csv",
                  "produto/demo/sintetico/vetores.npz", "produto/web/textos.json"]
    do_projeto += [f"produto/servidor/{m}.py" for m in SERVIDOR]
    for padrao in ("produto/web/*.html", "produto/web/css/*.css", "produto/web/js/*.js", "produto/web/js/pages/*.js",
                   "produto/demo/sintetico/fotos/synthetic_*.jpg"):
        do_projeto += [p.relative_to(RAIZ).as_posix() for p in RAIZ.glob(padrao)]
    out.update({n: RAIZ / n for n in do_projeto})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--destino", default=str(AQUI / "contexto"))
    destino = Path(ap.parse_args().destino).resolve()
    if destino.exists():
        if not (destino / "SHA256SUMS").is_file():
            sys.exit(f"{destino} existe e não foi criada por este programa; nada foi apagado")
        shutil.rmtree(destino)
    itens = lista()
    for nome, origem in itens.items():
        alvo = destino / nome
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origem, alvo)
    for nome, esperado in SHA.items():
        if hashlib.sha256((destino / nome).read_bytes()).hexdigest() != esperado:
            shutil.rmtree(destino)
            sys.exit(f"impressão digital errada: {nome}")
    (destino / "SHA256SUMS").write_text("".join(f"{h}  {n}\n" for n, h in SHA.items()), encoding="ascii", newline="\n")
    achados = {p.relative_to(destino).as_posix() for p in destino.rglob("*") if p.is_file()}
    if achados != set(itens) | {"SHA256SUMS"}:
        sys.exit(f"arquivo inesperado no contexto: {sorted(achados ^ (set(itens) | {'SHA256SUMS'}))}")
    print(f"CONTEXTO OK: {len(achados)} arquivos, {sum(p.stat().st_size for p in destino.rglob('*') if p.is_file()) / 1e6:.1f} MB")
    print(destino)


if __name__ == "__main__":
    main()
