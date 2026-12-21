# Dados de demonstração (sintéticos)

Rótulo para toda tela e todo texto: **desenhos; não diz nada sobre animais reais.** Nenhuma foto real está nesta pasta. Os pets são "Synthetic demo pet".

## O que existe

- `gerar_pets.py` (semente 20261221): 36 pets (18 cães, 18 gatos), 3 imagens cada, 512×512, desenhadas por código com Pillow. Vistas: `reg1` e `reg2` (cadastro, fundo de papel) e `found` (achado, pose, escala, luz e fundo diferentes).
- `sintetico/fotos/synthetic_{dog|cat}_{NN}_{reg1|reg2|found}.jpg`: 108 arquivos.
- `sintetico/PETS.csv`: `pet_code, species, main_color, name, area, secret_mark`. Os nomes e o `secret_mark` são inventados.
- `sintetico/LISTA.csv`: `PetID, arquivo`.
- `sintetico/vetores.npz` e `sintetico/vetores.resumo.json`: saída do `equipe/pipeline/processar.py` congelado, em fatias de `--segundos 50` até `completo` ficar verdadeiro. Os valores são de `processar.py` (sem alteração).
- `sintetico/cache/`: um `.npz` por foto, usado pelo `processar.py`.

## Medidas (rodadas em 21/12/2026, `python produto/modelo/teste_modelo.py`)

- `area` (fração da foto que o recorte do U2NetP ocupa): mínima **0,039** e máxima **0,231** nas 108 fotos. Está dentro de 0,03 a 0,90. Por vista: cadastro 0,09 a 0,23; achado 0,04 a 0,20. Cães de 0,11 a 0,23; gatos de 0,04 a 0,165.
  - Primeira geração: animais pequenos, `area` até 0,147 e mínima 0,013 (três achados abaixo de 0,03). Corrigido aumentando a escala dos desenhos (cadastro 0,95 a 1,0; achado 0,78 a 0,95). Sem essa correção o critério "NO_ANIMAL" rejeitaria fotos do próprio acervo.
- Achado de volta ao próprio pet (36 fotos `found`, buscadas contra as `reg1` e `reg2` da mesma espécie, com `rank.top_candidates` e só o filtro de espécie):
  - 1º lugar: **25 de 36** (69%).
  - Entre os 5 primeiros: **34 de 36** (94%). O critério do plano era 29; passou.
  - Erros de 1º lugar (pet, posição): dog_01 (3º), dog_02 (2º), dog_04 (fora do top 5), dog_09 (3º), dog_14 (3º), dog_17 (3º), cat_02 (fora), cat_03 (5º), cat_07 (3º), cat_14 (4º), cat_18 (5º).
  - Isto é de desenhos. Não se transfere para fotos reais.
- **Par parecido:** dog_01 e dog_02 têm os mesmos parâmetros de desenho (cor, corpo, orelha, padrão); só a semente do padrão de pelagem difere. Erram um contra o outro de propósito: dog_01 fica em 3º e dog_02 em 2º na busca do achado.
- **Quase iguais entre pets diferentes (achado relevante, não resolvido):** com os critérios de `near_duplicate` (dh a até 6 bits ou orig acima de 0,95), **174 pares** de fotos de pets diferentes saem como "quase iguais" (62 pelo dh, 144 pelo orig; alguns pares marcam os dois critérios). A mediana de semelhança de `orig` entre pets diferentes é 0,81. Os desenhos de uma mesma espécie são muito parecidos para o DINOv2, mesmo com fundos diferentes por pet. Efeito: `DUPLICATE_PHOTO` daria falso positivo entre donos diferentes com fotos deste acervo. Testar o critério só com fotos de verdade, e não com este acervo.

## O que não está aqui

- Nenhuma foto de animal da competição, nem de `teste2/` ou `teste_modelo/`. O notebook não exibe foto.
- Nenhuma foto própria. Fotos do usuário, se autorizadas, vão em `fotos_proprias/` com `AUTORIZACAO.md` (ainda não pedidas).
- Nenhum número deste arquivo vale como resultado sobre animais reais. Os números são do acervo sintético.
