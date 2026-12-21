# Balik Rumah no Cloud Run. Contexto: a pasta criada por hospedagem/montar_contexto.py, nunca o projeto inteiro.
FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MALLOC_ARENA_MAX=2 OMP_NUM_THREADS=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --require-hashes --only-binary=:all: -r requirements.txt

COPY SHA256SUMS .
COPY modelos/ modelos/
COPY equipe/ equipe/
COPY produto/ produto/
# Modelos e pipeline congelado exatamente iguais aos do teste.
RUN sha256sum --check --strict SHA256SUMS

# Banco e fotos de demonstracao, feitos aqui a partir dos desenhos. Nenhum banco vem do computador de ninguem.
RUN BR_DB=/app/semente/app.db BR_MEDIA=/app/semente/media python produto/demo/semear.py \
    && python -m compileall -q produto equipe \
    && useradd --system --no-create-home --shell /usr/sbin/nologin balik \
    && chmod -R a+rX,go-w /app

ENV BR_HOST=0.0.0.0 BR_MODELS_DIR=/app/modelos BR_SEED_DIR=/app/semente \
    BR_DB=/tmp/balik/app.db BR_MEDIA=/tmp/balik/media
USER balik
CMD ["python", "produto/servidor/app.py"]
