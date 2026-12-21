# Grava com um banco de demonstracao limpo. Uso: bash rodar.sh PASTA_TEMPORARIA
S="$1"; export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 BR_DB="$1/bd/app.db" BR_MEDIA="$1/bd/media"; rm -rf "$S/bd" "$S/perfil"; mkdir "$S/bd"
cd "$(dirname "$0")/../../produto"; python demo/semear.py; python servidor/app.py --port 8790 > "$S/srv.txt" 2>&1 & SP=$!; sleep 9
cd "$(dirname "$0")" 2>/dev/null; timeout 200 node "$V/gravar.mjs" "$S" http://127.0.0.1:8790 $2; kill $SP
