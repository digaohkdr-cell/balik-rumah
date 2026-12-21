"""Para cada foto: recorta o animal, cria 3 versoes (original, so animal, so fundo) e extrai vetores DINOv2-small.

Uso:
  python processar.py PASTA_FOTOS LISTA.csv SAIDA.npz --modelos PASTA --cache PASTA [--segundos N]

LISTA.csv tem as colunas PetID, arquivo. Uma foto por vez, uma linha de processamento.
As funcoes prep, quad, mascara, dhash, hist, versoes e um foram copiadas de
teste_modelo/3_processar.py sem mudar a conta. Os caminhos fixos viraram parametros.
"""
import os
os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('MKL_NUM_THREADS', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')

import argparse
import json
import sys
import time
import numpy as np
import pandas as pd
import onnxruntime as ort
from PIL import Image

o = ort.SessionOptions()
o.intra_op_num_threads = 1
o.inter_op_num_threads = 1
o.add_session_config_entry('session.intra_op.allow_spinning', '0')


def S(p):
    return ort.InferenceSession(p, o, providers=['CPUExecutionProvider'])


seg = None   # u2netp, carregado em main()
dino = None  # dinov2_small, carregado em main()
M, D = np.array([.485, .456, .406]), np.array([.229, .224, .225])


def prep(im, n): return ((np.asarray(im.resize((n, n), Image.BICUBIC), np.float32)/255-M)/D).transpose(2, 0, 1)[None].astype(np.float32)
def quad(im):  # completa com cinza ate ficar quadrada, sem deformar
    w, h = im.size; s = max(w, h); q = Image.new('RGB', (s, s), (124, 116, 104)); q.paste(im, ((s-w)//2, (s-h)//2)); return q
def mascara(im):
    a = np.asarray(im.resize((320, 320), Image.LANCZOS), np.float32); a = a/max(a.max(), 1e-6); x = ((a-M)/D).transpose(2, 0, 1)[None].astype(np.float32)
    m = seg.run(None, {seg.get_inputs()[0].name: x})[0][0, 0]; m = (m-m.min())/(m.max()-m.min()+1e-6)
    return np.asarray(Image.fromarray((m*255).astype(np.uint8)).resize(im.size, Image.BILINEAR)) > 127
def dhash(im):
    g = np.asarray(im.convert('L').resize((9, 8), Image.LANCZOS), int); return (g[:, 1:] > g[:, :-1]).ravel()
def hist(a, sel):
    p = a[sel]
    if len(p) < 50: return np.ones(512)/512**.5
    h = np.bincount((p//32)@np.array([64, 8, 1]), minlength=512).astype(float); h = np.sqrt(h/h.sum()); return h
def versoes(im):
    a = np.asarray(im).copy(); m = mascara(im); G = np.array([124, 116, 104], np.uint8); ys, xs = np.where(m)
    f = a.copy(); f[~m] = G; b = a.copy()
    if len(ys) > 50:
        y0, y1, x0, x1 = ys.min(), ys.max()+1, xs.min(), xs.max()+1
        fr = Image.fromarray(f[y0:y1, x0:x1]); b[y0:y1, x0:x1] = G   # apaga a caixa inteira: nao deixa nem a silhueta
    else: fr = Image.fromarray(f)
    return quad(im), quad(fr), quad(Image.fromarray(b)), m, a
def um(n, pasta):
    im = Image.open(os.path.join(pasta, n)).convert('RGB'); v0, v1, v2, m, a = versoes(im)
    e = [dino.run(None, {'pixel_values': prep(v, 224)})[0][0, 0] for v in (v0, v1, v2)]
    return *[x/np.linalg.norm(x) for x in e], dhash(im), hist(a.astype(int), m), m.mean()


def main(argv=None):
    global seg, dino
    ap = argparse.ArgumentParser(description='Processa fotos de animais e gera o .npz de vetores.')
    ap.add_argument('fotos', help='pasta com as fotos')
    ap.add_argument('lista', help='LISTA.csv com colunas PetID, arquivo')
    ap.add_argument('saida', help='SAIDA.npz')
    ap.add_argument('--modelos', required=True, help='pasta com u2netp.onnx e dinov2_small.onnx')
    ap.add_argument('--cache', required=True, help='pasta de cache, um .npz por foto')
    ap.add_argument('--segundos', type=float, default=3600, help='parar ao atingir este tempo')
    a = ap.parse_args(argv)

    t0 = time.time()
    seg = S(os.path.join(a.modelos, 'u2netp.onnx'))
    dino = S(os.path.join(a.modelos, 'dinov2_small.onnx'))
    os.makedirs(a.cache, exist_ok=True)
    lista = pd.read_csv(a.lista, dtype=str)
    repetidos = lista.arquivo[lista.arquivo.duplicated()].tolist()
    if repetidos:
        raise SystemExit(f'erro: LISTA.csv tem arquivo repetido ({len(repetidos)}), ex.: {repetidos[:5]}')

    novos, tempos, erros_agora = 0, [], {}
    for n in lista.arquivo:
        cf = os.path.join(a.cache, n + '.npz')
        if os.path.exists(cf):
            continue
        if not os.path.exists(os.path.join(a.fotos, n)):
            continue
        if time.time() - t0 >= a.segundos:
            break
        ti = time.time()
        try:
            r = um(n, a.fotos)
        except Exception as ex:  # foto que nao abre: registra e segue
            erros_agora[n] = f'{type(ex).__name__}: {ex}'
            continue
        tmp = os.path.join(a.cache, n + '.tmp.npz')
        np.savez(tmp, *r); os.replace(tmp, cf)
        novos += 1; tempos.append(time.time() - ti)

    # o que ficou de fora: faltando na pasta, erro, ou nao chegou a ser processado por causa do tempo
    faltando = [n for n in lista.arquivo if not os.path.exists(os.path.join(a.cache, n + '.npz'))
                and not os.path.exists(os.path.join(a.fotos, n))]
    pendentes = [n for n in lista.arquivo if not os.path.exists(os.path.join(a.cache, n + '.npz'))
                 and n not in faltando and n not in erros_agora]
    base = os.path.splitext(a.saida)[0]
    with open(base + '.erros.txt', 'w', encoding='utf-8') as fe:
        for n in faltando: fe.write(f'{n}\tnao encontrada na pasta\n')
        for n, motivo in erros_agora.items(): fe.write(f'{n}\t{motivo}\n')

    # juntar: so fotos com cache, so animais com 2 fotos ou mais
    df = lista[[os.path.exists(os.path.join(a.cache, x + '.npz')) for x in lista.arquivo]]
    df = df[df.groupby('PetID').PetID.transform('size') >= 2]
    lidos = [np.load(os.path.join(a.cache, x + '.npz')) for x in df.arquivo]
    get = lambda i: [z[f'arr_{i}'] for z in lidos]
    np.savez(a.saida,
             arq=df.arquivo.values.astype(str), pet=df.PetID.values.astype(str),
             orig=np.array(get(0), np.float32).reshape(-1, 384),
             animal=np.array(get(1), np.float32).reshape(-1, 384),
             fundo=np.array(get(2), np.float32).reshape(-1, 384),
             dh=np.array(get(3), bool).reshape(-1, 64),
             hist=np.array(get(4), np.float64).reshape(-1, 512),
             area=np.array(get(5), np.float64).reshape(-1))

    # resumo sempre gravado; so avaliar quando completo for verdadeiro
    na_lista = lista[[os.path.exists(os.path.join(a.cache, x + '.npz')) for x in lista.arquivo]]
    fotos_por_animal = na_lista.groupby('PetID').size()
    resumo = {
        'lista_fotos': int(len(lista)),
        'lista_animais': int(lista.PetID.nunique()),
        'processadas_total': int(len(na_lista)),
        'pendentes': int(len(pendentes)),
        'faltando': int(len(faltando)),
        'erros': int(len(erros_agora)),
        'animais_na_saida': int(df.PetID.nunique()),
        'animais_descartados_menos_de_2_fotos': int((fotos_por_animal < 2).sum()),
        'completo': len(pendentes) == 0,
    }
    with open(base + '.resumo.json', 'w', encoding='utf-8') as fr:
        json.dump(resumo, fr, ensure_ascii=False, indent=2)

    total = time.time() - t0
    print(f'processadas nesta rodada: {novos}')
    print(f'ja estavam em cache: {len(lista) - novos - len(faltando) - len(erros_agora) - len(pendentes)}')
    print(f'pendentes (tempo esgotado): {len(pendentes)}')
    print(f'faltando na pasta: {len(faltando)} | erros de leitura: {len(erros_agora)}')
    print(f'tempo total: {total:.1f} s | s por foto nova: {(sum(tempos)/len(tempos)) if tempos else float("nan"):.2f}')
    if pendentes:
        print(f'INCOMPLETO: {len(pendentes)} fotos ainda nao processadas; nao avaliar esta saida')
    print('fim', len(df), 'fotos', df.PetID.nunique(), 'animais')


if __name__ == '__main__':
    main()
