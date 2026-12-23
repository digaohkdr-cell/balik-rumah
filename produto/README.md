# Balik Rumah (prototype)

Balik Rumah helps find lost pets by photo. Owners register a pet with one to five photos (two or three are recommended) and a secret mark. Someone who finds an animal sends a photo and gets up to five registered pets that look most alike. People make the decision: the owner must confirm with the secret mark before any chat opens. The model only ranks candidates.

A public demonstration runs at https://balik-rumah.web.app (Firebase Hosting in front of Cloud Run; see `hospedagem/`). Everything below runs on your own computer.

## Run it in three commands

From the root of the repository:

```
python -m pip install numpy Pillow onnxruntime pandas
python produto/demo/semear.py
python produto/servidor/app.py
```

Then open http://127.0.0.1:8787/ in a browser.

- The second command creates the demo data in `produto/dados/` (database and photos). It can be run again safely; `--reset` rebuilds the demo data.
- The third command listens on `127.0.0.1:8787` by default. Use `--port` or the `PORT` variable to change the port.
- Tested with Python 3.12.10, numpy 2.5.4, Pillow 12.3.0 and onnxruntime 1.32.0. pandas is needed only because the frozen pipeline file imports it.

The photo analysis needs the two model files described below. Without them the server stops at start-up.

## What is simulated

- **Payments.** Subscriptions and sponsorships are simulated. No payment provider is contacted. Every payment row is marked `simulated = 1`, and the database enforces it. A decline happens only when the request asks for one.
- **Sponsorship without an account.** The name typed in the one-off sponsorship form is stored, but it never appears anywhere; the posters show only the seeded demo sponsor. The panel shows the totals and, for each shelter, the names and dedications of the supporters who asked to appear.
- **Demo pets.** The 36 pets of the demonstration are drawings, not real animals. A search that finds a drawing does not measure how well the model works.
- **Chats.** The limit on chats per found photo counts only chats that are not closed.
- **Alerts.** Alerts are stored in the database and shown in the in-app inbox. No e-mail or SMS is sent.
- **Accounts.** Accounts are anonymous. The account lives in a cookie in the browser: clearing cookies loses access to the pets registered there. "My pets" has buttons to delete one pet or everything; whoever sent a found photo can delete it from the results or from the chat. With a bucket, deleted data can stay in its backup copies for as long as the bucket keeps them (7 days in our setup).

## Where the models come from

The two ONNX files are not in this repository. Download them, rename them as below, put them in one folder and set `BR_MODELS_DIR` to it (default: `teste_modelo/dados/modelos/`):

- `dinov2_small.onnx`: DINOv2-small, a pretrained model that was not trained on pets. It turns the cut-out animal into 384 numbers.
- `u2netp.onnx`: U2-Net small, which cuts the animal out of the photo.

| File | Source | SHA-256 |
|---|---|---|
| `dinov2_small.onnx` | https://huggingface.co/Xenova/dinov2-small/resolve/main/onnx/model.onnx | `83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea` |
| `u2netp.onnx` | https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx | `309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8` |

The image pipeline is `equipe/pipeline/processar.py`, which is frozen; the server checks its SHA-256 at start-up and reports the result at `/api/health`.

No competition photo is in this repository.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `BR_HOST` | `127.0.0.1` | Address to listen on. `0.0.0.0` only when set explicitly. |
| `PORT` (or `--port`) | `8787` | Port to listen on. `BR_PORT` still works if `PORT` is not set. |
| `BR_DB` | `produto/dados/app.db` | SQLite database file. |
| `BR_MEDIA` | `produto/dados/media` | Folder for photos. |
| `BR_PUBLIC_ORIGIN` | empty | Public origin, for example `https://example.org`, accepted in the Origin check. When it is `https`, cookies get the `Secure` flag. |
| `BR_TRUST_PROXY` | `0` | `1` makes the per-visitor limits read the address from `X-Forwarded-For`. Use it only behind a proxy you control. |
| `BR_XFF_POSITION` | `1` | Which address of that list to use, counted from the end (`1` is the last). |
| `BR_DIAG_KEY` | empty | Turns on `/api/diag/xff`, which helps to find the right position without showing any address. Leave it empty in normal use. |
| `BR_BUCKET` | empty | Cloud Storage bucket for a durable copy of the database and photos. Empty: everything stays on this computer. |
| `BR_SEED_DIR` | empty | Folder with the demonstration database (`app.db`) and photos (`media/`), used when there is no data yet. |
| `BR_MODELS_DIR` | `teste_modelo/dados/modelos` | Folder with the two ONNX files. |
| `BR_EMBEDDER` | `onnx` | `onnx` for the real models; `fake` only for tests, because it produces fake vectors. |

## Tests

```
python produto/servidor/teste_servidor.py
python produto/testes/e2e.py
```

`python produto/testes/teste_nuvem.py` covers what changes when hosted: the single cookie, caching, the copy in the bucket (against a simulated one), deletion and limits.

All of them use temporary databases and photo folders outside the project. The end-to-end test writes `produto/testes/RESULTADO_E2E.md`; `BR_E2E_SAIDA` changes the output file and `BR_E2E_PORTA` changes the port (default 8793).

## Licence

The code is under the MIT licence (see `LICENSE`). The models keep their own licences: DINOv2 code and weights are Apache 2.0 ([source](https://github.com/facebookresearch/dinov2)); the [U2-Net repository](https://github.com/xuebinqin/U-2-Net) is Apache 2.0 but does not mention its weights separately. Neither model file is redistributed here.
