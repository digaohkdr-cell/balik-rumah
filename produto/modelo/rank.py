"""Ordenação dos candidatos (só numpy). Também importado pelo notebook.

Regras (PLANO_CONSTRUCAO.md, seção 2.2 e N9):
- nota do pet = maior produto escalar entre o vetor da foto de busca e os vetores `animal` das fotos do pet;
- ordem decrescente; empate vai para o menor pet_idx; no máximo k.
"""
import numpy as np


def top_candidates(q, G, pet_idx, k=5):
    """q (384,); G (N,384) vetores 'animal' já filtrados por espécie/cor; pet_idx (N,) inteiros.

    Devolve lista de (pet_idx, nota) com até k itens, do melhor para o pior.
    """
    q = np.asarray(q, dtype=np.float32)
    G = np.asarray(G, dtype=np.float32)
    pet_idx = np.asarray(pet_idx).astype(np.int64).reshape(-1)
    if G.shape[0] == 0 or k <= 0:
        return []
    s = G @ q
    order = np.argsort(pet_idx, kind="stable")
    p_sorted = pet_idx[order]
    s_sorted = s[order]
    inicio = np.flatnonzero(np.r_[True, p_sorted[1:] != p_sorted[:-1]])
    melhor = np.maximum.reduceat(s_sorted, inicio)
    ids = p_sorted[inicio]
    ordem = np.lexsort((ids, -melhor))[:k]  # chave principal: -nota; desempate: pet_idx
    return [(int(ids[i]), float(melhor[i])) for i in ordem]


def near_duplicate(dh_a, orig_a, dh_b, orig_b):
    """Foto quase igual: dh a até 6 bits de distância, ou orig com semelhança acima de 0,95."""
    dh_a = np.asarray(dh_a, dtype=bool).reshape(-1)
    dh_b = np.asarray(dh_b, dtype=bool).reshape(-1)
    if np.count_nonzero(dh_a != dh_b) <= 6:
        return True
    oa = np.asarray(orig_a, dtype=np.float64).reshape(-1)
    ob = np.asarray(orig_b, dtype=np.float64).reshape(-1)
    return bool(oa @ ob > 0.95)


def same_photo(dh_a, orig_a, dh_b, orig_b):
    """Mesma foto reenviada: exige os DOIS sinais, com limites apertados (dh <= 3 e orig > 0,98).

    Usada pelo produto para DUPLICATE_PHOTO entre donos. near_duplicate fica como no teste congelado.
    """
    dh_a = np.asarray(dh_a, dtype=bool).reshape(-1)
    dh_b = np.asarray(dh_b, dtype=bool).reshape(-1)
    if np.count_nonzero(dh_a != dh_b) > 3:
        return False
    return float(np.asarray(orig_a, dtype=np.float64).reshape(-1) @ np.asarray(orig_b, dtype=np.float64).reshape(-1)) > 0.98
